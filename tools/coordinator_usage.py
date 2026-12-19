"""Local subscription readings. No model turn, credential file or transcript is needed."""
from datetime import datetime
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import threading

# The four local checkpoints and two spare points come from workflow/COORDINATOR.md.
HOURS = (9, 13, 17, 21)
FRESH = 15 * 60  # Conservative dispatch policy in seconds. An old reading is informational only.


def executable():
    """Use a native executable on Windows so no task arguments pass through cmd.exe."""
    binary = shutil.which("codex.exe" if os.name == "nt" else "codex")
    if not binary and os.name == "nt":
        npm = Path(os.environ["APPDATA"]) / "npm/node_modules/@openai/codex/node_modules/@openai"
        binary = next(npm.glob("codex-win32-*/vendor/*/bin/codex.exe"), None)
    if not binary:
        raise ValueError("Codex CLI not found")
    return str(binary)


def account_limits(rpc):
    rpc("initialize", {"clientInfo": {"name": "fpl_coordinator", "version": "1"}})
    rpc("initialized")
    return rpc("account/rateLimits/read")


def read_codex(now):
    """Read only the signed-in account's limits with the documented app-server stdio protocol."""
    with subprocess.Popen([executable(), "app-server", "--listen", "stdio://"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf8") as proc:
        def rpc(method, params=None):
            request = {"method": method}
            if params is not None:
                request["params"] = params
            if method != "initialized":
                request["id"] = 1 if method == "initialize" else 2
            proc.stdin.write(json.dumps(request) + "\n")
            proc.stdin.flush()
            if "id" not in request:
                return None
            for line in proc.stdout:
                response = json.loads(line)
                if response.get("id") == request["id"] and "result" in response:
                    return response["result"]
                if response.get("id") == request["id"]:
                    break
            raise ValueError("Codex did not return a usage reading")

        timer = threading.Timer(25, proc.kill)
        timer.start()
        try:
            return codex_sample(account_limits(rpc), now)
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.terminate()


def validate(sample, now):
    for value in [sample["used"], sample["short"] if sample["short"] is not None else 0]:
        if type(value) not in (float, int) or not 0 <= value <= 100:
            raise ValueError("Invalid usage percentage")
    reset = sample["reset"]
    if type(reset) not in (float, int) or not now < reset <= now + 8 * 86400:
        raise ValueError("No current weekly reset time")
    return sample


def codex_sample(result, now):
    limits = (result.get("rateLimitsByLimitId") or {}).get("codex") or result.get("rateLimits") or {}
    if limits.get("limitId") not in (None, "codex"):
        raise ValueError("No Codex subscription window")
    windows = {w.get("windowDurationMins"): w for w in (limits.get("primary"), limits.get("secondary")) if w}
    weekly = windows.get(10080, {})
    short = windows.get(300, {}).get("usedPercent")
    if result.get("ordinaryUsageAllowed") is False or limits.get("rateLimitReachedType"):
        raise ValueError("Ordinary subscription use is unavailable")
    return validate(dict(used=weekly.get("usedPercent"), reset=weekly.get("resetsAt"), short=short), now)


def claude_sample(payload, now):
    limits = payload.get("rate_limits") or {}
    week = limits.get("seven_day") or {}
    return validate(dict(used=week.get("used_percentage"), reset=week.get("resets_at"),
                         short=(limits.get("five_hour") or {}).get("used_percentage")), now)


def day(at):
    return datetime.fromtimestamp(at).date()


def checkpoint(at):
    return sum(datetime.fromtimestamp(at).hour >= hour for hour in HOURS)


def record(db, provider, sample, at):
    """Store percentages only. Use the last pre-midnight observation as a conservative opening estimate."""
    validate(sample, at)
    with db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT * FROM meters WHERE provider=?", (provider,)).fetchone()
        if old and old["stamp"] > at:
            raise ValueError("Out-of-order reading")
        today = None
        if old and old["reset"] == sample["reset"] and sample["used"] >= old["used"]:
            before = old["today"] if day(at) == day(old["stamp"]) else 0
            if before is not None and at - old["stamp"] <= 86400:
                today = round(before + sample["used"] - old["used"], 6)
        # Without a trustworthy opening or across a reset we cannot reconstruct daily usage.
        db.execute("INSERT OR REPLACE INTO meters VALUES(?,?,?,?,?,?)",
                   (provider, at, sample["used"], sample["reset"], sample["short"], today))


def budget(db, provider, at):
    """A start allowance, not an enforced limit on a running model turn."""
    row = db.execute("SELECT * FROM meters WHERE provider=?", (provider,)).fetchone()
    if not row:
        return dict(available=0, today=None, reason="no reading")
    slot = checkpoint(at)
    used = row["used"]
    today = row["today"] if day(row["stamp"]) == day(at) else None
    result = dict(used=used, remaining=100-used, today=today, short_used=row["short"], available=0,
                  read_at=datetime.fromtimestamp(row["stamp"]).isoformat(), reset=row["reset"])
    if not 0 <= at - row["stamp"] <= FRESH or at >= row["reset"]:
        return dict(result, reason="stale reading")
    if today is None:
        return dict(result, reason="daily opening unknown")
    if row["short"] is not None and row["short"] >= 100:
        return dict(result, reason="short limit or subscription unavailable")
    if not slot:
        return dict(result, reason="before first checkpoint")
    periods = sum(at < datetime.combine(day(at), datetime.min.time()).replace(hour=h).timestamp() < row["reset"]
                  for h in HOURS)
    days = (day(row["reset"]) - day(at)).days
    periods += max(0, days - 1) * len(HOURS) + (checkpoint(row["reset"]) if days else 0)
    fair = max(0, 100-used-2) / max(1, periods + 1)
    result["available"] = math.floor(max(0, min(3, 3*slot-today, fair))*100)/100
    return result
