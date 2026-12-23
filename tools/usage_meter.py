"""Read the Claude and Codex subscription meters on Chris's PC and say whether each provider is available.

Assigned work has no usage budget (Chris, 19 December 2026). A provider is available when its latest reading is
current and leaves included usage in the weekly and any five-hour window (`capacity`); tools/review.sh checks the
same rule before it starts a reviewer. Cloud threads read the PC service's measurements through Remote Control.

    python tools/usage_meter.py record                   # one reading of each meter, then the summary
    python tools/usage_meter.py status [--fresh]         # print the summary (--fresh: read first)
    python tools/usage_meter.py report [--fresh]         # usage and the last day's review launches

Neither reading starts a model turn. Claude: `claude -p "/usage"` prints the account's /usage text, which Claude
Code builds locally (0 tokens, checked on the PC on 19 December 2026). Codex: `codex app-server` answers the
JSON-RPC method `account/rateLimits/read` without a turn. Both meters are account-wide, so they include
interactive use, other projects and scheduled tasks.

Files in inputs/auto/usage/ (ignored by git: account data never goes into the repository): readings.jsonl,
periods.jsonl (each review launch with its readings, and the rows of the retired scheduled periods and task
records, kept as history), today.json (the summary). A file PAUSE there stops review launches.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline import locations

DIR = locations.WORK / "usage"
READINGS = DIR / "readings.jsonl"
SUMMARY = DIR / "today.json"
PERIODS = DIR / "periods.jsonl"
PAUSE = DIR / "PAUSE"
PROVIDERS = ("claude", "codex")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Judgement: a reading older than STALE_S does not describe the account now; the PC service records every 15 minutes.
STALE_S = 1800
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
    # Every Claude subscription has a 5-hour window, so a missing line is a failed reading, not an absent window.
    reading = {"week": float(week.group(1)), "resets_at": reset_time(week.group(2), now),
               "reset_text": week.group(2).strip(), "session_window": True}
    session = SESSION.search(text)
    if session:
        reading["session"] = float(session.group(1))
        reading["session_resets_at"] = reset_time(session.group(2), now)
    elif "Current session: 0% used" in text.splitlines():
        # Claude Code omits the reset time before the first use of a session.
        reading["session"] = 0.0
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
    if result.get("ordinaryUsageAllowed") is False:
        raise ValueError("Codex account does not allow ordinary usage")
    limits = result.get("rateLimits", result)
    windows = [w for w in (limits.get("primary"), limits.get("secondary")) if isinstance(w, dict)]
    week = next((w for w in windows if w.get("windowDurationMins") == WEEK_MINUTES), None)
    if week is None:
        raise ValueError("no 7-day window in account/rateLimits/read")
    short = next((w for w in windows if w is not week), None)
    # Pro Lite reports no short window at all (secondary null); other plans report one beside the week.
    reading = {"week": float(week["usedPercent"]), "resets_at": week.get("resetsAt"),
               "session_window": short is not None}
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
    # readline() blocks, so a silent app-server is ended by a timer rather than by the loop's deadline.
    timer = threading.Timer(TIMEOUT_S, proc.kill)
    timer.start()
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
        timer.cancel()
        proc.kill()
        proc.wait(timeout=10)


READERS = {"claude": read_claude, "codex": read_codex}


# Availability ---------------------------------------------------------------------------------------------------------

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


def capacity(latest: dict | None, now: datetime, paused: bool) -> str:
    """Require a current reading and remaining included usage. A reported 100% exhausts a window."""
    if paused:
        return "paused: inputs/auto/usage/PAUSE exists"
    if latest is None:
        return "no reading"
    age = now.timestamp() - latest["t"]
    if age > STALE_S:
        return f"latest reading is {age / 60:.0f} min old"
    reset = latest.get("resets_at")
    if reset is None:
        return "no weekly reset time"
    if reset <= now.timestamp():
        return "the reading's weekly reset time has passed, so it describes an ended window"
    week = latest.get("week")
    if not isinstance(week, (float, int)) or not 0 <= week < 100:
        return "week exhausted or invalid"
    session = latest.get("session")
    if session is None and latest.get("session_window", True):
        return "5-hour window reading missing"
    if session is not None and (not isinstance(session, (float, int)) or not 0 <= session < 100):
        return "5-hour window exhausted or invalid"
    return ""


def summarize(readings: list[dict], now: datetime, paused: bool) -> dict:
    """Per provider the latest reading, today's use and whether a reviewer may start (`available`, with the reason
    in `why` when not)."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    out = {"time": now.isoformat(timespec="seconds"), "paused": paused, "providers": {}}
    for name in PROVIDERS:
        rows = [r for r in readings if r.get("provider") == name]
        good = [r for r in rows if "week" in r]
        # On equal times the later row wins, as in coordinator.provider_capacity.
        latest = max(reversed(good), key=lambda r: r["t"]) if good else None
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
            "last_error": last_error if rows and "error" in max(reversed(rows), key=lambda r: r["t"]) else None,
        }
        info = out["providers"][name]
        why = "latest reading failed" if info["last_error"] is not None else capacity(latest, now, paused)
        info.update(available=not why, why=why)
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
    # A service sample and independent review checks can write the summary concurrently.
    with tempfile.NamedTemporaryFile(dir=DIR, delete=False) as handle:
        tmp = Path(handle.name)
    try:
        tmp.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, SUMMARY)
    finally:
        tmp.unlink(missing_ok=True)


