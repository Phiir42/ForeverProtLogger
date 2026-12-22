"""What an installed version must pass before it may publish: `fpl_refresh.py --check` (version_service.py runs it)."""
from collections.abc import Callable
from pathlib import Path

from pipeline import destinations, fpl_common, history_restore, locations, paired_build, table_install


def watched_addon(sv: str | None) -> Path:
    """The addon folder that the watcher installs into."""
    return table_install.addon_dir(Path(sv or fpl_common.load_constants()["paths"]["saved_variables"]))


def report(work: Path, sv: str | None, code_revision: Callable[[], str | None]) -> int:
    """Print why this code can't use the PC's settings and recorded history, and return 1, or 0 when it can. Writes
    nothing. fpl_refresh.py has loaded the modules a build uses before it calls this."""
    problems = history_restore.check(work)
    paired = work.parent / "paired" / "settings.json"
    try:
        refused = destinations.problem(watched_addon(sv), destinations.shared_folder(locations.HOME))
        if refused:
            problems.append(refused)
        if code_revision() is None:
            problems.append("git can't read this version's code revision")
        if paired.exists():
            paired_build.pairing(paired.read_bytes())
    except (OSError, ValueError, KeyError) as exc:
        problems.append(f"{type(exc).__name__}: {exc}")
    print("\n".join(problems) or "The settings and the recorded history can be used.")
    return 1 if problems else 0
