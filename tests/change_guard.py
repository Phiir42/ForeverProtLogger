"""Refuse a pull request that changes the model or the scripts without changing a test.

A bug fix starts with a test that fails without it, and a changed mechanic ships with tests of its invariants
(AGENTS.md, "Fixing bugs"). A change to Python under model/ or pipeline/ with no change under tests/ fails unless a
commit message in the range has a line "No-test-change: <reason>", for example a comment or docstring edit. The
reviewer checks the reason.

    python tests/change_guard.py BASE_COMMIT
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE = ("model/", "pipeline/")
TRAILER = "No-test-change:"


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def missing_tests(paths, messages):
    """The changed code files when paths change Python under CODE, nothing under tests/, and no message in messages
    has a TRAILER line with a reason; otherwise []."""
    code = [p for p in paths if p.startswith(CODE) and p.endswith(".py")]
    if not code or any(p.startswith("tests/") for p in paths):
        return []
    for message in messages:
        for line in message.splitlines():
            if line.startswith(TRAILER) and line[len(TRAILER):].strip():
                return []
    return code


def main(argv):
    if len(argv) != 1:
        sys.exit(__doc__)
    base = argv[0]
    if set(base) == {"0"}:
        print("No base commit; nothing to compare.")
        return 0
    if git("cat-file", "-e", f"{base}^{{commit}}").returncode:
        print(f"Base commit {base} is not in this checkout; cannot check the change.")
        return 1
    paths = git("diff", "--name-only", f"{base}...HEAD").stdout.split()
    messages = git("log", "--format=%B%x00", f"{base}..HEAD").stdout.split("\0")
    code = missing_tests(paths, messages)
    for path in code:
        print(f"{path} changed with no test change and no '{TRAILER} <reason>' line in a commit message")
    return 1 if code else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
