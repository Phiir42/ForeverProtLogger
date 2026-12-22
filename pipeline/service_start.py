"""Start the PC service (fpl_service.py) from a checkout that a cut-short or failed update may have left broken.

fpl_service.py imports this module before anything else from the checkout, so it uses only the standard library. The
record of an update under way is inputs/auto/update-state.json (fpl_service.UpdateState) with its copy UNDO.
"""
import datetime as dt
import importlib
import json
from pathlib import Path
import runpy
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any

STATE = "update-state.json"
UNDO = "update-undo.json"        # the same record while an update can still need undoing, for when STATE is damaged
LOCK = "requirements.lock"
UNKNOWN = "unknown"              # move_back_to when both copies are damaged: no commit, so nothing is installed or built
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WAIT_S = 60
GIT_S = 120
PIP_S = 900


def read(path: Path) -> dict[str, Any] | None:
    """The JSON object in path, or None when the file is missing or holds anything else. A file that can't be opened
    raises OSError: it may hold the record, so it must not count as empty."""
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def load(work: Path) -> dict[str, Any]:
    """The update state. A damaged STATE is replaced by its copy; without a copy no update was under way, so it starts
    empty. When the copy is damaged too, the commit to move back to is UNKNOWN."""
    state = read(work / STATE)
    if state is None:
        state = read(work / UNDO)
    if state is None:
        return {"move_back_to": UNKNOWN} if (work / UNDO).exists() else {}
    return state


def restore(root: Path, state: dict[str, Any]) -> bool:
    """Put the tracked files back at the recorded commit, and that commit's packages when the update installed
    others. The record stays, so the service then finishes the recovery (fpl_service.stuck_moved_back)."""
    commands = [(["git", "reset", "--hard", str(state["move_back_to"])], GIT_S)]
    if "packages_before" in state:
        commands.append(([sys.executable, "-m", "pip", "install", "--quiet", "--require-hashes", "-r", LOCK], PIP_S))
    try:
        return all(subprocess.run(command, cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  timeout=limit, creationflags=NO_WINDOW).returncode == 0
                   for command, limit in commands)
    except (OSError, subprocess.SubprocessError):
        return False


def imports_work(script: Path) -> bool:
    try:
        return subprocess.run([sys.executable, str(script), "--help"], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=GIT_S, creationflags=NO_WINDOW).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def recover(script: Path, error: Exception, wait: Callable[[float], None] = time.sleep) -> None:
    """script could not import its modules. When an update was under way, restore the checkout, trying until it
    works, and run the restored script in this process, which the scheduled task then still controls. Returns
    when no update was under way: the error is then not one this can mend."""
    root = script.resolve().parents[1]
    work = root / "inputs" / "auto"
    logged = False
    while True:
        try:
            state = load(work)
        except OSError:
            state = None
        if state is not None and not state.get("move_back_to"):
            return
        if not logged:
            logged = True
            try:
                with (work / "service.log").open("a", encoding="utf-8") as log:
                    log.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} The service cannot start from the failed update "
                              f"({type(error).__name__}: {error}); moving the checkout back.\n")
            except OSError:
                pass
        if state and restore(root, state) and imports_work(script):
            for name in [n for n in sys.modules if n == "_paths" or n.partition(".")[0] == "pipeline"]:
                del sys.modules[name]
            importlib.invalidate_caches()
            runpy.run_path(str(script), run_name="__main__")
            sys.exit()
        wait(WAIT_S)
