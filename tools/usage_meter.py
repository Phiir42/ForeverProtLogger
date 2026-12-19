"""Read the Claude and Codex subscription meters on Chris's PC and work out what a coordinator period may spend.

workflow/COORDINATOR.md paces autonomous work against each provider's own subscription week, with a reserve for
Chris's interactive use, Victoria's work and other projects. Cloud threads cannot read either meter, so the PC
service runs `record` every RECORD_S seconds and a coordinator period reads the result over Remote Control:

    python tools/usage_meter.py record                   # one reading of each meter, then the summary
    python tools/usage_meter.py status [--fresh]         # print the summary (--fresh: read first)
    python tools/usage_meter.py log start "<task>" --plan claude=2 codex=1.5
    python tools/usage_meter.py log end "<what happened>"
    python tools/usage_meter.py report                   # weekly pacing and today's periods, for the day's summary

Neither reading starts a model turn. Claude: `claude -p "/usage"` prints the account's /usage text, which Claude
Code builds locally (0 tokens, checked on the PC on 19 December 2026). Codex: `codex app-server` answers the
JSON-RPC method `account/rateLimits/read` without a turn. Both meters are account-wide, so they include
interactive use, other projects and scheduled tasks; a period's measured cost includes whatever else ran.

Files in inputs/auto/usage/ (ignored by git: account data never goes into the repository): readings.jsonl,
periods.jsonl (start and end of each period with its plan, interactive tasks and review launches),
today.json (the summary). A file PAUSE there stops
every period.
"""
import argparse
import bisect
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "inputs" / "auto" / "usage"
READINGS = DIR / "readings.jsonl"
SUMMARY = DIR / "today.json"
PERIODS = DIR / "periods.jsonl"
PAUSE = DIR / "PAUSE"
PROVIDERS = ("claude", "codex")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Chris's pacing policy (COORDINATOR.md, 19 December 2026). The weekly pace is the account-wide average of
# DAILY_POINTS a day over each provider's own subscription week. Of the week, about 70% is for autonomous
# development, 20% for Chris's interactive use, Victoria's work and other projects, and 10% for contingency.
DAILY_POINTS = 14
WEEK_S = 7 * 86400
AUTONOMOUS = 70.0
PERSONAL = 20.0
CONTINGENCY = 10.0
# Personal capacity nobody used is released only over the last RELEASE_H hours before the reset (Chris, 19 December:
# keep more for him in the first five days, release genuine surplus more generously at the end).
RELEASE_H = 48
# Judgement: closing work already started (review fixes, a failing check) may use up to CLOSING points a period when
# new work is restricted. Nothing an agent starts uses the contingency without Chris's explicit exception (Chris,
# 19 December 2026), so closing work stops CLOSING_FLOOR points below a full week.
CLOSING = 1.0
CLOSING_FLOOR = CONTINGENCY
# Judgement, unmeasured until the `review` rows in the period log measure it: one independent review uses about a
# point of a provider's week (a Codex review takes about 4 minutes, REVIEW.md). tools/coordinator.py checks this
# much room below the contingency before tools/review.sh starts a reviewer.
REVIEW_COST = 1.0
# (most points ahead of the pace, mode, most points one period may start). The points are ceilings, never quotas:
# 2.5 a period over four periods is the ~10 points a day of autonomous work the 70% share gives.
BANDS = ((-10.0, "surplus", 4.0), (-5.0, "flexible", 3.0), (5.0, "normal", 2.5), (10.0, "reduced", 1.0),
         (float("inf"), "suspended", 0.0))