def append_period(path: Path, event: str, text: str, now: datetime, samples: list[dict],
                  extra: dict | None = None) -> dict:
    """Append one row with the readings a decision used. `extra` adds fields to the row, such as a review launch's
    provider, pull request and fallback reason."""
    readings = {r["provider"]: {k: v for k, v in r.items() if k != "provider"} for r in samples}
    row = {"t": now.timestamp(), "event": event, "text": text, "readings": readings, **(extra or {})}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    return row


def reviews_since(periods: list[dict], start: float) -> list[dict]:
    """Review launches logged after start (epoch seconds). Rows from before the scheduled dispatch was retired may
    carry exceptions; they are shown as recorded."""
    return [{"time": datetime.fromtimestamp(row["t"]).strftime("%m-%d %H:%M"),
             **{k: row.get(k) for k in ("pr", "provider", "fallback", "exceptions")}}
            for row in sorted(periods, key=lambda p: p.get("t", 0))
            if row.get("event") == "review" and row.get("t", 0) > start]


def report(summary: dict, periods: list[dict], now: datetime) -> str:
    """Account usage per provider and the last day's review launches. Other work contributes to the same meters."""
    lines = []
    for name, info in summary["providers"].items():
        if info["week_used"] is None:
            lines.append(f"{name.title()}: no reading ({info.get('last_error') or info.get('why')}).")
            continue
        state = "a reviewer may start" if info["available"] else f"no reviewer may start ({info['why']})"
        resets = f", resets {info['week_resets']}" if info["week_resets"] else ""
        lines.append(f"{name.title()}: {info['week_used']:g}% of the week used{resets}, "
                     f"today {info['spent_today'] if info['spent_today'] is not None else '?'} points account-wide; "
                     f"{state}.")
    for r in reviews_since(periods, now.timestamp() - 86400):
        lines.append(f"Review {r['time']} PR {r['pr']} by {r['provider']}"
                     + (f", fallback: {r['fallback']}" if r.get("fallback") else "")
                     + (f", exceptions: {', '.join(r['exceptions'])}" if r.get("exceptions") else "") + ".")
    return "\n".join(lines)


def load_periods(path: Path = PERIODS) -> list[dict]:
    return load(path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("record", "status", "report"))
    ap.add_argument("--fresh", action="store_true", help="with status or report: take a reading first")
    args = ap.parse_args(argv)
    if args.command == "record" or args.fresh:
        record(datetime.now().astimezone())
    now = datetime.now().astimezone()
    summary = summarize(load(), now, PAUSE.exists())
    write_summary(summary)
    if args.command == "status":
        print(json.dumps(summary, indent=2))
    elif args.command == "report":
        print(report(summary, load_periods(), now))
    return 0


if __name__ == "__main__":
    sys.exit(main())
