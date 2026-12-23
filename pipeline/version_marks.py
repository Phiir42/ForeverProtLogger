"""Select a PC service version from its on-disk marks without importing any candidate code.

The installer creates versions/NNNN-<12 hex digits>/marks/ready after testing. A confirmed
version has started its watcher. Rejected and removed versions are never eligible, even
when no other version can run. The caller serializes selection with changes to the marks.
"""
from collections.abc import Iterator
from contextlib import contextmanager
import errno
import os
from pathlib import Path
import re
import stat
import sys
import time

MAX_STARTS = 3             # Allow two retries for transient startup failures.
REST_S = 4 * 3600          # Wait four hours after repeated failures before retrying a trial.
AHEAD_S = 60               # Tolerate small differences between the file clock and the caller.
STEADY_S = 600              # A service that ran this long completed startup.
SKIP = "FPL_SKIPPED_VERSIONS"   # versions the launcher can't start now, as "name=until" joined by ";"
HANDOVER = 3                # the service's exit code when another version should run
STOPPED = 4                 # and when the task no longer runs the versions (locations.STOPPED)
AT = 1024                   # the locked byte of a lock file. Windows lets no other process read it, so it lies behind the text
PROBLEM = "service-problem.md"  # in inputs/auto: written by the launcher when no version works
UP = "up"                   # the service writes its process number to this file once it is confirmed


def written(path: Path) -> float | None:
    """When the file was written, None when there is none. OSError when the system doesn't say."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise OSError(f"Invalid version mark: {path.name}")
    return info.st_mtime


def marked(version: Path, mark: str) -> bool:
    return written(version / "marks" / mark) is not None


def put_mark(version: Path, mark: str, text: str = "") -> None:
    """Create or replace a mark. It appears under its name only with its whole text. Raises OSError."""
    folder = version / "marks"
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / f".{mark}.{os.getpid()}"
    with part.open("w", encoding="utf-8") as out:
        out.write(text)
        out.flush()
        os.fsync(out.fileno())
    for wait in (0.1, 0.4, 1.5, None):
        try:
            return os.replace(part, folder / mark)
        except PermissionError:             # Windows, while another program has the file open
            if wait is None:
                raise
            time.sleep(wait)


def waiting(until: float, now: float) -> bool:
    """Ignore a rest whose start is more than AHEAD_S ahead of the current clock."""
    return now < until <= now + REST_S + AHEAD_S


def recent(path: Path, now: float) -> bool:
    """Whether the file was written in the last REST_S. A time in the future, after a clock change, doesn't count."""
    then = written(path)
    return then is not None and waiting(then + REST_S, now)


def number(version: Path) -> int:
    match = re.fullmatch(r"([0-9]{4,})-[a-f0-9]{12}", version.name)
    return int(match[1]) if match else 0


def versions(base: Path) -> list[Path]:
    """Every version folder, newest first."""
    try:
        found = list((base / "versions").iterdir())
    except FileNotFoundError:
        return []
    return sorted((path for path in found if number(path) and path.is_dir()), key=number, reverse=True)


def starts(version: Path) -> int:
    n = 0
    while marked(version, f"start-{n + 1}"):
        n += 1
    return n


def eligible(version: Path) -> bool:
    return marked(version, "ready") and not marked(version, "rejected") and not marked(version, "removed")


def rested(version: Path, now: float) -> bool:
    if marked(version, "confirmed"):
        return not recent(version / "marks" / "resting", now)
    n = starts(version)
    return n < MAX_STARTS or not recent(version / "marks" / f"start-{n}", now)


def may_run(version: Path, now: float) -> bool:
    return eligible(version) and rested(version, now)


def pick(base: Path, now: float, skip: tuple[Path, ...] = (), *, deferred: dict[Path, float] | None = None) -> Path | None:
    """Prefer a usable version, then the earliest retry. Only the launcher can retry a refused mark write."""
    retries: dict[Path, float] = {}
    for version in versions(base):
        if version in skip or not eligible(version):
            continue
        until = (deferred or {}).get(version)
        if until is not None and not waiting(until, now):
            until = None
        if rested(version, now):
            if until is None:
                return version
            retries[version] = until
        elif marked(version, "confirmed"):
            # An unwritable rest has the same duration and priority as a written one.
            expiry = (written(version / "marks" / "resting") or 0) + REST_S
            retries[version] = max(expiry, until) if until is not None else expiry
    return min(retries, key=retries.__getitem__, default=None)


def skipped(base: Path, now: float) -> tuple[Path, ...]:
    """The versions that the launcher which started this process passes over because it can't write their marks."""
    pairs = (item.rpartition("=") for item in os.environ.get(SKIP, "").split(";") if item)
    return tuple(base / "versions" / name for name, _, until in pairs if waiting(float(until), now))


@contextmanager
def only_one(path: Path, wait_s: float = 0) -> Iterator[None]:
    """Hold the file's lock, which the system releases when the process ends, and write this process's number into the
    file. BlockingIOError when another process still holds it after wait_s: only a lock that was taken proves that the
    process which held it is gone or gave it up."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)), "r+b", buffering=0) as lock:
        end = time.monotonic() + wait_s
        while True:
            try:
                if sys.platform == "win32":
                    import msvcrt
                    lock.seek(AT)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= end:
                    raise BlockingIOError(f"{path.name} is held by another process") from exc
            time.sleep(0.2)
        lock.seek(0)
        lock.write(f"{os.getpid():<20}".encode("ascii"))
        yield


def holder(path: Path) -> int | None:
    """The number of the process that wrote it into the lock file last. It is that process's own only while the lock is held."""
    try:
        return int(path.read_bytes()[:20])
    except (OSError, ValueError):
        return None