# Both meters print whole percents, so one reading pair is good to about a point.
RESOLUTION = 1.0
# Judgement: a reading older than this does not describe the period; the PC service records every 15 minutes.
RECORD_S = 900
STALE_S = 1800
# Judgement: past 80% of a 5-hour window a period could stop half way through a task.
SESSION_LIMIT = 80
# A weekly figure that falls by this many points, or a reset time that moves by more than RESET_SHIFT_S, means the
# week was reset. Smaller falls are rounding in the meter (Claude prints whole percents).
RESET_DROP = 5
RESET_SHIFT_S = 3600
TIMEOUT_S = 90
# The scheduled coordinator starts EARLY_MIN minutes before each of these local hours (workflow/COORDINATOR.md).
CHECKPOINT_HOURS = (9, 13, 17, 21)
EARLY_MIN = 8
# Judgement, unmeasured until the trial: a scheduled run that stops before taking a reading (another period still
# working, a pause, the PC unreachable) ends within IDLE_S of its start. All use in that time counts as autonomous.
IDLE_S = 1800
# A period's closing reading counts only when taken within END_LAG_S of the logged end (each meter may take
# TIMEOUT_S). An older one is treated as failed, because use after it would otherwise count as personal.
END_LAG_S = 2 * TIMEOUT_S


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


def pace(latest: dict, now: datetime, autonomous: float | None = None) -> dict | None:
    """Where the week stands: points used, the pace by now, how far ahead (+) or behind (-), the band, and the
    ceiling that total use may reach by now. None without a current reset time.

    The ceiling is AUTONOMOUS points times the share of the week gone, plus the personal use seen so far up to
    PERSONAL times that share, plus, over the last RELEASE_H hours, a growing part of the personal share nobody
    used. Personal use cannot be measured directly (the meters are account-wide), so it is taken as the week's use
    less the autonomous upper bound from the period log: a lower bound, which keeps the ceiling conservative.
    Without a period log (autonomous None) personal use counts as zero. The contingency is never released."""
    reset = latest.get("resets_at")
    if reset is None or reset <= now.timestamp():
        return None
    left = min(1.0, (reset - now.timestamp()) / WEEK_S)     # share of the week still to come
    gone = 1 - left
    hours = left * WEEK_S / 3600
    expected = DAILY_POINTS * 7 * gone
    ahead = latest["week"] - expected
    mode, cap = next((m, c) for limit, m, c in BANDS if ahead <= limit)
    personal = 0.0 if autonomous is None else max(0.0, latest["week"] - autonomous)
    personal_share = min(personal, PERSONAL * gone)
    release = min(1.0, max(0.0, (RELEASE_H - hours) / RELEASE_H)) * max(0.0, PERSONAL - personal_share)
    ceiling = AUTONOMOUS * gone + personal_share + release
    return {"used": latest["week"], "expected": round(expected, 1), "ahead": round(ahead, 1), "mode": mode,
            "period_cap": cap, "ceiling": round(ceiling, 1), "personal_seen": round(personal, 1),
            "hours_to_reset": round(hours, 1)}


def unavailable(latest: dict | None, now: datetime, paused: bool, session_waived: bool = False) -> str:
    """Why nothing may start on this provider whatever the kind of work, or "" when the reading allows a start: a
    pause, a missing, stale or ended reading, or a 5-hour window that is missing or at SESSION_LIMIT. Chris may waive
    the 5-hour check for one task (session_waived); the others say the capacity is unknown, so nothing waives them."""
    if paused:
        return "paused: inputs/auto/usage/PAUSE exists"
    if latest is None:
        return "no reading"
    age = now.timestamp() - latest["t"]
    if age > STALE_S:
        return f"latest reading is {age / 60:.0f} min old"
    reset = latest.get("resets_at")
    if reset is None:
        return "no weekly reset time to pace against"
    if reset <= now.timestamp():
        return "the reading's weekly reset time has passed, so it describes an ended window"
    if session_waived:
        return ""
    if latest.get("session_window", True) and latest.get("session") is None:
        return "5-hour window reading missing"
    if latest.get("session") is not None and latest["session"] >= SESSION_LIMIT:
        return f"5-hour window at {latest['session']:.0f}%"
    return ""


