"""`from private_home import setUpModule` gives a test module its own data folder, and addon_checkout() a test its own
checkout for tools/deploy.ps1.

The tests also run in a checkout with a working installation. Its record of the folders it may write to
(pipeline/destinations.py) and the owner of its results (pipeline/ownership.py) must not decide about the tests' files. On a
PC with the game, the default settings lead to the real addon folder, so the data folder has a record of its own that leads
elsewhere and allows only temporary folders, as versions.test_home() writes for the tests of a new version."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import locations

ROOT = Path(__file__).resolve().parents[1]


def setUpModule() -> None:
    if (ROOT / locations.HOME_FILE).exists():       # an installed version, which versions.test_home() gave a folder already
        return
    home = Path(unittest.enterModuleContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
    work = home / "inputs" / "auto"
    work.mkdir(parents=True)
    (work / locations.RECORD).write_text(json.dumps({"within": [str(home), tempfile.gettempdir()],
                                                     "paths": {"forever_root": str(home / "game")}}), encoding="utf-8")
    unittest.enterModuleContext(mock.patch.multiple(locations, HOME=home, INPUTS=work.parent, WORK=work))


def addon_checkout(folder: Path) -> tuple[Path, dict[str, str]]:
    """A git checkout under folder with the addon and deploy.ps1, and the environment to run that script in."""
    repo = folder / "checkout"
    shutil.copytree(ROOT / "addon", repo / "addon")
    (repo / "tools").mkdir()
    shutil.copyfile(ROOT / "tools" / "deploy.ps1", repo / "tools" / "deploy.ps1")
    for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "addon"]):
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)
    return repo, {**os.environ, "USERPROFILE": str(folder / "profile")}
