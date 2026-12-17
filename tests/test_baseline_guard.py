"""tests/baseline_guard.py: a baseline score may get worse only with a reason written beside it."""
import contextlib
import io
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

    def test_reason_must_be_new_text(self):
        worse = {"level: lowest health": -0.08, "replay: damage dealt bias": 0.01}
        for value in (False, [], {}, 3):
            with self.subTest(value=value):
                new = {"scores": worse, "worse_because": {"level: lowest health": value}}
                self.assertEqual(bg.unexplained(self.old, new), ["level: lowest health"])
        old = dict(self.old, worse_because={"level: lowest health": "boss pull added"})
        new = {"scores": worse, "worse_because": {"level: lowest health": "boss pull added  "}}
        self.assertEqual(bg.unexplained(old, new), ["level: lowest health"])

    def test_unreadable_base_fails_and_first_push_passes(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bg.main(["0" * 40]), 0)
            self.assertEqual(bg.main(["1" * 40]), 1)
            self.assertEqual(bg.main(["HEAD"]), 0)


if __name__ == "__main__":
    unittest.main()
