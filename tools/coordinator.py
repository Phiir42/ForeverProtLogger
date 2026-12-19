"""PC entry point for one coordinator and one worker. See workflow/COORDINATOR.md."""
import argparse
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sqlite3
from subprocess import run
import subprocess
import sys
import time

if __package__:
    from . import coordinator_usage as usage
else:
    import coordinator_usage as usage

executable = usage.executable
ROOT = Path(__file__).resolve().parents[1]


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
        CREATE TABLE IF NOT EXISTS meters(provider TEXT PRIMARY KEY, stamp REAL, used REAL, reset REAL,
                                          short REAL, today REAL);
        CREATE TABLE IF NOT EXISTS tasks(key TEXT PRIMARY KEY, owner TEXT, period TEXT UNIQUE,
                                         state TEXT, codex REAL, claude REAL, started TEXT);
        CREATE TABLE IF NOT EXISTS control(name TEXT PRIMARY KEY);
    """)
    return db


def active(db):
    row = db.execute("SELECT * FROM tasks WHERE state NOT IN ('done','cancelled')").fetchone()
    return dict(row) if row else None


def paused(db):
    return bool(db.execute("SELECT 1 FROM control WHERE name='paused'").fetchone())


def period(at):
    return f"{usage.day(at)}-{usage.checkpoint(at)}"


def reserve(db, key, owner, codex, claude, at):
    """Serialize decisions across terminals. The claim remains active until the coordinator accepts the result."""
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", key):
        raise ValueError("Use a short lowercase task ID with letters, digits and hyphens")
    costs = dict(codex=codex, claude=claude)
    if owner not in costs or not costs[owner] > 0:
        raise ValueError("Estimate a positive cost for the assigned worker")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if paused(db) or active(db):
            raise ValueError("Paused or existing assignment. Check status first")
        if db.execute("SELECT 1 FROM tasks WHERE key=? OR period=?", (key, period(at))).fetchone():
            raise ValueError("Task or checkpoint already taken")
        for who, amount in costs.items():
            if not 0 <= amount <= usage.budget(db, who, at)["available"]:
                raise ValueError(f"{who} budget unavailable or insufficient")
        state = "running" if owner == "codex" else "claimed"
        db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,?)",
                   (key, owner, period(at), state, codex, claude, datetime.fromtimestamp(at).isoformat()))


def finish(db, key, state):
    with db:
        updated = db.execute("UPDATE tasks SET state=? WHERE key=? AND state IN ('claimed','failed','ready')",
                             (state, key))
        if updated.rowcount != 1:
            raise ValueError("No matching assignment to close. Never release a running worker")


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
        if paused(db):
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
            + str(ROOT / ".venv/Scripts/python.exe") + "\n\n" + assignment
        )
        args = [executable(), "exec", "--ephemeral", "--sandbox", "workspace-write",
                "-c", 'forced_login_method="chatgpt"', "-c", 'model_provider="openai"',
                "--output-last-message", str(result), "-"]
        env = {k: v for k, v in os.environ.items() if k not in ("OPENAI_API_KEY", "CODEX_API_KEY")}
        if paused(db):
            raise ValueError("Paused before dispatch")
        run(args, input=prompt, text=True, encoding="utf8", cwd=path, env=env, timeout=900, check=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not result.is_file() or not result.stat().st_size:
            raise ValueError("Missing final worker report")
        state = "ready"
    finally:
        with db:
            db.execute("UPDATE tasks SET state=? WHERE key=? AND state='running'", (state, key))


def refresh(db):
    at = time.time()
    try:
        sample = usage.read_codex(at)
        usage.record(db, "codex", sample, at)
        return True
    except (ValueError, OSError, subprocess.SubprocessError, AttributeError, TypeError):
        return False


def status(db, live):
    at = time.time()
    out = {who: usage.budget(db, who, at) for who in ("codex", "claude")}
    if not live:
        out["codex"].update(available=0, reason="live read failed, last reading only")
    taken = db.execute("SELECT key FROM tasks WHERE period=?", (period(at),)).fetchone()
    recent = db.execute("SELECT key,owner,state FROM tasks ORDER BY rowid DESC LIMIT 5")
    out.update(paused=paused(db), period=period(at), period_task=taken[0] if taken else None, active=active(db),
               recent=[dict(r) for r in recent])
    out["can_start"] = (not out["paused"] and not taken and not out["active"]
                        and any(out[who]["available"] > 0 for who in ("claude", "codex")))
    if out["active"] and out["active"]["owner"] == "codex":
        out["worktree"] = str(worktree(out["active"]["key"]))
    return out


def claude_line(db):
    """Claude Code supplies this payload on stdin. Never save it or query Codex on a redraw."""
    try:
        at = time.time()
        sample = usage.claude_sample(json.load(sys.stdin), at)
        usage.record(db, "claude", sample, at)
    except (ValueError, TypeError, AttributeError):
        print("Claude weekly usage unavailable")
        return
    print(f"Claude weekly {sample['used']:g}% used")


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    actions = p.add_subparsers(dest="action", required=True)
    for name in ("status", "claude-line", "pause", "resume"):
        actions.add_parser(name)
    for name in ("delegate", "claim"):
        sub = actions.add_parser(name)
        sub.add_argument("key")
        sub.add_argument("--codex", type=float, default=0)
        sub.add_argument("--claude", type=float, default=0)
    close = actions.add_parser("finish")
    close.add_argument("key")
    close.add_argument("state", choices=["done", "cancelled"])
    return p


def main(args):
    folder = local_dir()
    if not (folder / "enabled").is_file():
        raise ValueError("Run on the designated PC checkout through Remote Control")
    with closing(connect(folder)) as db:
        action = args.action
        if action == "claude-line":
            return claude_line(db)
        if action in ("pause", "resume"):
            with db:
                db.execute("INSERT OR IGNORE INTO control VALUES('paused')" if action == "pause"
                           else "DELETE FROM control WHERE name='paused'")
            print(json.dumps(dict(paused=paused(db), active=active(db))))
            return
        if action == "finish":
            finish(db, args.key, args.state)
        live = refresh(db)
        if action in ("delegate", "claim"):
            if not live and args.codex:
                raise ValueError("Live Codex reading required")
            assignment = sys.stdin.read(8001).strip() if action == "delegate" else ""
            if action == "delegate" and not 0 < len(assignment) <= 8000:
                raise ValueError("Provide a bounded assignment on stdin (1 to 8000 characters)")
            owner = "codex" if action == "delegate" else "claude"
            reserve(db, args.key, owner, args.codex, args.claude, time.time())
            if action == "delegate":
                worker(db, folder, args.key, assignment)
                live = refresh(db)
                print((folder / (args.key + ".txt")).read_text(encoding="utf8"))
        print(json.dumps(status(db, live), indent=2))


if __name__ == "__main__":
    try:
        main(parser().parse_args())
    except (ValueError, sqlite3.Error, OSError, subprocess.SubprocessError) as error:
        print(str(error) if isinstance(error, ValueError) else f"{type(error).__name__}: check status and worktree",
              file=sys.stderr)
        sys.exit(1)
