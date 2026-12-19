"""Refuse a pull request that changes the model, the scripts or the addon's Lua without changing a test.

A bug fix starts with a test that fails without it, and a changed mechanic ships with tests of its invariants
(AGENTS.md, "Fixing bugs"). Lua that changes advice, score display or combat cues ships with a regression test of the
changed behaviour, because the mock client tests are the only check that runs it (Chris, 19 December 2026). A change to
Python under model/ or pipeline/, or to Lua under addon/, with no change under tests/ fails unless a commit message in
the range has a line "No-test-change: <reason>", for example a comment or docstring edit. The reviewer checks the
reason.

    python tests/change_guard.py BASE_COMMIT
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE = ("model/", "pipeline/")
ADDON = "addon/"
TRAILER = "No-test-change:"


def git(*args, root=ROOT):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8")


def changes(base, root=ROOT):
    """(changed paths, commit messages) from base to HEAD. Paths are read NUL-separated, so names with spaces or
    non-ASCII letters arrive whole. A failed git command raises RuntimeError rather than reading as no change."""
    out = []
    for args in (("diff", "--name-only", "-z", f"{base}...HEAD"), ("log", "--format=%B%x00", f"{base}..HEAD")):
        result = git(*args, root=root)
        if result.returncode:
            raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
        out.append([part for part in result.stdout.split("\0") if part.strip()])
    return out[0], out[1]


def missing_tests(paths, messages):
    """The changed code files when paths change Python under CODE or Lua under ADDON, nothing under tests/, and no
    message in messages has a TRAILER line with a reason; otherwise []."""
    code = [p for p in paths
            if (p.startswith(CODE) and p.endswith(".py")) or (p.startswith(ADDON) and p.endswith(".lua"))]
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
    try:
        paths, messages = changes(base)
    except RuntimeError as exc:
        print(exc)
        return 1
    code = missing_tests(paths, messages)
    for path in code:
        print(f"{path} changed with no test change and no '{TRAILER} <reason>' line in a commit message")
    return 1 if code else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
