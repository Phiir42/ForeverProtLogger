"""Optional job notes. Existing sessions can finish their records without blocking other sessions."""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import TextIO

PATH = Path(__file__).resolve().parents[1] / ".claude" / "pending-jobs.json"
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


def _find(state: dict, job_id: int) -> dict:
    for job in state["jobs"]:
        if job.get("id") == job_id:
            return job
    raise SystemExit(f"no pending job {job_id}; run `{SCRIPT} list`")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="record a PC job or review this thread waits on")
    add.add_argument("job")
    how = add.add_mutually_exclusive_group()
    how.add_argument("--meanwhile", help="the independent task done while the job runs")
    how.add_argument("--idle", help="why nothing independent remains (allows one stop)")
    for name, text in (("meanwhile", "the next independent task"), ("idle", "why nothing independent remains")):
        cmd = sub.add_parser(name, help=f"set {text} for a job")
        cmd.add_argument("id", type=int)
        cmd.add_argument("text")
    for name, text in (("meanwhile-done", "mark the job's task done"), ("done", "remove a finished job")):
        sub.add_parser(name, help=text).add_argument("id", type=int)
    sub.add_parser("list", help="print the record")
    sub.add_parser("hook", help=argparse.SUPPRESS)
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
        # Sessions may have cached the hook command before their checkout updated.
        return 0
    state = load(path)
    if args.command == "list":
        stdout.write(json.dumps(state["jobs"], indent=2) + "\n")
        return 0
    _edit(args, state, now)
    save(path, state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
