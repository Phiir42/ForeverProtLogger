"""`from private_home import setUpModule` gives a test module its own data folder and settings, and addon_checkout() a test
its own checkout for tools/deploy.ps1.

The tests also run in the checkout of a working installation, whose settings lead to the real addon folder and histories.
The private settings lead to an empty game folder beside the private data."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import game_paths, locations

ROOT = Path(__file__).resolve().parents[1]
# The players that the private settings name.
CHARACTER = {"guid": "Player-0001-00000001"}
HEALERS = {"main": "Player-0001-00000002"}


def setUpModule() -> None:
    home = Path(unittest.enterModuleContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
    local = home / "config" / "local.yaml"
    for folder in (home / "inputs" / "auto", local.parent):
        folder.mkdir(parents=True)
    local.write_text(f"paths:\n  forever_root: '{(home / 'game').as_posix()}'\n"
                     f"character:\n  guid: {CHARACTER['guid']}\n"
                     f"healers:\n  main: {HEALERS['main']}\n", encoding="utf-8")
    unittest.enterModuleContext(mock.patch.multiple(locations, HOME=home, INPUTS=home / "inputs", LOCAL=local,
                                                    WORK=home / "inputs" / "auto"))
    unittest.enterModuleContext(mock.patch.object(game_paths, "LOCAL", local))


def addon_checkout(folder: Path) -> Path:
    """A git checkout under folder with the addon and deploy.ps1."""
    repo = folder / "checkout"
    shutil.copytree(ROOT / "addon", repo / "addon")
    (repo / "tools").mkdir()
    shutil.copyfile(ROOT / "tools" / "deploy.ps1", repo / "tools" / "deploy.ps1")
    for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "addon"]):
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)
    return repo
