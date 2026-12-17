"""Refuse an accuracy benchmark baseline that got worse without a stated reason.

Compares tests/fixtures/benchmark/baseline.json with the same file at a base commit (the pull request's base, or the
commit before a push). A score whose size grew past the benchmark's tolerance, or that was removed, must be named in
the new baseline's "worse_because" table with the reason the worse number is the correct one; the reviewer checks
that reason (REVIEW.md, failure 4). Only a reason added in this change counts. Scores that improve or stay within
the tolerance need nothing.

    python tests/baseline_guard.py BASE_COMMIT
"""
import json
import subprocess
import sys
from pathlib import Path

import accuracy_benchmark as ab

PATH = "tests/fixtures/benchmark/baseline.json"
ROOT = Path(__file__).resolve().parents[1]


def unexplained(old, new):
    """[score] that got worse from baseline old to new and has no new reason in new["worse_because"]. A reason the old
    baseline already had explains an earlier change, not this one."""
    reasons, earlier = new.get("worse_because") or {}, old.get("worse_because") or {}
    rows = ab.compare(new["scores"], old)
    return [name for name, _, _, _, worse in rows
            if worse and (not str(reasons.get(name, "")).strip() or reasons.get(name) == earlier.get(name))]


def main(argv):
    if len(argv) != 1:
        sys.exit(__doc__)
    shown = subprocess.run(["git", "show", f"{argv[0]}:{PATH}"], cwd=ROOT, capture_output=True, text=True)
    if shown.returncode:
        print(f"No baseline at {argv[0]}; nothing to compare.")
        return 0
    bad = unexplained(json.loads(shown.stdout), json.loads((ROOT / PATH).read_text(encoding="utf-8")))
    for name in bad:
        print(f"{name}: worse than at {argv[0][:7]} with no reason in worse_because")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
