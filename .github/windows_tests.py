"""Overlap the isolated integration classes, which need Git, end other processes or make a link, with the rest of Windows
discovery in CI."""
import argparse
import subprocess
import sys
import unittest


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sandbox", action="store_true", help="Run only the sandbox half of a Windows review")
    args = parser.parse_args()
    suite, external = sandbox_suite(unittest.defaultTestLoader.discover("tests"))
    runner = unittest.TextTestRunner()
    if args.sandbox:
        print("Partial suite. Also required: python -m unittest " + " ".join("tests." + c for c in GIT_CLASSES),
              file=sys.stderr)
        return not runner.run(suite).wasSuccessful()

    # The subprocess runs the complete classes. Verify that selects exactly the cases removed from discovery.
    selected = unittest.defaultTestLoader.loadTestsFromNames(GIT_CLASSES)
    if sorted(t.id() for t in cases(selected)) != sorted(external):
        raise ValueError("Git integration test selection differs from discovery")
    return parallel(suite, runner)


if __name__ == "__main__":
    sys.exit(main())
