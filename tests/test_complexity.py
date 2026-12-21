"""Report Radon complexity changes without blocking a release."""
import unittest
import warnings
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
    "pipeline.live_encounters.refine": 30,
    "pipeline.recorded_encounters.group_rows": 29,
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
            limit = MAXIMUM.get(name, COMPLEXITY_LIMIT)
            if count > limit:
                warnings.warn(f"{name} has complexity {count}, above {limit}", stacklevel=2)

    def test_allowed_entries_still_needed(self):
        for name, limit in MAXIMUM.items():
            if self.measured.get(name, 0) < limit:
                warnings.warn(f"Lower or remove the complexity allowance for {name}", stacklevel=2)


if __name__ == "__main__":
    unittest.main()
