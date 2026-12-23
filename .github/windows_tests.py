"""Run the tests that need Windows (WINDOWS_TESTS in tools/changed_parts.py) on GitHub's Windows machine, and check that
they leave a stand-in game folder and the checkout's inputs/ alone."""
import contextlib
import os
from pathlib import Path
import re
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import changed_parts


def files(folder):
    return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


@contextlib.contextmanager
def game_folder():
    """On GitHub's machine, a game where the settings lead on a PC that has it. The tests must leave it and the checkout's own
    data alone: one wrote its message into the real addon folder of a PC, another its report over the service's own
    (22 December 2026)."""
    root = Path(re.search('forever_root: "(.*)"', Path("config/constants.yaml").read_text(encoding="utf-8"))[1])
    if os.environ.get("GITHUB_ACTIONS") != "true" or root.exists():
        yield
        return
    addon = Path(shutil.copytree("addon/ForeverProtLogger", root / "Interface" / "AddOns" / "ForeverProtLogger"))
    for name in ("ItemScoreData.lua", "RotationData.lua", "AdviceData.lua", "RunReviewData.lua", "ServiceHealthData.lua"):
        (addon / name).write_text("-- the PC's own", encoding="utf-8")
        with (addon / "ForeverProtLogger.toc").open("a", encoding="utf-8") as toc:
            toc.write(f"\n{name}")
    save = root / "WTF" / "Account" / "1" / "SavedVariables" / "ForeverProtLogger.lua"
    save.parent.mkdir(parents=True)
    save.write_text("ForeverProtLoggerDB = {}", encoding="utf-8")
    kept = {folder: files(folder) for folder in (root, Path("inputs"))}
    yield
    for folder, held in kept.items():
        now = files(folder)
        changed = sorted(name for name in held | now if held.get(name) != now.get(name))
        if changed:
            sys.exit(f"The tests changed {folder}: {', '.join(changed)}")


def main():
    names = sorted(path.stem for path in Path("tests").glob("test_*.py")
                   if path.stem.startswith(changed_parts.WINDOWS_TESTS))
    with game_folder():
        return not changed_parts.run_tests([f"tests.{name}" for name in names], group=1)


if __name__ == "__main__":
    sys.exit(main())