def capacity(latest: dict | None, now: datetime, paused: bool, cost: float, waived: frozenset = frozenset()) -> str:
    """Why this provider cannot take `cost` more points now, or "": the checks in unavailable, then the week, which
    must stay at or below 100 - CONTINGENCY after the cost. This applies to autonomous and interactive work alike;
    the pace and the ceiling are for autonomous work only (allowance). `waived` holds the checks Chris excepted for
    one task: "session" (the 5-hour window) and "contingency" (the week may then reach 100)."""
    why = unavailable(latest, now, paused, "session" in waived)
    if why or latest is None:
        return why
    floor = 0.0 if "contingency" in waived else CONTINGENCY
    if latest["week"] + cost > 100.0 - floor:
        return (f"week at {latest['week']:.0f}% has no room for {cost:g} more points above the "
                f"{floor:.0f}-point contingency")
    return ""


def allowance(latest: dict | None, now: datetime, paused: bool, autonomous: float | None = None) -> dict:
    """The most points one period may start on new work (`allowed`) and on closing work already started
    (`closing`), with the reason when new work gets none. Ceilings, not goals: a period spends only on work worth
    doing, and nothing at all is fine."""
    def none(why: str, closing: float = 0.0) -> dict:
        return {"allowed": 0.0, "closing": closing, "why": why}

    why = unavailable(latest, now, paused)
    if why or latest is None:
        return none(why)
    week = pace(latest, now, autonomous)
    assert week is not None
    closing = round(max(0.0, min(CLOSING, 100.0 - CLOSING_FLOOR - latest["week"])), 1)
    if week["period_cap"] == 0:
        return none(f"{week['ahead']:.0f} points ahead of the weekly pace", closing)
    headroom = week["ceiling"] - latest["week"]
    if headroom <= 0:
        return none(f"week at {latest['week']:.0f}% has reached this point's ceiling of {week['ceiling']:.0f}",
                    closing)
    return {"allowed": round(min(week["period_cap"], headroom), 1), "closing": closing, "why": ""}


def slot_starts(start: float, end: float, tz) -> list[float]:
    """Start times (epoch seconds) of the scheduled checkpoints between start and end, in the time zone tz."""
    day = datetime.fromtimestamp(start, tz).replace(hour=0, minute=0, second=0, microsecond=0)
    out = []
    while day.timestamp() <= end:
        for hour in CHECKPOINT_HOURS:
            t = (day.replace(hour=hour) - timedelta(minutes=EARLY_MIN)).timestamp()
            if start <= t <= end:
                out.append(t)
        day += timedelta(days=1)
    return out


def autonomous_windows(periods: list[dict], name: str, week_start: float, now: datetime) -> list[tuple]:
    """Times when autonomous work may have run this week, as (start, end) epoch seconds; end None means it may
    still run. Every scheduled slot counts for IDLE_S even with no record. A checkpoint counts from its slot's
    start, so the run's own overhead before its first reading is inside. A checkpoint closed with work left, or
    never closed, counts until the next checkpoint opens. A task period with no end counts until the next task
    starts, or until now. A start uses its own reading's time, which may be earlier than the row; an end uses its
    reading's time only when that reading is fresh, otherwise the row's time, so the next reading closes it."""
    tz = now.tzinfo
    spans = [(t, t + IDLE_S) for t in slot_starts(week_start, now.timestamp(), tz)]
    task = check = left = None
    for row in sorted((p for p in periods if p.get("t", 0) > week_start), key=lambda p: p["t"]):
        event, t = row.get("event"), row["t"]
        got = (row.get("readings") or {}).get(name) or {}
        start_t = min(t, got.get("t", t)) if "week" in got else t
        end_t = got.get("t", t) if "week" in got and t - got.get("t", t) <= END_LAG_S else t
        if event == "start":
            if task is not None:
                spans.append((task, t))
            task = start_t
        elif event == "end" and task is not None:
            spans.append((task, end_t))
            task = None
        elif event == "open":
            for pending in (check, left):
                if pending is not None:
                    spans.append((pending, t))
            slots = slot_starts(t - 86400, t, tz)
            check, left = min(start_t, slots[-1] if slots else t), None
        elif event == "close" and check is not None:
            if row.get("text") == "work-left":
                left = check
            else:
                spans.append((check, end_t))
            check = None
    spans += [(t, None) for t in (task, check, left) if t is not None]
    return spans


