"""Start the PC service (fpl_service.py), first undoing an update that failed or was cut short.

tools/install-refresh-task.ps1 copies this file outside the checkout and the scheduled task runs the copy, so no update
can break it: `pythonw -I service_launcher.py <checkout> [fpl_service.py's arguments]`. It uses only the standard
library, because an update may also have broken the installed packages. fpl_service.py imports the same code to read the
record of an update, inputs/auto/update-state.json (its UpdateState) with the second copy UNDO.

The installed copy changes only when the installer runs again, so a new version of the service must keep writing the
keys read here (move_back_to, applying, packages_before) as an older copy expects them.
"""
import datetime as dt
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any

SERVICE = "pipeline/fpl_service.py"
STATE = "update-state.json"
UNDO = "update-undo.json"        # the same record while an update can still need undoing, for when STATE is damaged
LOCK = "requirements.lock"
UNKNOWN = "unknown"              # move_back_to when both copies are damaged: nothing is installed or built
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WAIT_S = 60
GIT_S = 120
PIP_S = 900


def read(path: Path) -> dict[str, Any] | None:
    """The state in path, or None when the file is missing or damaged. A file that can't be opened raises OSError: it
    may hold the record, so it must not count as empty."""
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    if not isinstance(found, dict):
        return None
    # The service saves "applying" only together with the commit to move back to.
    if "move_back_to" in found or "applying" in found:
        head = found.get("move_back_to")
        if not isinstance(head, str) or not (head == UNKNOWN or re.fullmatch(r"[0-9a-f]{40,64}", head)):
            return None
    packages = found.get("packages_before")
    if packages is not None and not (isinstance(packages, list) and all(isinstance(p, str) for p in packages)):
        return None
    return found


def load(work: Path) -> dict[str, Any]:
    """The update state. UNDO holds the same record while an update may need undoing and is deleted after STATE is saved
    without one, so while it exists it decides, whatever a damaged STATE says. If it is left over from an
    update that was kept, the service moves back once and installs that update again. When neither file is
    usable the commit to move back to is UNKNOWN; with no UNDO, a damaged STATE starts empty."""
    if not (work / UNDO).exists():
        return read(work / STATE) or {}
    for name in (UNDO, STATE):
        state = read(work / name)
        if state and state.get("move_back_to"):
            return state
    return {"move_back_to": UNKNOWN}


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


def recover(root: Path, wait: Callable[[float], None] = time.sleep) -> None:
    """Return once the checkout may run: no update was under way, or the checkout and packages from before it are
    back and the service loads. None of the update's own code runs before that, because it may load and
    still be the code whose tests failed."""
    work = root / "inputs" / "auto"
    logged = False
    while True:
        try:
            state = load(work)
            if not state.get("move_back_to"):
                return
            if restore(root, state) and run(root, [sys.executable, str(root / SERVICE), "--help"], GIT_S) is not None:
                return
        except OSError:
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


def main() -> None:
    """Run the service in this process, so that ending the scheduled task still ends the supervisor."""
    root = Path(sys.argv[1]).resolve()
    recover(root)
    script = root / SERVICE
    sys.argv = [str(script), *sys.argv[2:]]
    sys.path.insert(0, str(script.parent))       # where Python itself puts a script's folder; _paths.py is there
    runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    main()
