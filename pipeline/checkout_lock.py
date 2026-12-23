"""The lock that lets one process at a time change a checkout's generated files or its code.

fpl_refresh.py holds it while it builds tables or scans logs, and fpl_service.py holds it while it updates the
checkout, so a code update never lands in the middle of a build. While an update that changes the table code
waits for a running build to finish, fpl_service.py keeps the file update-waiting fresh in the same folder, and
fpl_refresh.py starts no new build while it is (builds_held), so the update gets the lock when the build ends.
"""
from collections.abc import Iterator
from contextlib import contextmanager
import errno
import os
from pathlib import Path
import sys
import time

from pipeline import locations

PULSE = "watcher-pulse"
HOLD_FILE = "update-waiting"
HOLD_S = 600        # an update-waiting file older than this is ignored: the service that wrote it has stopped


class RefreshBusy(Exception):
    """Another process is updating this checkout's calibration files, tables or code."""


@contextmanager
def checkout_lock(folder: str | Path) -> Iterator[None]:
    """Lock byte 0 of <folder>/refresh.lock without waiting. The operating system releases it on process exit."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "refresh.lock").open("a+b") as lock:
        try:
            if sys.platform == "win32":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            raise RefreshBusy("Another refresh is running in this checkout.") from exc
        yield


@contextmanager
def build_lock(folder: str | Path) -> Iterator[None]:
    """checkout_lock for a table build. RefreshBusy also when another installed version publishes now
    (locations.publisher), so a watcher left over from one builds nothing."""
    with checkout_lock(folder):
        if not locations.publisher():
            raise RefreshBusy("Another installed version builds the tables.")
        yield


def pulse(folder: str | Path) -> None:
    """The watcher completed a pass of its loop: add a byte to watcher-pulse. version_service.Watcher.trial empties the
    file and counts the bytes; later passes only change the file's time, which Watcher.hangs reads."""
    path = Path(folder) / PULSE
    try:
        if path.exists() and path.stat().st_size >= 100:
            os.utime(path)
        else:
            with path.open("ab") as out:
                out.write(b".")
    except OSError:
        pass


PREVIOUS = "checkout-before"


def remember_checkout(folder: Path, head: str) -> None:
    """Keep the last verified commit independently of update-state.json before Git can change any file."""
    folder.mkdir(parents=True, exist_ok=True)
    temp = folder / (PREVIOUS + ".tmp")
    with temp.open("w", encoding="ascii") as out:
        out.write(head)
        out.flush()
        os.fsync(out.fileno())
    os.replace(temp, folder / PREVIOUS)


def previous_checkout(folder: Path) -> str | None:
    try:
        head = (folder / PREVIOUS).read_text(encoding="ascii")
    except FileNotFoundError:
        return None
    if len(head) != 40 or any(c not in "0123456789abcdef" for c in head):
        raise OSError(f"Invalid recovery commit in {folder / PREVIOUS}")
    return head


def forget_checkout(folder: Path) -> None:
    (folder / PREVIOUS).unlink(missing_ok=True)


def hold_builds(folder: str | Path) -> None:
    """Ask the watcher to start no build for HOLD_S seconds; call again to extend."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / HOLD_FILE).write_text(f"{time.time():.0f}\n", encoding="ascii")


def release_builds(folder: str | Path) -> None:
    try:
        (Path(folder) / HOLD_FILE).unlink()
    except FileNotFoundError:
        pass


def builds_held(folder: str | Path) -> bool:
    """True while a code update waits for the lock and its update-waiting file is younger than HOLD_S."""
    try:
        (Path(folder) / PREVIOUS).stat()
    except FileNotFoundError:
        pass
    except OSError:
        return True
    else:
        return True
    try:
        return time.time() - (Path(folder) / HOLD_FILE).stat().st_mtime < HOLD_S
    except OSError:
        return False
