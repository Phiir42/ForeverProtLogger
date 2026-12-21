"""The accuracy benchmark (tests/accuracy_benchmark.py) on the replay fixture: no score may grow past its baseline
in tests/fixtures/benchmark/baseline.json by more than the tolerance. A change meant to move a score rewrites the
baseline with `python tests/accuracy_benchmark.py --update` in the same pull request and says why."""
import unittest

import accuracy_benchmark as ab


class AccuracyBenchmark(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = ab.run_child()
        cls.baseline = ab.load_baseline()
        print(ab.report(cls.result, cls.baseline))

    def test_no_score_is_worse_than_the_baseline(self):
        rows = ab.compare(self.result["scores"], self.baseline)
        worse = [r for r in rows if r[4]]
        self.assertFalse(worse, "Scores worse than the baseline:\n" + ab.table(rows))

    def test_the_prediction_plays_the_fixture(self):
        self.assertEqual(self.result["pulls"], self.baseline["pulls"])
        self.assertEqual(self.result["prior_sessions"], self.baseline["prior_sessions"])

    def test_compare_flags_growth_past_the_tolerance(self):
        base = {"scores": {"level: lowest health": -0.05, "replay: damage dealt bias": 0.01}}
        rows = ab.compare({"level: lowest health": -0.07, "replay: damage dealt bias": -0.03}, base)
        self.assertEqual([r[4] for r in rows], [True, False])
        rows = ab.compare({"replay: damage dealt bias": 0.0}, base)
        self.assertTrue(rows[0][4])          # a score that disappears counts as worse


if __name__ == "__main__":
    unittest.main()
