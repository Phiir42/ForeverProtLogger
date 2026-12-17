"""Complexity limit from docs/repo-standard.md: no function in pipeline/ or model/ above COMPLEXITY_LIMIT by radon's
cyclomatic count, which, unlike ruff's C901, counts each `and`/`or`. radon is in requirements-dev.lock; the CI
quick test job and the coverage job install it, and the test skips where it is missing."""
import unittest
from pathlib import Path

try:
    from radon.complexity import cc_visit
except ImportError:  # the PC's fast-test environment installs requirements.lock only
    cc_visit = None

ROOT = Path(__file__).resolve().parents[1]
COMPLEXITY_LIMIT = 30  # radon grade D's upper bound; grades E (31-40) and F (41+) fail
# forever_prot_weights_model.simulate is the model's inner loop; splitting it adds calls per simulated second.
ALLOWED = {"forever_prot_weights_model.simulate"}


@unittest.skipIf(cc_visit is None, "radon is not installed")
class ComplexityTest(unittest.TestCase):
    def test_functions_under_limit(self):
        over = []
        for folder in ("pipeline", "model"):
            for path in sorted((ROOT / folder).glob("*.py")):
                for block in cc_visit(path.read_text(encoding="utf-8")):
                    for item in [block, *getattr(block, "methods", [])]:
                        name = f"{path.stem}.{item.fullname}"
                        if item.complexity > COMPLEXITY_LIMIT and name not in ALLOWED:
                            over.append(f"{name} {item.complexity}")
        self.assertEqual(over, [])

    def test_allowed_entries_still_needed(self):
        names = set()
        for name in ALLOWED:
            stem, func = name.split(".", 1)
            blocks = cc_visit((ROOT / "model" / f"{stem}.py").read_text(encoding="utf-8"))
            names |= {f"{stem}.{b.fullname}" for b in blocks if b.complexity > COMPLEXITY_LIMIT}
        self.assertEqual(names, ALLOWED)


if __name__ == "__main__":
    unittest.main()
