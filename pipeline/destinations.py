"""Where this copy of the code may write outside its inputs/: the installed addon and the paired PC's shared folder.

version_setup.py records an installation in <home>/inputs/auto/installation.json:

    addon    the addon folder its settings named then, or null when `within` alone decides
    service  its service folder
    paths    the `paths` section of config/local.yaml then: the installation goes on using it when the file is edited,
             until the installer has set up and started a version with the new one (game_paths.configured)
    within   for a trial installation, the folders that every destination must lie in; null for the PC's real one

A destination is a path that the writing process itself resolved, checked just before it writes, because two processes
can read the settings differently. problem() refuses it when

- the code is an installed version and its data folder has no readable record,
- it differs from the recorded addon folder, or leaves the folders of a trial installation,
- it lies in the game or shared folder of the PC's real installation, and that one's data folder is not this code's.

The real installation is the one whose service folder is live_service(). Before a PC has one, a plain checkout without
a record may write wherever its settings say.

This module uses only the standard library and locations.py."""
import json
import os
from pathlib import Path
from typing import Any

from pipeline import locations
from pipeline.locations import record_path

MISSING = "installation has no readable record of where it may write (inputs/auto/installation.json)"


def live_service() -> Path:
    """The service folder of the PC's real installation. tools/install-refresh-task.ps1 has the same default."""
    return Path(os.environ.get("USERPROFILE") or Path.home()) / "CharacterExport-files" / "service"


def read(path: Path) -> dict[str, Any] | None:
    """The JSON object in the file: None when there is no file, {} when it is damaged. OSError when it can't be read now."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def absolute(value: object) -> bool:
    """A configured folder must have its own name below a drive or share root."""
    if not isinstance(value, str) or not value.strip():
        return False
    path = Path(value)
    return path.is_absolute() and ".." not in path.parts and bool(path.name)


def valid_bounds(bounds: object) -> bool:
    return bounds is None or (isinstance(bounds, list) and bool(bounds) and all(absolute(p) for p in bounds))


def real(path: str | Path) -> Path:
    """The path with every link and junction followed, in one spelling."""
    return Path(os.path.normcase(os.path.realpath(path)))


def inside(path: str | Path, folder: str | Path) -> bool:
    return real(path).is_relative_to(real(folder))


def shared_folder(home: Path) -> str | None:
    """The folder that the installation's paired builds go through, or None when it isn't paired. ValueError when the
    pairing settings are damaged, because they then don't say that."""
    path = home / "inputs" / "paired" / "settings.json"
    settings = read(path)
    if settings is None:
        return None
    if not absolute(settings.get("folder")):
        raise ValueError(f"{path} is damaged")
    return str(settings["folder"])


def live_addon(value: object) -> bool:
    """A live record needs the addon path and its third parent, the game folder."""
    return isinstance(value, str) and absolute(value) and len(Path(value).parents) >= 3


def live_problem(path: Path) -> str | None:
    """Why the path belongs to the PC's real installation and not to this code's; None when it does not."""
    live = read(live_service() / "settings.json")
    if live is None:
        return None
    if not absolute(live.get("home")):
        return f"the PC's real {MISSING}"
    if real(live["home"]) == real(locations.HOME):
        return None
    record = read(record_path(Path(live["home"])))
    if not record or not live_addon(record.get("addon")):
        return f"the PC's real {MISSING}"
    # <game>/Interface/AddOns/ForeverProtLogger
    for folder in (Path(record["addon"]).parents[2], shared_folder(Path(live["home"]))):
        if folder and (inside(path, folder) or inside(folder, path)):
            return f"{path} belongs to the PC's real installation in {live['home']}"
    return None


def problem(addon: str | Path | None = None, shared: str | Path | None = None) -> str | None:
    """Why this code may not write to the addon folder or the shared folder it resolved; None when it may. A file that can't
    be read now is a reason, because the answer is then unknown."""
    try:
        return refused(addon, shared)
    except (OSError, ValueError, TypeError) as exc:
        return f"Nothing may be written now, because the limits of this installation can't be read: {exc}"


def refused(addon: str | Path | None, shared: str | Path | None) -> str | None:
    record = read(record_path(locations.HOME))
    if record is None and not locations.there(locations.CODE / locations.HOME_FILE):
        record = {}                     # a plain checkout, which the PC's own service has not been installed from
    elif not record or "within" not in record or not (record.get("addon") or record.get("within")):
        return f"This {MISSING}. Run tools/install-refresh-task.ps1 again."
    if not valid_bounds(record.get("within")) or (record.get("addon") is not None and not absolute(record["addon"])):
        return f"This {MISSING}"
    if addon and record.get("addon") and real(addon) != real(record["addon"]):
        return (f"The settings lead to the addon folder {addon}, but this installation was set up for {record['addon']}. "
                "After a wanted change run tools/install-refresh-task.ps1 again.")
    for path in (Path(p) for p in (addon, shared) if p):
        within = record.get("within")
        if within and not any(inside(path, folder) for folder in within):
            return f"{path} is outside this trial installation ({', '.join(within)})"
        reason = live_problem(path)
        if reason:
            return f"Nothing may be written there: {reason}"
    return None


def require(addon: str | Path | None = None, shared: str | Path | None = None) -> None:
    """Raise OSError when problem() names one."""
    reason = problem(addon, shared)
    if reason:
        raise OSError(reason)


def service_problem(base: Path) -> str | None:
    """Why the service in the folder base may not serve this data folder; None when it may."""
    record = read(record_path(locations.HOME))
    if not record:
        return f"This {MISSING}"
    if not absolute(record.get("service")) or real(record["service"]) != real(base):
        return f"{locations.HOME} belongs to the service in {record.get('service')}"
    return trial_problem(base, locations.HOME, record.get("within"))


def trial_problem(base: Path, home: Path, within: list[str] | None) -> str | None:
    """Why a service folder and a data folder can't form an installation; None when they can."""
    if not valid_bounds(within):
        return "Invalid trial folder list"
    if real(base) == real(live_service()):
        return "The PC's real installation can't be a trial" if within else None
    if not within:
        return f"A service outside {live_service()} is a trial and must name the folder it stays in"
    out = [str(path) for path in (base, home) if not any(inside(path, folder) for folder in within)]
    return f"{', '.join(out)} is outside this trial installation ({', '.join(within)})" if out else None
