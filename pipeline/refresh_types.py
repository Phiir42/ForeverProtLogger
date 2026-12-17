"""The records and type names of the refresh (fpl_refresh.py): its result, the failure of an export step, and the
shapes of the runs, snapshots and step runner it passes around."""
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

Log = list[str]                       # the lines of last-refresh.md
PathLike = str | Path
Run = dict[str, Any]                  # a run of run_windows.runs, or a kept export's (kept_runs)
Snapshot = dict[str, Any]             # a snapshot of the save (fpl_sv.snapshots)
Exports = tuple[Path, Path]           # (export, reference): the run's pulls with the current and that day's sheet
Generate = Callable[..., bool | None]   # build_tables.generate: True ok, None a rejected run, False a failure
Failures = tuple[int | None, int]     # (save time, failed refreshes of that save)
LogSignature = list[tuple[str, int, int]]   # (log path, size, mtime) of each combat log


class Built(NamedTuple):
    """A refresh's result: ok is True when the tables were built (and installed or unchanged), False when a step
    failed, None when no run could be used; log holds the lines for last-refresh.md."""
    ok: bool | None
    log: Log


class StepFailed(Exception):
    """An export step failed for a reason other than a rejected run: the refresh stops with ok False."""
