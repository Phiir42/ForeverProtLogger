"""Run the installation tests of this copy of the code: `install_tests.py <file>`, a JSON list of the changed files, or
null for every installation test. versions.py runs it in a new version before that version may be used, with the version's
own lists, so a commit that renames a test names it correctly."""
import json
from pathlib import Path
import subprocess
import sys

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import build_revision, fpl_service

ROOT = Path(__file__).resolve().parents[1]
VERSION_TESTS = ("tests.test_versions", "tests.test_version_service", "tests.test_history_files")
ALL_TESTS = tuple(dict.fromkeys((*fpl_service.FAST_TESTS, *fpl_service.SERVICE_TESTS, *VERSION_TESTS)))


def chosen(changed: list[str] | None) -> tuple[str, ...]:
    if changed is None:
        return ALL_TESTS
    rest = [name for name in changed if name not in build_revision.SERVICE_ONLY]
    if len(rest) == len(changed):
        return fpl_service.tests_for(changed)
    tests = fpl_service.tests_for(rest) if rest else ()
    return tuple(dict.fromkeys((*tests, *fpl_service.SERVICE_TESTS, *VERSION_TESTS)))


def main() -> None:
    changed = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    sys.exit(subprocess.run([sys.executable, "-m", "unittest", *chosen(changed)], cwd=ROOT).returncode)


if __name__ == "__main__":
    main()
