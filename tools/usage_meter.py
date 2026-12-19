"""Read the Claude and Codex subscription meters on Chris's PC and work out what a coordinator period may spend.

workflow/COORDINATOR.md asks for about 14 points of each weekly allowance per local day, counted separately for
Claude and Codex, with cumulative targets at four checkpoints. Cloud threads cannot read either meter, so the PC
service runs `record` every RECORD_S seconds and a coordinator reads the result over Remote Control:

    python tools/usage_meter.py record     # take one reading of each meter, then write the summary
    python tools/usage_meter.py status     # print the summary (add --fresh to take a reading first)

Neither reading starts a model turn. Claude: `claude -p "/usage"` prints the account's /usage text, which Claude
Code builds locally (0 tokens, checked on the PC on 19 December 2026). Codex: `codex app-server` answers the
JSON-RPC method `account/rateLimits/read` without a turn. Both meters are account-wide, so they include
interactive use, other projects and scheduled tasks.

Readings go to inputs/auto/usage/readings.jsonl and the summary to inputs/auto/usage/today.json. inputs/ is
ignored by git: account data never goes into the repository. A file inputs/auto/usage/PAUSE stops every period.
"""
import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "inputs" / "auto" / "usage"
READINGS = DIR / "readings.jsonl"
SUMMARY = DIR / "today.json"
PAUSE = DIR / "PAUSE"
PROVIDERS = ("claude", "codex")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Chris's targets (COORDINATOR.md, agreed 19 December 2026): points of the weekly allowance per local day.
DAILY_POINTS = 14
# (local hour the period starts, cumulative points planned by the end of that period). The two points between 12
# and DAILY_POINTS are held back for Chris, reviews and unexpected fixes.
CHECKPOINTS = ((9, 3), (13, 6), (17, 9), (21, 12))
PERIOD_POINTS = 3                 # most new points one period may start
# Judgement: a reading older than this does not describe the period; the PC service records every 15 minutes.
RECORD_S = 900
STALE_S = 1800
# Judgement: past 80% of Claude's 5-hour window a period could stop half way through a task.
SESSION_LIMIT = 80
# A weekly figure that falls by this many points, or a reset time that moves by more than RESET_SHIFT_S, means the
# week was reset. Smaller falls are rounding in the meter (Claude prints whole percents).
RESET_DROP = 5
RESET_SHIFT_S = 3600
TIMEOUT_S = 90


def find(name: str) -> str | None:
    """The command for a CLI installed with npm; the service's PATH may lack the user's npm folder."""
    found = shutil.which(name)
    if found:
        return found
    appdata = os.environ.get("APPDATA")
    for candidate in ([Path(appdata) / "npm" / f"{name}.cmd"] if appdata else []):
        if candidate.exists():
            return str(candidate)
    return None


# Claude ---------------------------------------------------------------------------------------------------------

MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"), 1)}
WEEK = re.compile(r"Current week \(all models\):\s*([\d.]+)% used[^\n]*?resets ([^\n(]+)")
SESSION = re.compile(r"Current session:\s*([\d.]+)% used[^\n]*?resets ([^\n(]+)")
WHEN = re.compile(r"(?:([A-Za-z]{3})[a-z]*\s+(\d{1,2}),?\s*)?(\d{1,2})(?::(\d{2}))?\s*([ap]m)", re.I)


def reset_time(text: str, now: datetime) -> float | None:
    """Epoch seconds of a /usage reset such as "Dec 25, 9am" or "3:45pm" (local time), the next one after now."""
    m = WHEN.search(text)
    if not m:
        return None
    month, day, hour, minute, half = m.groups()
    hour = int(hour) % 12 + (12 if half.lower() == "pm" else 0)
    when = now.replace(hour=hour, minute=int(minute or 0), second=0, microsecond=0)
    if month:
        if month.lower() not in MONTHS:
            return None
        when = when.replace(month=MONTHS[month.lower()], day=int(day))
        if when < now - timedelta(days=1):          # "Jan 1" read in late December
            when = when.replace(year=when.year + 1)
    elif when < now:
        when += timedelta(days=1)
    return when.timestamp()


