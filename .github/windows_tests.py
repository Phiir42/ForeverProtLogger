"""Run the tests that need Windows (WINDOWS_TESTS in tools/changed_parts.py) in CI, the integration classes that need
Git, end other processes or make a link beside the rest. With --sandbox, run the whole suite without those classes."""
import argparse
import contextlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from changed_parts import WINDOWS_TESTS

GIT_CLASSES = ("test_fpl_service.Update", "test_review_script.ReviewScript", "test_version_faults.Faults",
               "test_versions.Install", "test_versions.InstallationTests", "test_version_service.Checkout",
               "test_refresh_task.InstallRefreshTask", "test_service_processes.Processes", "test_destinations.Links")


def cases(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from cases(test)
        else:
            yield test


def sandbox_suite(suite):
    # Match complete class names so new service tests stay in discovery by default.
    remaining = unittest.TestSuite()
    external = []
    for test in cases(suite):
        name = test.id().rsplit(".", 1)[0]
        if name in GIT_CLASSES:
            external.append(test.id())
        else:
            remaining.addTest(test)
    if {name.rsplit(".", 1)[0] for name in external} != set(GIT_CLASSES) or not remaining.countTestCases():
        raise ValueError("Unexpected discovery result. Check the Git test classes before proceeding.")
    return remaining, external


def parallel(suite, runner):
    with subprocess.Popen([sys.executable, "-m", "unittest", *("tests." + c for c in GIT_CLASSES)]) as child:
        result = runner.run(suite)
        return child.wait() != 0 or not result.wasSuccessful()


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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sandbox", action="store_true", help="Run only the sandbox half of a Windows review")
    args = parser.parse_args()
    suite, external = sandbox_suite(unittest.defaultTestLoader.discover("tests"))
    runner = unittest.TextTestRunner()
    if args.sandbox:
        print("Partial suite. GitHub's Windows job runs the rest: " + " ".join("tests." + c for c in GIT_CLASSES),
              file=sys.stderr)
        return not runner.run(suite).wasSuccessful()

    # The subprocess runs the complete classes. Verify that selects exactly the cases removed from discovery.
    selected = unittest.defaultTestLoader.loadTestsFromNames(GIT_CLASSES)
    if sorted(t.id() for t in cases(selected)) != sorted(external):
        raise ValueError("Git integration test selection differs from discovery")
    chosen = unittest.TestSuite(t for t in cases(suite) if t.id().startswith(WINDOWS_TESTS))
    with game_folder():
        return parallel(chosen, runner)


if __name__ == "__main__":
    sys.exit(main())
