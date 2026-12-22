"""Undo an update of the PC service's checkout that failed or was cut short, and read the record of it.

The scheduled task's launcher (tools/service_launcher.py) runs a copy of this file kept outside the checkout, so no
update can break it. It uses only the standard library, because an update may also have broken the installed
packages. fpl_service.py imports the same code to read the record, inputs/auto/update-state.json (its UpdateState) with
the second copy UNDO.

The installed copy changes only when tools/install-refresh-task.ps1 runs again, so a new version of the service must
keep writing what is read here (move_back_to, packages_before and the checksum) as an older copy expects it.
"""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

SERVICE = "pipeline/fpl_service.py"
STATE = "update-state.json"
UNDO = "update-undo.json"        # the same record while an update can still need undoing, for when STATE is damaged
CHECK = "check"                  # the field with the checksum of the others
LOCK = "requirements.lock"
UNKNOWN = "unknown"              # move_back_to when both copies are damaged: nothing is installed or built
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WAIT_S = 60
GIT_S = 120
PIP_S = 900


def digest(state: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


def sealed(state: dict[str, Any]) -> dict[str, Any]:
    """The state as the service saves it: with a checksum, so a copy with any field lost or changed is not used."""
    return {**state, CHECK: digest(state)}


def read(path: Path) -> dict[str, Any] | None:
    """The state in path without its checksum, or None when the file is missing or doesn't match it. A file that can't
    be opened raises OSError: it may hold the record, so it must not count as empty."""
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    if not isinstance(found, dict):
        return None
    check = found.pop(CHECK, None)
    return found if check == digest(found) else None


def load(work: Path) -> dict[str, Any]:
    """The update state. UNDO holds the same record while an update may need undoing and is deleted after STATE is saved
    without one, so while it exists it decides, whatever a damaged STATE says. If it is left over from an
    update that was kept, the service moves back once and installs that update again. When neither file is
    usable the commit to move back to is UNKNOWN; with no UNDO, a damaged STATE starts empty."""
    if not (work / UNDO).exists():
        state = read(work / STATE)
        return unsealed(work / STATE) if state is None else state
    for name in (UNDO, STATE):
        state = read(work / name)
        if state and state.get("move_back_to"):
            return state
    return {"move_back_to": UNKNOWN}


def unsealed(path: Path) -> dict[str, Any]:
    """What still matters in the state of a service version that wrote no checksum and no UNDO: the commit to move back
    to. The rest is which commits it tried last."""
    try:
        head = json.loads(path.read_text(encoding="utf-8"))["move_back_to"]
        return {"move_back_to": head} if re.fullmatch(r"[0-9a-f]{40,64}", head) else {}
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return {}


def end_stale(work: Path, name: str) -> int | None:
    """End the process named in work/name (a service or watcher that an ended supervisor left) with its child
    processes, if it still runs as Python and isn't this process. Returns its number when it was ended."""
    try:
        pid = int((work / name).read_text(encoding="ascii"))
    except (OSError, ValueError):
        return None
    if os.name != "nt" or pid in (os.getpid(), os.getppid()):       # the parent is the venv's python.exe stub
        return None
    try:
        listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                                text=True, creationflags=NO_WINDOW, timeout=60).stdout
        if re.match(r'^"pythonw?\.exe"', listed.strip(), re.IGNORECASE):
            kill_tree(pid)
            return pid
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def kill_tree(pid: int) -> None:
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW,
                       timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass


def run(root: Path, command: list[str], limit: float) -> str | None:
    """The command's output, or None when it failed, timed out or could not start."""
    try:
        done = subprocess.run(command, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True, timeout=limit, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def restore(root: Path, state: dict[str, Any]) -> bool:
    """Put the tracked files back at the recorded commit, and that commit's packages when the update installed
    others. The record stays, so the service then finishes the recovery (fpl_service.stuck_moved_back)."""
    head = state["move_back_to"]
    there = (run(root, ["git", "rev-parse", "HEAD"], GIT_S) == head
             and run(root, ["git", "status", "--porcelain", "--untracked-files=no"], GIT_S) == "")
    if not there and run(root, ["git", "reset", "--hard", head], GIT_S) is None:
        return False
    return "packages_before" not in state or run(
        root, [sys.executable, "-m", "pip", "install", "--quiet", "--require-hashes", "-r", LOCK], PIP_S) is not None


def recover(root: Path, lock: Callable[[Path], AbstractContextManager[None]],
            wait: Callable[[float], None] = time.sleep) -> None:
    """Return once the checkout may run: no update was under way, or the checkout and packages from before it are
    back and the service loads. None of the update's own code runs before that, because it may load and
    still be the code whose tests failed. Ending the scheduled task leaves its service and watcher running, so they are
    ended first: an update they had begun must not go on while it is undone. lock is
    checkout_lock.checkout_lock, passed in because the launcher imports it from outside the checkout."""
    work = root / "inputs" / "auto"
    logged = False
    while True:
        for name in ("service.pid", "watcher.pid"):
            end_stale(work, name)
        try:
            if not load(work).get("move_back_to"):
                return
            with lock(work):
                state = load(work)
                if restore(root, state) and run(root, [sys.executable, str(root / SERVICE), "--help"],
                                                GIT_S) is not None:
                    return
        except Exception:               # a held lock or a file in use; nothing may end the launcher
            pass
        if not logged:
            logged = True
            try:
                with (work / "service.log").open("a", encoding="utf-8") as log:
                    log.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} The service can't start: an update was not "
                              "finished and the checkout or its packages can't be restored yet. Trying every minute.\n")
            except OSError:
                pass
        wait(WAIT_S)