def parse_claude(text: str, now: datetime) -> dict:
    """The weekly and 5-hour figures from the text of `/usage`."""
    week = WEEK.search(text)
    if not week:
        raise ValueError("no 'Current week (all models)' line in /usage")
    reading = {"week": float(week.group(1)), "resets_at": reset_time(week.group(2), now),
               "reset_text": week.group(2).strip()}
    session = SESSION.search(text)
    if session:
        reading["session"] = float(session.group(1))
        reading["session_resets_at"] = reset_time(session.group(2), now)
    return reading


def read_claude(now: datetime) -> dict:
    exe = find("claude")
    if not exe:
        raise FileNotFoundError("claude is not installed")
    out = subprocess.run([exe, "-p", "/usage", "--output-format", "json", "--no-session-persistence"],
                         capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT_S, cwd=DIR,
                         creationflags=NO_WINDOW)
    try:
        result = json.loads(out.stdout)["result"]
    except (ValueError, KeyError, TypeError):
        raise ValueError(f"claude /usage gave no JSON result (exit {out.returncode})") from None
    return parse_claude(result, now)


# Codex ----------------------------------------------------------------------------------------------------------

WEEK_MINUTES = 7 * 24 * 60


def parse_codex(result: dict) -> dict:
    """The weekly window from an `account/rateLimits/read` result. Pro Lite has one window, reported as primary;
    plans with a 5-hour window report it as primary and the week as secondary, so pick by length."""
    limits = result.get("rateLimits", result)
    windows = [w for w in (limits.get("primary"), limits.get("secondary")) if isinstance(w, dict)]
    week = next((w for w in windows if w.get("windowDurationMins") == WEEK_MINUTES), None)
    if week is None:
        raise ValueError("no 7-day window in account/rateLimits/read")
    reading = {"week": float(week["usedPercent"]), "resets_at": week.get("resetsAt")}
    short = next((w for w in windows if w is not week), None)
    if short is not None:
        reading["session"] = float(short["usedPercent"])
        reading["session_resets_at"] = short.get("resetsAt")
    return reading


