"""The installed versions of the PC service and the marks that say what happened to each.

    <service folder>/versions/0007-1a2b3c4d5e6f/code/     a clone at that commit
    <service folder>/versions/0007-1a2b3c4d5e6f/marks/    what happened to it, one file each
    <service folder>/env/<name>/                          Python environments, shared by versions

A mark is created once and not changed, except `resting`, so ending the PC at any moment leaves the marks readable:

    ready      its checks passed; the text names its environment
    start-N    the launcher started it for the Nth time before it was confirmed
    confirmed  its service can use the PC's data and settings and its watcher runs, so it may publish results
    proven     its watcher then ran for STEADY_S while it published
    rejected   its tests failed
    resting    confirmed, but its last starts failed or its watcher kept stopping; tried again REST_S after the file was written
    removed    its code is gone or being deleted

The newest version that may run is chosen, so a new version that can't start gives way to the one before it.

This module uses only the standard library and imports nothing from the checkout, because service_launcher.py runs with a
copy of it outside every version."""
from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import sys
import time

MAX_STARTS = 3
REST_S = 4 * 3600           # a judgement: a fault outside the version has probably passed, and a try takes minutes
STEADY_S = 600              # a service or watcher that ran this long did not fail to start; a build fits in it
AHEAD_S = 60                # a file's time can be a little later than the clock read after it
SKIP = "FPL_SKIPPED_VERSIONS"   # versions the launcher can't start now, as "name=until" joined by ";"
HANDOVER = 3                # the service's exit code when another version should run
STOPPED = 4                 # and when the task no longer runs the versions (locations.STOPPED)
AT = 1024                   # the locked byte of a lock file. Windows lets no other process read it, so it lies behind the text
PROBLEM = "service-problem.md"  # in inputs/auto: written by the launcher when no version works
UP = "up"                   # the service writes its process number to this file once it is confirmed


def written(path: Path) -> float | None:
    """When the file was written, None when there is none. OSError when the system doesn't say."""
    try:
        return path.stat().st_mtime
    except (FileNotFoundError, NotADirectoryError):
        return None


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


def recent(path: Path, now: float) -> bool:
    """Whether the file was written in the last REST_S. A time in the future, after a clock change, doesn't count."""
    then = written(path)
    return then is not None and -AHEAD_S <= now - then < REST_S


def number(version: Path) -> int:
    first = version.name.partition("-")[0]
    return int(first) if first.isdigit() else 0


def versions(base: Path) -> list[Path]:
    """Every version folder, newest first."""
    try:
        found = [path for path in (base / "versions").iterdir() if number(path)]
    except FileNotFoundError:
        return []
    return sorted(found, key=number, reverse=True)


def starts(version: Path) -> int:
    n = 0
    while marked(version, f"start-{n + 1}"):
        n += 1
    return n


def may_run(version: Path, now: float) -> bool:
    if not marked(version, "ready") or marked(version, "rejected") or marked(version, "removed"):
        return False
    if marked(version, "confirmed"):
        return not recent(version / "marks" / "resting", now)
    n = starts(version)
    return n < MAX_STARTS or not recent(version / "marks" / f"start-{n}", now)


def pick(base: Path, now: float, skip: tuple[Path, ...] = ()) -> Path | None:
    """The version to run now: the newest that may run. When none may, each confirmed one gets its turn again: the one
    whose rest began first, one that the launcher skips last."""
    found = versions(base)
    for version in found:
        if version not in skip and may_run(version, now):
            return version
    worked = [v for v in found if marked(v, "ready") and marked(v, "confirmed") and not marked(v, "removed")]
    return min(worked, key=lambda v: (v in skip, written(v / "marks" / "resting") or 0), default=None)


def skipped(base: Path, now: float) -> tuple[Path, ...]:
    """The versions that the launcher which started this process passes over because it can't write their marks."""
    pairs = (item.rpartition("=") for item in os.environ.get(SKIP, "").split(";") if item)
    return tuple(base / "versions" / name for name, _, until in pairs if now < float(until))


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
