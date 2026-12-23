"""The game folders the scripts read: config/constants.yaml's `paths:` completed from `forever_root`, with an
untracked config/local.yaml over it.

The tracked file names only the default install folder. The folders under it (AddOns, Logs, the log archive) and
the SavedVariables file are derived here, so the account folder name stays out of the repository. A PC with the
game elsewhere, or with more than one account, writes the paths it needs to config/local.yaml:

    paths:
      forever_root: "D:/Games/World of Warcraft/_forever_"
      saved_variables: "D:/Games/World of Warcraft/_forever_/WTF/Account/<account>/SavedVariables/ForeverProtLogger.lua"

This module imports only locations.py from the checkout, so the service and every script can use it."""
import json
from pathlib import Path

import yaml

from pipeline import locations

CONFIG = Path(__file__).resolve().parent.parent / "config"
LOCAL = locations.LOCAL
SV_NAME = "ForeverProtLogger.lua"


def local_settings(path: Path = LOCAL) -> dict:
    """config/local.yaml as data, or {} when there is none."""
    try:
        with path.open(encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}
    except FileNotFoundError:
        return {}


def workers() -> int | None:
    """This PC's limit on worker processes, `compute: {workers: 4}` in config/local.yaml, or None without one."""
    compute = local_settings(LOCAL).get("compute")
    count = compute.get("workers") if isinstance(compute, dict) else None
    return count if type(count) is int and count >= 1 else None


def saved_variables_file(root: Path, character: dict | None = None) -> Path:
    """The addon's SavedVariables file under the game folder root. Among the accounts that have one, those with the
    character's folder (WTF/Account/<account>/<realm_folder>/<name>-<realm>) come first, so another player's
    account on the same PC is not taken; of those, the most recently written. Without any, the path under an
    <account> placeholder folder (a script then reports the missing file as before)."""
    found = list(root.glob(f"WTF/Account/*/SavedVariables/{SV_NAME}"))
    if not found:
        return root / "WTF" / "Account" / "<account>" / "SavedVariables" / SV_NAME
    character = character or {}
    if character.get("name") and character.get("realm_folder"):
        pattern = f"{character['realm_folder']}/{character['name']}-*"
        own = [p for p in found if any(p.parent.parent.glob(pattern))]
        found = own or found
    return max(found, key=lambda p: p.stat().st_mtime_ns)


def configured(local: Path | None = None) -> dict:
    """config/constants.yaml with local.yaml (this PC's unless given) over it and the game paths filled in: what every process
    uses. The paths of this PC's installation are the ones in its record (destinations.py), so an edit of the paths in
    local.yaml can't lead a running installation elsewhere or stop it."""
    settings = local_settings(local or LOCAL)
    if local is None:
        record = locations.record_path(locations.HOME)
        try:
            recorded = json.loads(record.read_text(encoding="utf-8-sig"))
            if not isinstance(recorded, dict) or not isinstance(recorded.get("paths"), dict):
                raise ValueError("missing or invalid paths")
            settings = {**settings, "paths": recorded["paths"]}
        except FileNotFoundError:
            if locations.there(locations.CODE / locations.HOME_FILE):
                raise
        except (ValueError, TypeError) as exc:      # local.yaml may name another folder than the installation was set up for
            raise OSError(f"{record} is damaged ({exc}). Preserve the installation and check docs/tools/refresh.md.") from exc
    return complete(yaml.safe_load((CONFIG / "constants.yaml").read_text(encoding="utf-8")), settings)


def complete(consts: dict, local: dict | None = None) -> dict:
    """consts with local.yaml's sections merged over it (one level deep) and the game paths filled in from
    paths.forever_root where they are not set."""
    local = local_settings() if local is None else local
    for section, values in local.items():
        if isinstance(values, dict) and isinstance(consts.get(section), dict):
            consts[section] = {**consts[section], **values}
        else:
            consts[section] = values
    paths = consts.get("paths")
    if not isinstance(paths, dict) or not paths.get("forever_root"):
        return consts
    root = Path(paths["forever_root"])
    paths.setdefault("addons_dir", str(root / "Interface" / "AddOns").replace("\\", "/"))
    paths.setdefault("combat_logs_dir", str(root / "Logs").replace("\\", "/"))
    paths.setdefault("combat_log_archive", str(root / "Logs" / "warcraftlogsarchive").replace("\\", "/"))
    if "saved_variables" not in paths:
        paths["saved_variables"] = str(saved_variables_file(root, consts.get("character"))).replace("\\", "/")
    return consts