def autonomous_bound(periods: list[dict], readings: list[dict], name: str, latest: dict, now: datetime) -> float:
    """Points this week that autonomous work may have used: the rise of the weekly figure across every window in
    autonomous_windows, from the last reading at or before its start to the first reading at or after its end (the
    latest reading when there is none or the window is open). A failed or missing reading widens a window to the
    neighbouring readings and never counts as zero, so attribution that is incomplete can only lower the personal
    use credited in pace(), never raise it. Readings from the period log fill gaps in the service's record."""
    week_start = latest["resets_at"] - WEEK_S
    logged = []
    for row in periods:
        got = (row.get("readings") or {}).get(name) or {}
        logged.append({**got, "t": got.get("t", row["t"])})
    same = [r for r in readings + logged
            if "week" in r and week_start <= r["t"] <= latest["t"]
            and abs(r.get("resets_at", latest["resets_at"]) - latest["resets_at"]) <= RESET_SHIFT_S]
    pool = [{"t": week_start, "week": 0.0}] + sorted(same, key=lambda r: r["t"])
    times = [r["t"] for r in pool]
    ranges = []
    for start, end in autonomous_windows(periods, name, week_start, now):
        i = max(0, bisect.bisect_right(times, max(start, week_start)) - 1)
        j = len(pool) - 1 if end is None else min(len(pool) - 1, bisect.bisect_left(times, end))
        if j > i:
            ranges.append((i, j))
    total, reach = 0.0, -1
    for i, j in sorted(ranges):
        i = max(i, reach)
        if j > i:
            total += max(0.0, pool[j]["week"] - pool[i]["week"])
            reach = j
    return round(total, 1)


