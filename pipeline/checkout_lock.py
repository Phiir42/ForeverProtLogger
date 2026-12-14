"""The lock that lets one process at a time change a checkout's generated files or its code.

fpl_refresh.py holds it while it builds tables or scans logs, and fpl_service.py holds it while it updates the
checkout, so a code update never lands in the middle of a build.
"""
from contextlib import contextmanager
import errno
import os
from pathlib import Path


class RefreshBusy(Exception):
    """Another process is updating this checkout's calibration files, tables or code."""


@contextmanager
def checkout_lock(folder):
    """Lock byte 0 of <folder>/refresh.lock without waiting. The operating system releases it on process exit."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "refresh.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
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
