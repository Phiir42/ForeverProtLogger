"""The lock that lets one process at a time change a checkout's generated files or its code.

fpl_refresh.py holds it while it builds tables or scans logs, and fpl_service.py holds it while it updates the
checkout, so a code update never lands in the middle of a build. While an update that changes the table code
waits for a running build to finish, fpl_service.py keeps the file update-waiting fresh in the same folder, and
fpl_refresh.py starts no new build while it is (builds_held), so the update gets the lock when the build ends.
"""
from collections.abc import Iterator
from contextlib import contextmanager
import errno
from pathlib import Path
import sys
import time

BUILD_LOCK = "refresh.lock"
# Held during every code update. An update that leaves the table code alone goes in while a build holds BUILD_LOCK, so
# that lock alone keeps no update out; tools/install-refresh-task.ps1 and a recovery hold both.
UPDATE_LOCK = "update.lock"
HOLD_FILE = "update-waiting"
HOLD_S = 600        # an update-waiting file older than this is ignored: the service that wrote it has stopped


class RefreshBusy(Exception):
    """Another process is updating this checkout's calibration files, tables or code."""


@contextmanager
def checkout_lock(folder: str | Path, name: str = BUILD_LOCK) -> Iterator[None]:
    """Lock byte 0 of <folder>/<name> without waiting. The operating system releases it on process exit."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / name).open("a+b") as lock:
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
def recovery_lock(folder: str | Path) -> Iterator[None]:
    """Both locks, in the order an update takes them."""
    with checkout_lock(folder, UPDATE_LOCK), checkout_lock(folder):
        yield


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
        return time.time() - (Path(folder) / HOLD_FILE).stat().st_mtime < HOLD_S
    except OSError:
        return False