def summarize(readings: list[dict], now: datetime, paused: bool, periods: list[dict] | None = None) -> dict:
    """Per provider the latest reading, today's use, the pace and the allowance. periods (the period log) gives the
    autonomous upper bound that separates personal use (autonomous_bound); without it personal use counts as
    zero."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    out = {"time": now.isoformat(timespec="seconds"), "paused": paused, "providers": {}}
    for name in PROVIDERS:
        rows = [r for r in readings if r.get("provider") == name]
        good = [r for r in rows if "week" in r]
        latest = max(good, key=lambda r: r["t"]) if good else None
        last_error = next((r["error"] for r in sorted(rows, key=lambda r: -r["t"]) if "error" in r), None)
        spent, known = spent_since(good, midnight)
        today = [r for r in good if r["t"] > midnight]
        autonomous = None
        if periods is not None and latest and latest.get("resets_at"):
            autonomous = autonomous_bound(periods, good, name, latest, now)
        out["providers"][name] = {
            "week_used": latest["week"] if latest else None,
            "week_resets": (datetime.fromtimestamp(latest["resets_at"]).isoformat(timespec="minutes")
                            if latest and latest.get("resets_at") else None),
            "session_used": latest.get("session") if latest else None,
            "reading_age_min": round((now.timestamp() - latest["t"]) / 60, 1) if latest else None,
            "first_today": today[0]["week"] if today else None,
            "spent_today": round(spent, 1) if known else None,
            "last_error": last_error if rows and "error" in max(rows, key=lambda r: r["t"]) else None,
            "pace": pace(latest, now, autonomous) if latest else None,
            **allowance(latest, now, paused, autonomous),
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


def week_change(before: dict, after: dict) -> float:
    """Points used between two readings of one provider, across a weekly reset."""
    return after["week"] if is_reset(before, after) else max(0.0, after["week"] - before["week"])


def periods_since(periods: list[dict], start: float) -> list[dict]:
    """Periods begun after start (epoch seconds) with their plan and measured points per provider, start to end.

    A measured figure is an upper bound on the period's own cost: the meters are account-wide, so it includes
    whatever else ran meanwhile. Work a period leaves running after its end (a PR watcher woken by CI, a review
    finishing late) falls outside every period, so the sum is not a bound on all autonomous use; the ceiling uses
    autonomous_bound, which counts those windows too."""
    out: list[dict] = []
    for row in sorted((p for p in periods if p.get("t", 0) > start), key=lambda p: p["t"]):
        if row.get("event") == "start":
            out.append({"time": datetime.fromtimestamp(row["t"]).strftime("%H:%M"), "task": row.get("text", ""),
                        "planned": row.get("plan", {}), "measured": {}, "start": row.get("readings", {})})
        elif row.get("event") == "end" and out and not out[-1].get("ended"):
            close_span(out[-1], row, row.get("text", ""))
    for period in out:
        period.pop("start", None)
    return out


def close_span(span: dict, row: dict, result: str) -> None:
    """Fill a period's or an interactive task's measured points per provider from its end row."""
    span["ended"], span["result"] = True, result
    names = set(row.get("readings", {})) | set(span["start"]) | set(span["planned"])
    for name in sorted(names):
        before, after = span["start"].get(name) or {}, row.get("readings", {}).get(name) or {}
        # A failed reading at either end, or a closing reading older than END_LAG_S, leaves the use unknown, never
        # zero.
        fresh = row["t"] - after.get("t", row["t"]) <= END_LAG_S
        span["measured"][name] = (round(week_change(before, after), 1)
                                  if "week" in before and "week" in after and fresh else None)


def interactive_since(periods: list[dict], start: float) -> tuple[list[dict], list[dict]]:
    """Interactive tasks begun after start, with plan, request, result and measured points, and the review launches
    after start. Interactive tasks may overlap each other and autonomous periods, so a task's measured points are an
    upper bound that includes everything else running meanwhile. Autonomous_windows ignores these rows: interactive
    use outside the autonomous windows counts as Chris's personal share."""
    tasks: dict[str, dict] = {}
    reviews = []
    for row in sorted((p for p in periods if p.get("t", 0) > start), key=lambda p: p["t"]):
        event, key = row.get("event"), row.get("text", "")
        if event == "istart":
            tasks[key] = {"time": datetime.fromtimestamp(row["t"]).strftime("%m-%d %H:%M"), "task": key,
                          "request": row.get("request", ""), "planned": row.get("plan", {}), "measured": {},
                          "start": row.get("readings", {})}
        elif event == "iend" and key in tasks and not tasks[key].get("ended"):
            close_span(tasks[key], row, row.get("result", ""))
        elif event == "review":
            reviews.append({"time": datetime.fromtimestamp(row["t"]).strftime("%m-%d %H:%M"),
                            **{k: row.get(k) for k in ("mode", "task", "pr", "provider", "fallback", "exceptions")}})
    for task in tasks.values():
        task.pop("start", None)
    return list(tasks.values()), reviews


