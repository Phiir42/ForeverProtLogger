"""Check that this copy of the code works on this PC, before the service keeps it.

GitHub has already run the whole suite on the commit. These few tests cover what differs between PCs: the Python
environment, PowerShell and deploy.ps1, a score build from this PC's own save, and the addon's load with the resulting
tables. The service runs this file from the new commit, so a commit may rename or remove a test and its line here together.
"""
import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TESTS = ("tests.test_deploy", "tests.test_load_order", "tests.test_table_format", "tests.test_score_pipeline",
         "tests.test_fpl_service.RequiredChecks")


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    command = [sys.executable, "-m", "unittest", *TESTS]
    if sys.platform == "win32":     # Windows then refuses their writes to the game, the histories and this checkout
        command = [sys.executable, str(ROOT / "tools" / "protected_run.py"), *command]
    sys.exit(subprocess.run(command, cwd=ROOT).returncode)


if __name__ == "__main__":
    main()
