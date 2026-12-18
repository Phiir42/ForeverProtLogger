"""The PC jobs and reviews a Claude Code thread is waiting on, and the Stop hook that keeps it working meanwhile.

A thread that starts a job on Chris's PC (Remote Control) or waits on a review records it here in the same step,
with the task it does while it waits:

    python tools/pending_jobs.py add "score build for PR 401" --meanwhile "tests for the hook"

`.claude/settings.json` runs `python tools/pending_jobs.py hook` when Claude Code is about to end a turn. While a
recorded job is open the hook refuses the stop and tells the thread to keep working on its task, or to name the
next one. The thread can still stop when it records why nothing independent remains (`idle`), which allows one
stop, or when the job is finished (`done`). The hook gives way after MAX_BLOCKS refusals in a row within one stop
and ignores jobs older than MAX_AGE_HOURS, so a forgotten record cannot hold a thread forever.

The record is `.claude/pending-jobs.json` in this checkout. It is local to the thread's machine and not committed.
Two sessions that share one checkout share the record and block each other; give each its own worktree."""
import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TextIO

PATH = Path(__file__).resolve().parents[1] / ".claude" / "pending-jobs.json"
# Judgement: three refusals in one stop are enough for a thread to act on the reason; more would be a loop.
MAX_BLOCKS = 3
# Judgement: the longest PC job (the score build) takes under an hour; a record past 12 hours was forgotten.
MAX_AGE_HOURS = 12
SCRIPT = "python tools/pending_jobs.py"


def load(path: Path) -> dict:
    """The record at path, or an empty one when the file is missing or unreadable."""
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"jobs": [], "blocks": 0}
    if not isinstance(state, dict) or not isinstance(state.get("jobs"), list):
        return {"jobs": [], "blocks": 0}
    state.setdefault("blocks", 0)
    return state


def save(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def _open(job: dict, now: datetime) -> bool:
    try:
        started = datetime.fromisoformat(job["started"])
    except (KeyError, TypeError, ValueError):
        return False
    # The commands write UTC times with an offset; a time without one was edited by hand and cannot be compared.
    return started.tzinfo is not None and now - started <= timedelta(hours=MAX_AGE_HOURS)


def _ask(job: dict) -> str:
    head = f"Job {job['id']} ({job.get('job')}) is still pending."
    if job.get("meanwhile") and not job.get("meanwhile_done"):
        return (f"{head} Keep working on the task you named for it: {job['meanwhile']}. When that task is done, run "
                f"`{SCRIPT} meanwhile-done {job['id']}`.")
    return (f"{head} Start the next task that does not depend on it and record it with "
            f"`{SCRIPT} meanwhile {job['id']} \"<task>\"`.")


def decide(state: dict, now: datetime, continuing: bool) -> str | None:
    """The reason to refuse this stop, or None to allow it. continuing: Claude Code's stop_hook_active, true when
    the turn already went on because of this hook. Updates state's refusal count and uses up idle reasons."""
    waiting = [j for j in state["jobs"] if _open(j, now)]
    idle = [j for j in waiting if j.get("idle")]
    state["blocks"] = state.get("blocks", 0) + 1 if continuing else 1
    if len(idle) == len(waiting) or state["blocks"] > MAX_BLOCKS:
        for job in idle:
            job["idle"] = None
        state["blocks"] = 0
        return None
    asks = [_ask(j) for j in waiting if j not in idle]
    return " ".join(asks) + (f" If nothing independent is left, run `{SCRIPT} idle <id> \"<why>\"` (allows one stop)."
                             f" When the job has finished, run `{SCRIPT} done <id>`.")


def _find(state: dict, job_id: int) -> dict:
    for job in state["jobs"]:
        if job.get("id") == job_id:
            return job
    raise SystemExit(f"no pending job {job_id}; run `{SCRIPT} list`")


def _hook(path: Path, now: datetime, stdin: TextIO, stdout: TextIO) -> int:
    try:
        event = json.loads(stdin.read() or "{}")
    except ValueError:
        event = {}
    if not path.exists():
        return 0
    state = load(path)
    reason = decide(state, now, bool(isinstance(event, dict) and event.get("stop_hook_active")))
    save(path, state)
    if reason:
        stdout.write(json.dumps({"decision": "block", "reason": reason}) + "\n")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="record a PC job or review this thread waits on")
    add.add_argument("job")
    how = add.add_mutually_exclusive_group(required=True)
    how.add_argument("--meanwhile", help="the independent task done while the job runs")
    how.add_argument("--idle", help="why nothing independent remains (allows one stop)")
    for name, text in (("meanwhile", "the next independent task"), ("idle", "why nothing independent remains")):
        cmd = sub.add_parser(name, help=f"set {text} for a job")
        cmd.add_argument("id", type=int)
        cmd.add_argument("text")
    for name, text in (("meanwhile-done", "mark the job's task done"), ("done", "remove a finished job")):
        sub.add_parser(name, help=text).add_argument("id", type=int)
    sub.add_parser("list", help="print the record")
    sub.add_parser("hook", help="Claude Code Stop hook: reads the event on stdin")
    return parser


def _edit(args: argparse.Namespace, state: dict, now: datetime) -> None:
    if args.command == "add":
        next_id = max((j.get("id", 0) for j in state["jobs"]), default=0) + 1
        state["jobs"].append({"id": next_id, "job": args.job, "started": now.isoformat(),
                              "meanwhile": args.meanwhile, "meanwhile_done": False, "idle": args.idle})
        return
    job = _find(state, args.id)
    if args.command == "meanwhile":
        job.update(meanwhile=args.text, meanwhile_done=False, idle=None)
    elif args.command == "idle":
        job["idle"] = args.text
    elif args.command == "meanwhile-done":
        job["meanwhile_done"] = True
    else:
        state["jobs"].remove(job)


def main(argv: list[str] | None = None, path: Path = PATH, now: datetime | None = None,
         stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> int:
    args = _parser().parse_args(argv)
    now = now or datetime.now(timezone.utc)
    if args.command == "hook":
        return _hook(path, now, stdin, stdout)
    state = load(path)
    if args.command == "list":
        stdout.write(json.dumps(state["jobs"], indent=2) + "\n")
        return 0
    _edit(args, state, now)
    save(path, state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
