"""tests/baseline_guard.py: a baseline score may get worse only with a reason written beside it."""
import unittest

import baseline_guard as bg


class BaselineGuard(unittest.TestCase):
    old = {"scores": {"level: lowest health": -0.05, "replay: damage dealt bias": 0.01}}

    def test_improvement_and_noise_pass(self):
        new = {"scores": {"level: lowest health": -0.03, "replay: damage dealt bias": 0.035}}
        self.assertEqual(bg.unexplained(self.old, new), [])

    def test_worse_score_needs_a_reason(self):
        new = {"scores": {"level: lowest health": -0.08, "replay: damage dealt bias": 0.01}}
        self.assertEqual(bg.unexplained(self.old, new), ["level: lowest health"])
        new["worse_because"] = {"level: lowest health": "the fixture now includes the boss pull"}
        self.assertEqual(bg.unexplained(self.old, new), [])

    def test_removed_score_needs_a_reason(self):
        new = {"scores": {"level: lowest health": -0.05}}
        self.assertEqual(bg.unexplained(self.old, new), ["replay: damage dealt bias"])

    def test_blank_reason_does_not_count(self):
        new = {"scores": {"level: lowest health": -0.08, "replay: damage dealt bias": 0.01},
               "worse_because": {"level: lowest health": "  "}}
        self.assertEqual(bg.unexplained(self.old, new), ["level: lowest health"])

    def test_reason_from_an_earlier_change_does_not_count(self):
        old = dict(self.old, worse_because={"level: lowest health": "boss pull added"})
        new = {"scores": {"level: lowest health": -0.08, "replay: damage dealt bias": 0.01},
               "worse_because": {"level: lowest health": "boss pull added"}}
        self.assertEqual(bg.unexplained(old, new), ["level: lowest health"])


if __name__ == "__main__":
    unittest.main()
