"""PC entry point for one coordinator and one worker, and the budget check before every independent review.
See workflow/COORDINATOR.md and REVIEW.md."""
import argparse
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
from subprocess import run
import subprocess
import sys
import time

if __package__:
    from . import usage_meter as usage
else:
    import usage_meter as usage

ROOT = Path(__file__).resolve().parents[1]


def executable():
    """Use a native executable on Windows so no task arguments pass through cmd.exe."""
    binary = shutil.which("codex.exe" if os.name == "nt" else "codex")
    if not binary and os.name == "nt":
        npm = Path(os.environ["APPDATA"]) / "npm/node_modules/@openai/codex/node_modules/@openai"
        binary = next(npm.glob("codex-win32-*/vendor/*/bin/codex.exe"), None)
    if not binary:
        raise ValueError("Codex CLI not found")
    return str(binary)


def local_dir():
    """All linked worktrees use the same private ledger. A cloud clone has a different Git directory."""
    common = run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=ROOT, check=True,
                 capture_output=True, text=True).stdout.strip()
    return Path(common) / "fpl-coordinator"


def connect(folder):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(folder / "state.sqlite", timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS tasks(key TEXT PRIMARY KEY, owner TEXT, period TEXT UNIQUE,
                                         state TEXT, codex REAL, claude REAL, started TEXT);
        CREATE TABLE IF NOT EXISTS closing(key TEXT, period TEXT UNIQUE, codex REAL, claude REAL, started TEXT);
        CREATE TABLE IF NOT EXISTS interactive(key TEXT PRIMARY KEY, request TEXT, codex REAL, claude REAL,
                                               state TEXT, started TEXT);
        CREATE TABLE IF NOT EXISTS exceptions(gate TEXT, provider TEXT, key TEXT, authorized TEXT, granted TEXT,
                                              closed TEXT);
    """)
    return db


def active(db):
    row = db.execute("SELECT * FROM tasks WHERE state NOT IN ('done','cancelled')").fetchone()
    return dict(row) if row else None


def meter_dir():
    return local_dir().parents[1] / "inputs/auto/usage"


def paused():
    return (meter_dir() / "PAUSE").exists()


def period(at):
    now = datetime.fromtimestamp(at)
    # The Claude Project runs EARLY_MIN minutes before each checkpoint hour (workflow/COORDINATOR.md).
    for hour in sorted(usage.CHECKPOINT_HOURS, reverse=True):
        if now.hour * 60 + now.minute >= hour * 60 - usage.EARLY_MIN:
            return f"{now.date()}-{hour}"
    return None


def samples():
    return usage.load(meter_dir() / "readings.jsonl")


def log_period(rows, at, event, text, plan, extra=None):
    latest = {row["provider"]: row for row in sorted(rows, key=lambda row: row["t"])}
    usage.append_period(meter_dir() / "periods.jsonl", event, text, plan,
                        datetime.fromtimestamp(at), list(latest.values()), extra)


def schedule_block(info, at):
    """Why scheduled (autonomous) work may not start now: no reading before midnight, or before the day's first
    checkpoint. Interactive work Chris asked for is not held to the checkpoints."""
    return ("no reading before midnight" if info["spent_today"] is None
            else "before first checkpoint" if not period(at) else "")


def readings(at, rows):
    data = usage.summarize(rows, datetime.fromtimestamp(at).astimezone(), paused(),
                           usage.load_periods(meter_dir() / "periods.jsonl"))
    for info in data["providers"].values():
        # These stop closing work as well as new work; usage.allowance already gives neither when paused, stale,
        # past the reset or without the 5-hour reading.
        why = ("latest reading failed" if info.pop("last_error", None) is not None else schedule_block(info, at))
        if why:
            info.update(allowed=0, closing=0, why=why)
    return data


def taken(db, at):
    """The task or closing step that already used this checkpoint, if any."""
    row = (db.execute("SELECT key FROM tasks WHERE period=?", (period(at),)).fetchone()
           or db.execute("SELECT key FROM closing WHERE period=?", (period(at),)).fetchone())
    return row[0] if row else None


def reserve(db, key, owner, codex, claude, at):
    """Serialize decisions across terminals. The claim remains active until the coordinator accepts the result."""
    check_key(key)
    costs = dict(codex=codex, claude=claude)
    if owner not in costs or not costs[owner] > 0:
        raise ValueError("Estimate a positive cost for the assigned worker")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if paused() or active(db):
            raise ValueError("Paused or existing assignment. Check status first")
        if (db.execute("SELECT 1 FROM tasks WHERE key=?", (key,)).fetchone()
                or db.execute("SELECT 1 FROM interactive WHERE key=?", (key,)).fetchone() or taken(db, at)):
            raise ValueError("Task or checkpoint already taken")
        rows = samples()
        providers = readings(at, rows)["providers"]
        for who, amount in costs.items():
            if not 0 <= amount <= providers[who]["allowed"]:
                raise ValueError(f"{who} budget unavailable or insufficient")
        state = "running" if owner == "codex" else "claimed"
        db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,?)",
                   (key, owner, period(at), state, codex, claude, datetime.fromtimestamp(at).isoformat()))
        log_period(rows, at, "start", key, costs)


def extend(db, key, codex, claude, at):
    """Spend a checkpoint on closing the active assignment (review fixes, a failing check) within each provider's
    `closing`. One closing step per checkpoint, and that checkpoint then starts no new task. The assignment's period
    stays open until finish, so its use is attributed to autonomous work."""
    costs = dict(codex=codex, claude=claude)
    if not all(amount >= 0 for amount in costs.values()) or not any(amount > 0 for amount in costs.values()):
        raise ValueError("Estimate a positive closing cost")
    with db:
        db.execute("BEGIN IMMEDIATE")
        task = active(db)
        if paused():
            raise ValueError("Paused. Check status first")
        if not task or task["key"] != key or task["state"] == "running":
            raise ValueError("No matching assignment to close. Never extend a running worker")
        if not period(at) or taken(db, at):
            raise ValueError("Checkpoint already taken or outside a checkpoint")
        providers = readings(at, samples())["providers"]
        for who, amount in costs.items():
            if not 0 <= amount <= providers[who]["closing"]:
                raise ValueError(f"{who} closing budget unavailable or insufficient")
        db.execute("INSERT INTO closing VALUES(?,?,?,?,?)",
                   (key, period(at), codex, claude, datetime.fromtimestamp(at).isoformat()))


KEY = re.compile(r"[a-z][a-z0-9-]{0,47}")
DEVICE = re.compile(r"con|prn|aux|nul|(?:com|lpt)[1-9]")
LINK = re.compile(r"https://\S+")
# The checks Chris may except for one provider and one task (19 December 2026). A pause and a missing, failed or stale
# reading are never waived: they mean the capacity is unknown or Chris stopped the work.
GATES = ("contingency", "session", "checkpoint", "reservation")


def check_key(key):
    if not KEY.fullmatch(key) or DEVICE.fullmatch(key):
        raise ValueError("Use a short lowercase task ID with letters, digits and hyphens")


def provider_capacity(rows, who, at, cost, waived):
    """Why provider `who` cannot take `cost` points now, or "" (usage.capacity, plus a failed latest check)."""
    mine = sorted((r for r in rows if r.get("provider") == who), key=lambda r: r["t"])
    if mine and "error" in mine[-1]:
        return "latest reading failed"
    good = [r for r in mine if "week" in r]
    return usage.capacity(good[-1] if good else None, datetime.fromtimestamp(at).astimezone(), paused(), cost,
                          frozenset(waived) & {"contingency", "session"})


def open_task(db, key):
    """The open assignment or interactive task with this key, if any."""
    row = (db.execute("SELECT key FROM tasks WHERE key=? AND state NOT IN ('done','cancelled')", (key,)).fetchone()
           or db.execute("SELECT key FROM interactive WHERE key=? AND state='open'", (key,)).fetchone())
    return row is not None


def open_interactive(db):
    return [row[0] for row in db.execute("SELECT key FROM interactive WHERE state='open' ORDER BY key")]


def begin_interactive(db, key, request, at, *, measured=True):
    """Record the assignment and baseline readings. Only review launches need reviewer capacity."""
    check_key(key)
    if not LINK.fullmatch(request or "") and not re.fullmatch(
            r"codex://threads/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", request or ""):
        raise ValueError("Link Chris's request with an HTTPS or Codex thread link")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if paused():
            raise ValueError("Development is paused")
        if (db.execute("SELECT 1 FROM tasks WHERE key=?", (key,)).fetchone()
                or db.execute("SELECT 1 FROM interactive WHERE key=?", (key,)).fetchone()):
            raise ValueError("Task ID already used")
        if open_interactive(db):
            raise ValueError("An interactive task is already open")
        # The provider columns preserve estimates on historical rows.
        db.execute("INSERT INTO interactive(key,request,state,started) VALUES(?,?,?,?)",
                   (key, request, "open", datetime.fromtimestamp(at).isoformat()))
        log_period(samples() if measured else [], at, "istart", key, {}, {"request": request})


def end_interactive(db, key, state, *, measured=True):
    with db:
        updated = db.execute("UPDATE interactive SET state=? WHERE key=? AND state='open'", (state, key))
        if updated.rowcount != 1:
            raise ValueError("No open interactive task with that ID")
        close_waivers(db, key)
        log_period(samples() if measured else [], time.time(), "iend", key, {}, {"result": state})


def grant(db, gate, provider, key, authorized, at):
    """Record one exception Chris authorized (`authorized`, a link to his words): one check, one provider, one open
    task, until that task finishes."""
    if gate not in GATES:
        raise ValueError(f"Only these checks take an exception: {', '.join(GATES)}")
    if provider not in usage.PROVIDERS:
        raise ValueError("Name the provider: claude or codex")
    if not LINK.fullmatch(authorized or ""):
        raise ValueError("Link Chris's authorization: the https address of his message")
    with db:
        if not open_task(db, key):
            raise ValueError("The exception needs an open assignment or interactive task with that ID")
        db.execute("INSERT INTO exceptions VALUES(?,?,?,?,?,NULL)",
                   (gate, provider, key, authorized, datetime.fromtimestamp(at).isoformat()))


def waivers(db, provider, key):
    rows = db.execute("SELECT gate FROM exceptions WHERE provider=? AND key=? AND closed IS NULL", (provider, key))
    return frozenset(row[0] for row in rows)


def close_waivers(db, key):
    db.execute("UPDATE exceptions SET closed=? WHERE key=? AND closed IS NULL", (datetime.now().isoformat(), key))


def review_block(db, who, mode, key, cost, at, rows, info):
    """Why provider `who` may not start this review, or "", and the exceptions it used."""
    waived = waivers(db, who, key)
    if mode == "interactive":
        if not db.execute("SELECT 1 FROM interactive WHERE key=? AND state='open'", (key,)).fetchone():
            return f"no open interactive task {key}", waived
    else:
        task = active(db)
        if not task or task["key"] != key or task["state"] not in ("claimed", "ready", "failed"):
            return f"no matching assignment {key} waiting for review", waived
        closing_step = db.execute("SELECT COALESCE(SUM({}),0) FROM closing WHERE key=?".format(who), (key,))
        reserved = task[who] + closing_step.fetchone()[0]
        if reserved < cost and "reservation" not in waived:
            return f"the reservation for {key} holds {reserved:g} {who} points, under the review's {cost:g}", waived
        why = schedule_block(info, at)
        if why and "checkpoint" not in waived:
            return why, waived
    return provider_capacity(rows, who, at, cost, waived), waived


def review_check(db, agent, pr, mode, key, fallback_ok, cost, at):
    """Decide which provider reviews pull request `pr` for task `key`: the preferred reviewer `agent` when it passes
    its checks, otherwise, when `fallback_ok`, the author's provider as the fallback reviewer (REVIEW.md). Returns
    (provider, fallback reason) and logs the launch; raises ValueError when neither may start."""
    if mode not in ("autonomous", "interactive"):
        raise ValueError("Say whether the review is autonomous or interactive")
    other = "claude" if agent == "codex" else "codex"
    rows = samples()
    providers = usage.summarize(rows, datetime.fromtimestamp(at).astimezone(), paused())["providers"]
    reasons = []
    for who in (agent, other) if fallback_ok else (agent,):
        why, waived = review_block(db, who, mode, key, cost, at, rows, providers[who])
        if not why:
            fallback = "; ".join(reasons)
            log_period(rows, at, "review", key, {}, dict(mode=mode, task=key, pr=pr, provider=who,
                                                         fallback=fallback, exceptions=sorted(waived)))
            return who, fallback
        reasons.append(f"{who}: {why}")
    raise ValueError("No reviewer may start. " + "; ".join(reasons))


def checkpoint(event, work_left, at):
    """Bracket a scheduled run in the period log. usage_meter.autonomous_windows counts it from its slot's start,
    and, when it closes with work left or never closes, until the next checkpoint opens."""
    log_period(samples(), at, event, "work-left" if work_left else "", {})


def finish(db, key, state):
    with db:
        updated = db.execute("UPDATE tasks SET state=? WHERE key=? AND state IN ('claimed','failed','ready')",
                             (state, key))
        if updated.rowcount != 1:
            raise ValueError("No matching assignment to close. Never release a running worker")
        close_waivers(db, key)
        log_period(samples(), time.time(), "end", state, {})


def worktree(key):
    return Path.home() / "CharacterExport-files" / "Worktrees" / ("codex-" + key)


def worker(db, folder, key, assignment):
    """Run once in the foreground. Preserve the local changes and last message for the coordinator."""
    task = active(db)
    if not task or task["key"] != key or task["state"] != "running":
        raise ValueError("Missing Codex reservation")
    path = worktree(key)
    result = folder / (key + ".txt")
    state = "failed"
    try:
        if paused():
            raise ValueError("Paused before checkout")
        for args in (["fetch", "origin", "master"],
                     ["worktree", "add", "-b", "codex/" + key, str(path), "origin/master"]):
            run(["git", *args], cwd=ROOT, capture_output=True, check=True, timeout=90)
        prompt = (
            "You are the single local Codex worker on assignment " + key + ". Read AGENTS.md. "
            "Do only the task below. Test first. Preserve your changes in this isolated worktree. "
            "Do not delegate, run a reviewer, create PRs, commit, push, merge, deploy or modify any account. "
            "Do not change the coordinator ledger. Do not access private game data. Stop after one bounded step. "
            "Return a short summary of changes, tests, risks and next action to the coordinator. "
            "The coordinator owns publication and the required independent review. Shared Python: "
            + str(folder.parents[1] / ".venv/Scripts/python.exe") + "\n\n" + assignment
        )
        args = [executable(), "exec", "--ephemeral", "--sandbox", "workspace-write",
                "-c", 'forced_login_method="chatgpt"', "-c", 'model_provider="openai"',
                "--output-last-message", str(result), "-"]
        env = {k: v for k, v in os.environ.items() if k not in ("OPENAI_API_KEY", "CODEX_API_KEY")}
        if paused():
            raise ValueError("Paused before dispatch")
        run(args, input=prompt, text=True, encoding="utf8", cwd=path, env=env, timeout=900, check=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not result.is_file() or not result.stat().st_size:
            raise ValueError("Missing final worker report")
        state = "ready"
    finally:
        with db:
            db.execute("UPDATE tasks SET state=? WHERE key=? AND state='running'", (state, key))


def refresh():
    pc = local_dir().parents[1]
    run([sys.executable, "tools/usage_meter.py", "record"], cwd=pc, timeout=180, check=True, capture_output=True)


def status(db):
    at = time.time()
    out = readings(at, samples())
    used = taken(db, at)
    recent = db.execute("SELECT key,owner,state FROM tasks ORDER BY rowid DESC LIMIT 5")
    out.update(period=period(at), period_task=used, active=active(db), interactive=open_interactive(db),
               recent=[dict(r) for r in recent])
    out["can_start"] = (not out["paused"] and not used and not out["active"]
                        and any(out["providers"][who]["allowed"] > 0 for who in ("claude", "codex")))
    out["can_close"] = (not out["paused"] and not used and bool(out["active"])
                        and out["active"]["state"] != "running"
                        and any(out["providers"][who]["closing"] > 0 for who in ("claude", "codex")))
    if out["active"] and out["active"]["owner"] == "codex":
        out["worktree"] = str(worktree(out["active"]["key"]))
    return out


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    actions = p.add_subparsers(dest="action", required=True)
    actions.add_parser("status").add_argument("--fresh", action="store_true")
    for name in ("pause", "resume"):
        actions.add_parser(name)
    for name in ("delegate", "claim"):
        sub = actions.add_parser(name)
        sub.add_argument("key")
        sub.add_argument("--codex", type=float, default=0)
        sub.add_argument("--claude", type=float, default=0)
    sub = actions.add_parser("extend")
    sub.add_argument("key")
    sub.add_argument("--codex", type=float, default=0)
    sub.add_argument("--claude", type=float, default=0)
    sub = actions.add_parser("checkpoint")
    sub.add_argument("event", choices=["open", "close"])
    sub.add_argument("--work-left", action="store_true", help="with close: a PR watcher or review still runs")
    close = actions.add_parser("finish")
    close.add_argument("key")
    close.add_argument("state", choices=["done", "cancelled"])
    sub = actions.add_parser("interactive", help="register one assignment from Chris")
    sub.add_argument("key")
    sub.add_argument("--request", required=True, help="HTTPS or Codex thread link to Chris's request")
    sub = actions.add_parser("interactive-finish")
    sub.add_argument("key")
    sub.add_argument("state", choices=["done", "cancelled"])
    sub = actions.add_parser("except", help="record one exception Chris authorized")
    sub.add_argument("gate", choices=GATES)
    sub.add_argument("--provider", required=True, choices=usage.PROVIDERS)
    sub.add_argument("--key", required=True)
    sub.add_argument("--authorized", required=True, help="https link to Chris's message")
    sub = actions.add_parser("review-check", help="used by tools/review.sh before it starts a reviewer")
    sub.add_argument("agent", choices=usage.PROVIDERS)
    sub.add_argument("pr", type=int)
    kind = sub.add_mutually_exclusive_group(required=True)
    kind.add_argument("--autonomous", metavar="KEY")
    kind.add_argument("--interactive", metavar="KEY")
    sub.add_argument("--fallback-ok", action="store_true")
    sub.add_argument("--cost", type=float, default=usage.REVIEW_COST)
    return p


def main(args):
    folder = local_dir()
    if not (folder / "enabled").is_file():
        raise ValueError("Run on the designated PC checkout through Remote Control")
    with closing(connect(folder)) as db:
        action = args.action
        if action == "review-check":
            refresh()
            mode, key = ("interactive", args.interactive) if args.interactive else ("autonomous", args.autonomous)
            provider, why = review_check(db, args.agent, args.pr, mode, key, args.fallback_ok, args.cost,
                                         time.time())
            print(provider)
            print(why)
            return
        if action in ("interactive", "interactive-finish"):
            measured = True
            try:
                refresh()
            except (OSError, subprocess.SubprocessError):
                measured = False
                print("Usage refresh failed. Check reading times before attributing usage.", file=sys.stderr)
        if action == "interactive":
            begin_interactive(db, args.key, args.request, time.time(), measured=measured)
        if action == "interactive-finish":
            end_interactive(db, args.key, args.state, measured=measured)
        if action == "except":
            grant(db, args.gate, args.provider, args.key, args.authorized, time.time())
        if action in ("pause", "resume"):
            path = meter_dir() / "PAUSE"
            if action == "pause":
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            else:
                path.unlink(missing_ok=True)
            print(json.dumps(dict(paused=paused(), active=active(db))))
            return
        if action == "finish":
            refresh()
            finish(db, args.key, args.state)
        if action == "status" and args.fresh:
            refresh()
        if action == "checkpoint":
            try:
                refresh()
            finally:
                # Logged even when a meter fails: a row without a reading still opens or closes the window.
                checkpoint(args.event, args.work_left, time.time())
        if action == "extend":
            refresh()
            extend(db, args.key, args.codex, args.claude, time.time())
        if action in ("delegate", "claim"):
            if paused() or active(db):
                raise ValueError("Paused or existing assignment. Check status first")
            assignment = sys.stdin.read(8001).strip() if action == "delegate" else ""
            if action == "delegate" and not 0 < len(assignment) <= 8000:
                raise ValueError("Provide a bounded assignment on stdin (1 to 8000 characters)")
            owner = "codex" if action == "delegate" else "claude"
            refresh()
            reserve(db, args.key, owner, args.codex, args.claude, time.time())
            if action == "delegate":
                worker(db, folder, args.key, assignment)
                refresh()
                print((folder / (args.key + ".txt")).read_text(encoding="utf8"))
        print(json.dumps(status(db), indent=2))


if __name__ == "__main__":
    try:
        main(parser().parse_args())
    except (ValueError, sqlite3.Error, OSError, subprocess.SubprocessError) as error:
        print(str(error) if isinstance(error, ValueError) else f"{type(error).__name__}: check status and worktree",
              file=sys.stderr)
        sys.exit(1)
