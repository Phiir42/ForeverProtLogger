"""PC pause control and the reviewer availability check that tools/review.sh runs. See REVIEW.md."""
import argparse
from datetime import datetime
import json
from pathlib import Path
from subprocess import run
import subprocess
import sys
import time

if __package__:
    from . import usage_meter as usage
else:
    import usage_meter as usage

ROOT = Path(__file__).resolve().parents[1]


def local_dir():
    """The PC marks its main checkout with fpl-coordinator/enabled in the Git directory, which linked worktrees share.
    A cloud clone has a different Git directory. The folder also keeps the retired task ledger as history."""
    common = run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=ROOT, check=True,
                 capture_output=True, text=True).stdout.strip()
    return Path(common) / "fpl-coordinator"


def meter_dir():
    return local_dir().parents[1] / "inputs/auto/usage"


def paused():
    return (meter_dir() / "PAUSE").exists()


def samples():
    return usage.load(meter_dir() / "readings.jsonl")


def provider_capacity(rows, who, at):
    mine = [row for row in rows if row.get("provider") == who]
    latest = max(reversed(mine), key=lambda row: row["t"], default=None)
    if latest and "error" in latest:
        return "latest reading failed"
    return usage.capacity(latest, datetime.fromtimestamp(at).astimezone(), paused())


def review_check(agent, pr, fallback_ok, at, reason=""):
    """The reviewer that may start for a pull request, logged with its readings in the period log. reason is the
    launcher's stated fallback reason (review.sh --fallback): the named reviewer is already the fallback, so only it
    is checked and the reason goes into the log."""
    other = "claude" if agent == "codex" else "codex"
    rows = samples()
    reasons = []
    for who in (agent, other) if fallback_ok and not reason else (agent,):
        why = provider_capacity(rows, who, at)
        if not why:
            fallback = reason or "; ".join(reasons)
            latest = {row["provider"]: row for row in sorted(rows, key=lambda row: row["t"])}
            usage.append_period(meter_dir() / "periods.jsonl", "review", f"pr-{pr}",
                                datetime.fromtimestamp(at), list(latest.values()),
                                dict(pr=pr, provider=who, fallback=fallback))
            return who, fallback
        reasons.append(f"{who}: {why}")
    raise ValueError("No reviewer may start. " + "; ".join(reasons))


def refresh():
    pc = local_dir().parents[1]
    run([sys.executable, "tools/usage_meter.py", "record"], cwd=pc, timeout=180, check=True, capture_output=True)


def status():
    out = usage.summarize(samples(), datetime.fromtimestamp(time.time()).astimezone(), paused())
    for info in out["providers"].values():
        # The error text can hold private details; `why` already says the reading failed.
        info.pop("last_error", None)
    return out


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    actions = p.add_subparsers(dest="action", required=True)
    actions.add_parser("status").add_argument("--fresh", action="store_true")
    for name in ("pause", "resume"):
        actions.add_parser(name)
    sub = actions.add_parser("review-check", help="used by tools/review.sh before it starts a reviewer")
    sub.add_argument("agent", choices=usage.PROVIDERS)
    sub.add_argument("pr", type=int)
    choice = sub.add_mutually_exclusive_group()
    choice.add_argument("--fallback-ok", action="store_true")
    choice.add_argument("--fallback", metavar="REASON", default="",
                        help="the named reviewer is the fallback for this stated reason; it is logged")
    return p


def main(args):
    if not (local_dir() / "enabled").is_file():
        raise ValueError("Run on the designated PC checkout through Remote Control")
    action = args.action
    if action == "review-check":
        if paused():
            raise ValueError("Development is paused")
        refresh()
        provider, why = review_check(args.agent, args.pr, args.fallback_ok, time.time(), args.fallback.strip())
        print(provider)
        print(why)
        return
    if action in ("pause", "resume"):
        path = meter_dir() / "PAUSE"
        if action == "pause":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        else:
            path.unlink(missing_ok=True)
        print(json.dumps(dict(paused=paused())))
        return
    if args.fresh:
        refresh()
    print(json.dumps(status(), indent=2))


if __name__ == "__main__":
    try:
        main(parser().parse_args())
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(str(error) if isinstance(error, ValueError) else f"{type(error).__name__}: check the PC checkout",
              file=sys.stderr)
        sys.exit(1)