def read_codex(now: datetime) -> dict:
    exe = find("codex")
    if not exe:
        raise FileNotFoundError("codex is not installed")
    requests = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
                 "params": {"clientInfo": {"name": "fpl-usage-meter", "version": "1"}}},
                {"jsonrpc": "2.0", "method": "initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "account/rateLimits/read"}]
    proc = subprocess.Popen([exe, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", cwd=DIR,
                            creationflags=NO_WINDOW)
    try:
        assert proc.stdin and proc.stdout
        proc.stdin.write("".join(json.dumps(r) + "\n" for r in requests))
        proc.stdin.flush()
        deadline = time.monotonic() + TIMEOUT_S
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                break
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if message.get("id") == 2:
                if "error" in message:
                    raise ValueError(f"codex rateLimits error: {message['error']}")
                return parse_codex(message["result"])
        raise ValueError("codex app-server gave no rateLimits answer")
    finally:
        proc.kill()
        proc.wait(timeout=10)


READERS = {"claude": read_claude, "codex": read_codex}


# Budget ---------------------------------------------------------------------------------------------------------

def is_reset(before: dict, after: dict) -> bool:
    """Whether the weekly window was reset between two readings."""
    if after["week"] <= before["week"] - RESET_DROP:
        return True
    a, b = before.get("resets_at"), after.get("resets_at")
    return a is not None and b is not None and b - a > RESET_SHIFT_S


def spent_since(readings: list[dict], start: float) -> tuple[float, bool]:
    """Points of the weekly allowance used since start (epoch seconds), and whether that is known.

    The sum of rises between consecutive readings; after a reset the new reading counts in full, so a reset does
    not erase the day's spending. Known only when a reading at or before start exists: a first reading late in
    the day cannot say what was used before it."""
    rows = sorted((r for r in readings if "week" in r), key=lambda r: r["t"])
    base = [r for r in rows if r["t"] <= start]
    later = [r for r in rows if r["t"] > start]
    prev = base[-1] if base else None
    total = 0.0
    for row in later:
        if prev is not None:
            total += row["week"] if is_reset(prev, row) else max(0.0, row["week"] - prev["week"])
        prev = row
    return total, bool(base)


def checkpoint_target(now: datetime) -> tuple[int, int] | None:
    """(start hour, cumulative target) of the period that now falls in, or None before the first checkpoint."""
    current = None
    for hour, target in CHECKPOINTS:
        if now.hour >= hour:
            current = (hour, target)
    return current


def allowance(latest: dict | None, spent: float, known: bool, now: datetime, paused: bool) -> dict:
    """Points one period may start for one provider, with the reason when it is zero."""
    def none(why: str) -> dict:
        return {"allowed": 0.0, "why": why}

    if paused:
        return none("paused: inputs/auto/usage/PAUSE exists")
    if latest is None:
        return none("no reading")
    age = now.timestamp() - latest["t"]
    if age > STALE_S:
        return none(f"latest reading is {age / 60:.0f} min old")
    if not known:
        return none("no reading before local midnight, so today's use is unknown")
    period = checkpoint_target(now)
    if period is None:
        return none("before the first checkpoint")
    if latest.get("session", 0) >= SESSION_LIMIT:
        return none(f"5-hour window at {latest['session']:.0f}%")
    target = float(period[1])
    remaining = 100.0 - latest["week"]
    reset = latest.get("resets_at")
    if reset is not None and reset > now.timestamp():
        days = max(1, math.ceil((reset - now.timestamp()) / 86400))
        if days > 1 and remaining < DAILY_POINTS * days:
            target *= remaining / (DAILY_POINTS * days)     # spread what is left over the days before the reset
    allowed = max(0.0, min(PERIOD_POINTS, target - spent, remaining - 1))
    return {"allowed": round(allowed, 1), "why": "" if allowed > 0 else f"today's target {target:.1f} reached"}


def summarize(readings: list[dict], now: datetime, paused: bool) -> dict:
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    out = {"time": now.isoformat(timespec="seconds"), "paused": paused, "providers": {}}
    for name in PROVIDERS:
        rows = [r for r in readings if r.get("provider") == name]
        good = [r for r in rows if "week" in r]
        latest = max(good, key=lambda r: r["t"]) if good else None
        last_error = next((r["error"] for r in sorted(rows, key=lambda r: -r["t"]) if "error" in r), None)
        spent, known = spent_since(good, midnight)
        today = [r for r in good if r["t"] > midnight]
        out["providers"][name] = {
            "week_used": latest["week"] if latest else None,
            "week_resets": (datetime.fromtimestamp(latest["resets_at"]).isoformat(timespec="minutes")
                            if latest and latest.get("resets_at") else None),
            "session_used": latest.get("session") if latest else None,
            "reading_age_min": round((now.timestamp() - latest["t"]) / 60, 1) if latest else None,
            "first_today": today[0]["week"] if today else None,
            "spent_today": round(spent, 1) if known else None,
            "last_error": last_error if rows and "error" in max(rows, key=lambda r: r["t"]) else None,
            **allowance(latest, spent, known, now, paused),
        }
    return out


# Files ----------------------------------------------------------------------------------------------------------

def load(path: Path = READINGS, keep_days: int = 9) -> list[dict]:
    """Readings from the last keep_days days (a week plus margin, enough to find the last reading before midnight)."""
    cutoff = time.time() - keep_days * 86400
    rows = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("t", 0) >= cutoff:
                rows.append(row)
    except OSError:
        pass
    return rows


def record(now: datetime) -> list[dict]:
    """Read each meter once and append the readings (or the error) to READINGS."""
    DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in PROVIDERS:
        row: dict = {"provider": name, "t": now.timestamp()}
        try:
            row.update(READERS[name](now))
        except Exception as exc:            # one meter failing must not stop the other
            row["error"] = f"{type(exc).__name__}: {exc}"[:300]
        rows.append(row)
    with READINGS.open("a", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
    return rows


def write_summary(summary: dict) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = SUMMARY.with_suffix(".tmp")
    tmp.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, SUMMARY)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("record", "status"))
    ap.add_argument("--fresh", action="store_true", help="with status: take a reading first")
    args = ap.parse_args(argv)
    if args.command == "record" or args.fresh:
        record(datetime.now().astimezone())
    now = datetime.now().astimezone()
    summary = summarize(load(), now, PAUSE.exists())
    write_summary(summary)
    if args.command == "status":
        print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