def periods_today(periods: list[dict], now: datetime) -> list[dict]:
    return periods_since(periods, now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


def log_period(event: str, text: str, plan: dict[str, float], now: datetime) -> dict:
    """Append a period's start or end, with a fresh reading of each meter, to PERIODS."""
    return append_period(PERIODS, event, text, plan, now, record(now))


def append_period(path: Path, event: str, text: str, plan: dict, now: datetime, samples: list[dict],
                  extra: dict | None = None) -> dict:
    """Use the same readings for the dispatch decision and the period report. `extra` adds fields to the row: an
    interactive task's request and result, or a review launch's mode, provider and pull request."""
    readings = {r["provider"]: {k: v for k, v in r.items() if k != "provider"} for r in samples}
    row = {"t": now.timestamp(), "event": event, "text": text, "readings": readings, **(extra or {})}
    if plan:
        row["plan"] = plan
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    return row


def report(summary: dict, periods: list[dict], all_periods: list[dict] | None = None,
           now: datetime | None = None) -> str:
    """The weekly pacing lines for the end-of-day summary: per provider the week against its pace, then the
    periods of this provider's week (an upper bound on autonomous use, see periods_since), then today's periods."""
    lines = []
    for name, info in summary["providers"].items():
        week = info.get("pace")
        if not week:
            lines.append(f"{name.title()}: no reading ({info.get('last_error') or info.get('why')}).")
            continue
        side = "ahead of" if week["ahead"] > 0 else "behind"
        lines.append(f"{name.title()}: {week['used']:.0f}% of the week used, {abs(week['ahead']):.0f} points {side} "
                     f"the pace of {week['expected']:.0f}, {week['hours_to_reset']:.0f} h to the reset, "
                     f"mode {week['mode']}, today {info['spent_today'] if info['spent_today'] is not None else '?'} "
                     f"points account-wide.")
        if all_periods is not None and now is not None and info.get("week_resets"):
            start = datetime.fromisoformat(info["week_resets"]).timestamp() - WEEK_S
            done = [p for p in periods_since(all_periods, start) if p.get("ended")]
            known = [p["measured"][name] for p in done if p["measured"].get(name) is not None]
            missing = sum(1 for p in done if name in p["measured"] and p["measured"][name] is None)
            lines.append(f"  {len(known)} periods this week measured {sum(known):.1f} points (each ±{RESOLUTION:.0f}), "
                         f"an upper bound that includes other use during them"
                         + (f"; {missing} incomplete, their use unknown" if missing else "")
                         + f". Ceiling by now {week['ceiling']:.0f}.")
    for p in periods:
        measured = {k: ("unknown" if v is None else v) for k, v in p["measured"].items()}
        lines.append(f"{p['time']} {p['task']}: planned {p['planned'] or '-'}, measured {measured or '-'}"
                     + (f"; {p['result']}" if p.get("result") else "") + ".")
    if all_periods is not None and now is not None:
        tasks, reviews = interactive_since(all_periods, now.timestamp() - 86400)
        for t in tasks:
            measured = {k: ("unknown" if v is None else v) for k, v in t["measured"].items()}
            lines.append(f"Interactive {t['time']} {t['task']} ({t['request']}): planned {t['planned'] or '-'}, "
                         + (f"measured {measured or '-'}; {t['result']}." if t.get("ended") else "still open."))
        for r in reviews:
            lines.append(f"Review {r['time']} PR {r['pr']} by {r['provider']}, {r['mode']} {r['task']}"
                         + (f", fallback: {r['fallback']}" if r.get("fallback") else "")
                         + (f", exceptions: {', '.join(r['exceptions'])}" if r.get("exceptions") else "") + ".")
    return "\n".join(lines)


def load_periods(path: Path = PERIODS) -> list[dict]:
    return load(path)


def parse_plan(items: list[str]) -> dict[str, float]:
    plan = {}
    for item in items:
        name, _, points = item.partition("=")
        if name not in PROVIDERS:
            raise SystemExit(f"--plan takes claude=N or codex=N, not {item}")
        plan[name] = float(points)
    return plan


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("record", "status", "log", "report"))
    ap.add_argument("event", nargs="?", choices=("start", "end"), help="with log: the period's start or end")
    ap.add_argument("text", nargs="?", default="", help="with log: the task, or what the period did")
    ap.add_argument("--fresh", action="store_true", help="with status or report: take a reading first")
    ap.add_argument("--plan", nargs="*", default=[], help="with log start: planned points, e.g. claude=2 codex=1")
    args = ap.parse_args(argv)
    now = datetime.now().astimezone()
    if args.command == "log":
        if not args.event:
            ap.error("log needs start or end")
        log_period(args.event, args.text, parse_plan(args.plan), now)
    elif args.command == "record" or args.fresh:
        record(now)
    now = datetime.now().astimezone()
    summary = summarize(load(), now, PAUSE.exists(), load_periods())
    write_summary(summary)
    if args.command in ("status", "log"):
        print(json.dumps(summary, indent=2))
    elif args.command == "report":
        periods = load_periods()
        print(report(summary, periods_today(periods, now), periods, now))
    return 0


if __name__ == "__main__":
    sys.exit(main())
