"""Pause and resume the PC service: the builds of new tables and the updates of this PC's addon.

    python tools/pause_builds.py            say in a window whether they are on, and offer to change it
    python tools/pause_builds.py --pause    stop them, also a build that runs now
    python tools/pause_builds.py --resume   start them again

While paused no Python of the service runs, also after a restart of the PC, until you resume. The tables and the addon that
are installed stay. Run it from the main checkout."""
import argparse
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline import child_process, pc_service

TASK = "ForeverProtLogger refresh"      # tools/install-refresh-task.ps1 registers it
TITLE = "ForeverProtLogger builds"
# The service looks for the pause every LOOP_S, then ends its watcher. An update that is being installed finishes first.
WAIT_S = 2 * pc_service.LOOP_S
# Windows ignores a start while the paused service's own task is still ending, so the start is looked at and repeated.
START_S, STARTS = 20, 3
YES_NO, ICON, IN_FRONT, YES = 0x4, 0x40, 0x10000, 6     # MessageBoxW's flags and its answer


def ended(wait_s: float, names: tuple[str, ...] = ("service.lock", child_process.WATCHER_LOCK)) -> bool:
    """Whether neither the service nor a watcher runs. Each holds its lock for as long as it does."""
    try:
        for name in names:
            with child_process.only_one(pc_service.WORK / name, wait_s):
                pass
    except BlockingIOError:
        return False
    return True


def started() -> bool:
    """Whether the service runs within START_S. One that is still leaving counts too: its supervisor looks for the pause once
    more after it, finds none and starts it again."""
    end = time.monotonic() + START_S
    while ended(0, ("service.lock",)):
        if time.monotonic() >= end:
            return False
        time.sleep(1)
    return True


def pause() -> tuple[bool, str]:
    pc_service.WORK.mkdir(parents=True, exist_ok=True)
    pc_service.pause_file().touch()
    if ended(WAIT_S):
        return True, "Paused. Nothing runs in the background until you resume, also after a restart."
    return False, ("The pause is set, but the service still runs. It may be installing an update, which takes up to 15 "
                   "minutes, and it stops after that.")


def resume() -> tuple[bool, str]:
    pc_service.pause_file().unlink(missing_ok=True)
    said = "it did not start."
    for _ in range(STARTS):
        run = subprocess.run(["schtasks", "/run", "/tn", TASK], capture_output=True, text=True,
                             creationflags=pc_service.NO_WINDOW)
        if run.returncode:
            said = run.stderr.strip()
        elif started():
            return True, "Resumed. This PC builds new tables and installs updates again."
    return False, f"The pause is off, but Windows did not start the service: {said}"


def window(text: str, flags: int = 0) -> int:
    import ctypes
    return ctypes.windll.user32.MessageBoxW(None, text, TITLE, ICON | IN_FRONT | flags)     # type: ignore[attr-defined]


def ask() -> int:
    if pc_service.pause_file().exists():
        state = "are paused" if ended(0) else "are about to pause. The service finishes something first"
        question, change = f"The background builds {state}.\n\nResume them?", resume
    else:
        question, change = ("The background builds are on.\n\nPause them? A build that runs now is stopped. This PC then makes "
                            "no new tables and installs no updates until you resume."), pause
    if window(question, YES_NO) != YES:
        return 0
    ok, said = change()
    window(said)
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--pause", action="store_true", help="stop the service and its builds until --resume")
    what.add_argument("--resume", action="store_true", help="start the service again")
    args = ap.parse_args()
    if not (args.pause or args.resume):
        return ask()
    ok, said = pause() if args.pause else resume()
    print(said)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
