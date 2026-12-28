"""The records and type names of the refresh (fpl_refresh.py): its result, the failure of an export step, and the
shapes of the runs, snapshots and step runner it passes around."""
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple, NotRequired, TypedDict

Log = list[str]                       # the lines of last-refresh.md
PathLike = str | Path
Exports = tuple[Path, Path]           # (export, reference): the run's pulls with the current and that day's sheet
Generate = Callable[..., bool | None]   # build_tables.generate: True ok, None a rejected run, False a failure
Failures = tuple[int | None, int]     # (save time, failed refreshes of that save)
LogSignature = list[tuple[str, int, int]]   # (log path, size, mtime) of each combat log


class Run(TypedDict):
    """Live windows have times and pull counts. Kept exports have a path and sheet level instead."""
    instance: str | None
    level: int | None
    since: NotRequired[int]
    until: NotRequired[int]
    pulls: NotRequired[int]
    outdoor: NotRequired[bool]
    group: NotRequired[int | None]    # players in it, you included; None when the addon recorded no party
    partner: NotRequired[str | None]  # the class of the other player in a group of two
    saved: NotRequired[Path]
    sheet: NotRequired[int]


class Snapshot(TypedDict):
    """Fields the refresh reads directly from a saved character snapshot."""
    id: int
    time: NotRequired[int]
    complete: NotRequired[bool]
    slim: NotRequired[bool]


class Built(NamedTuple):
    """A refresh's result: ok is True when the tables were built (and installed or unchanged), False when a step
    failed, None when no run could be used; log holds the lines for last-refresh.md."""
    ok: bool | None
    log: Log


class StepFailed(Exception):
    """An export step failed for a reason other than a rejected run: the refresh stops with ok False."""
