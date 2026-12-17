"""Enforce the radon complexity limits in docs/repo-standard.md on pull requests and master."""
import unittest
from pathlib import Path

try:
    from radon.complexity import cc_visit
except ImportError:  # the PC's fast-test environment installs requirements.lock only
    cc_visit = None

ROOT = Path(__file__).resolve().parents[1]
COMPLEXITY_LIMIT = 25
# Existing functions may only decrease. Remove an entry once it meets the general limit.
MAXIMUM = {
    "model.cast_replay._Fight.accumulate": 28,
    "model.cast_replay._Fight.fight_event": 28,
    "model.forever_prot_weights_model.simulate": 42,
    "model.weights_cli.main": 29,
    "pipeline.advice_data.main": 27,
    "pipeline.enemy_lifetimes.audit": 26,
    "pipeline.event_replays.play": 28,
    "pipeline.fpl_refresh.step": 28,
    "pipeline.fpl_service.checkout_update": 28,
    "pipeline.inventory_review._row": 29,
    "pipeline.inventory_verdicts.verdict": 28,
    "pipeline.live_encounters.refine": 30,
    "pipeline.mana_order._payment": 28,
    "pipeline.pull_replay._replay_start": 27,
    "pipeline.pull_replay.validate": 27,
    "pipeline.recorded_encounters.group_rows": 30,
    "pipeline.recordings.match_recordings": 27,
    "pipeline.rotation_report.group_lines": 30,
    "pipeline.seal_events.grid": 29,
}


def exceptions():
    for folder in ("pipeline", "model"):
        for path in sorted((ROOT / folder).glob("*.py")):
            # cc_visit lists every method separately from the class average.
            for block in cc_visit(path.read_text(encoding="utf-8")):
                if not hasattr(block, "methods") and block.complexity > COMPLEXITY_LIMIT:
                    yield f"{folder}.{path.stem}.{block.fullname}", block.complexity


@unittest.skipIf(cc_visit is None, "radon is not installed")
class ComplexityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.measured = {}
        for name, count in exceptions():
            # A module can define the same function name more than once.
            cls.measured[name] = max(count, cls.measured.get(name, 0))

    def test_functions_under_limit(self):
        for name, count in self.measured.items():
            with self.subTest(function=name):
                self.assertLessEqual(count, MAXIMUM.get(name, COMPLEXITY_LIMIT))

    def test_allowed_entries_still_needed(self):
        for name, limit in MAXIMUM.items():
            with self.subTest(function=name):
                self.assertGreaterEqual(self.measured.get(name, 0), limit, "Lower the maximum or remove this entry.")


if __name__ == "__main__":
    unittest.main()
