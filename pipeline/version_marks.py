"""Select a PC service version from its on-disk marks without importing any candidate code.

The installer creates versions/NNNN-<12 hex digits>/marks/ready after testing. A confirmed
version has started its watcher. Rejected and removed versions are never eligible, even
when no other version can run. The caller serializes selection with changes to the marks.
"""
from pathlib import Path
import re
import stat

MAX_STARTS = 3             # Allow two retries for transient startup failures.
REST_S = 4 * 3600          # Wait four hours after repeated failures before retrying a trial.
AHEAD_S = 60               # Tolerate small differences between the file clock and the caller.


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


def recent(path: Path, now: float) -> bool:
    """Whether the file was written in the last REST_S. A time in the future, after a clock change, doesn't count."""
    then = written(path)
    return then is not None and -AHEAD_S <= now - then < REST_S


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


def pick(base: Path, now: float, skip: tuple[Path, ...] = ()) -> Path | None:
    """Prefer the newest usable version. If all are resting, retry the oldest rest among confirmed versions."""
    resting = []
    for version in versions(base):
        if version in skip or not eligible(version):
            continue
        if rested(version, now):
            return version
        if marked(version, "confirmed"):
            resting.append(version)
    return min(resting, key=lambda v: written(v / "marks" / "resting") or 0, default=None)
