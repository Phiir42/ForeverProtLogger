"""Which code may change the shared results, and the lock that makes the answer hold until a change is done.

Shared results are the files that outlive the code that wrote them: the generated tables in inputs/, everything in
inputs/auto except the services' own state (OWN), and the installed addon. generated.replace() and generated.remove() ask
permit() for each file they change, so every process of a version is checked at the moment it writes: also a script that
a build started, or a run analysis that began before another version took over. tools/deploy.ps1 does the same for the
addon's files.

permit() holds inputs/auto/publish.lock, asks locations.publisher() and lets the caller change the file. The right to
publish passes on only inside changing(), which holds the same lock, so it can't pass on between the question and the
change. The lock is held for a file or for one group of files, never while a table is computed.

Locks are taken in this order: refresh.lock (checkout_lock.py), then publish.lock."""
from collections.abc import Iterator
from contextlib import contextmanager
import errno
import os
from pathlib import Path
import sys
import threading
import time

from pipeline import locations

LOCK = "publish.lock"
AT = 1024           # the locked byte. It lies behind the text, because Windows lets no other process read a locked byte
WAIT_S = 30         # a judgement: tools/deploy.ps1 holds the lock for a few seconds, a table installation for less
# Files of the services themselves: written by a version before it may publish and by the installer and the launcher.
OWN = {LOCK, "refresh.lock", "installation.json", "version-state.json", "update-state.json", "last-update.md",
       "paired-status.txt", "health-update.json", "health-service.json"}

_inside = threading.RLock()     # one thread of this process at a time; the same thread can enter again
_depth = 0
_changing = False


class NotPublisher(OSError):
    """Another installed version publishes results now."""


class Busy(OSError):
    """Another process has held publish.lock for WAIT_S. Its number is in the file."""


def shared(path: str | Path) -> bool:
    """Whether the file is one of the shared results of this code's installation."""
    file = Path(os.path.normcase(os.path.abspath(path)))
    inputs = Path(os.path.normcase(os.path.abspath(locations.INPUTS)))
    if file.is_relative_to(inputs / "auto"):
        return file.parent != inputs / "auto" or file.name not in OWN
    if file.parent == inputs:
        return True
    # <game>/Interface/AddOns/ForeverProtLogger, wherever this installation's settings lead (destinations.py checks that)
    return [p.casefold() for p in file.parent.parts[-3:]] == ["interface", "addons", "foreverprotlogger"]


def _lock(file: int) -> None:
    if sys.platform == "win32":
        import msvcrt
        os.lseek(file, AT, os.SEEK_SET)
        msvcrt.locking(file, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def _locked() -> Iterator[None]:
    global _depth
    with _inside:
        if not _depth:
            path = locations.WORK / LOCK
            path.parent.mkdir(parents=True, exist_ok=True)
            file = os.open(path, os.O_RDWR | os.O_CREAT)
        try:
            end = time.monotonic() + WAIT_S
            while not _depth:
                try:
                    _lock(file)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                        raise
                    if time.monotonic() > end:
                        raise Busy(f"Another process has been publishing for {WAIT_S} s ({path.name}).") from exc
                time.sleep(0.05)
            if not _depth:
                os.lseek(file, 0, os.SEEK_SET)
                os.write(file, f"{os.getpid():<20}".encode("ascii"))
            _depth += 1
            try:
                yield
            finally:
                _depth -= 1
        finally:
            if not _depth:
                os.close(file)              # which releases the lock


@contextmanager
def permit(*paths: str | Path) -> Iterator[None]:
    """Hold the right to publish while the caller changes the files. NotPublisher when this code doesn't have it, Busy when
    another process keeps the lock. Nothing is asked when none of the files is a shared result."""
    if not any(shared(path) for path in paths):
        yield
        return
    with owned():
        yield


@contextmanager
def owned() -> Iterator[None]:
    """permit() for files outside the installation that belong to it, such as the paired PCs' folder."""
    with _locked():
        if not _changing and not locations.publisher():
            raise NotPublisher("Another installed version publishes results now; this one wrote nothing.")
        yield


@contextmanager
def changing() -> Iterator[None]:
    """Hold the lock while the caller decides who may publish from now on. The caller may change shared results meanwhile."""
    global _changing
    with _locked():
        before, _changing = _changing, True
        try:
            yield
        finally:
            _changing = before
