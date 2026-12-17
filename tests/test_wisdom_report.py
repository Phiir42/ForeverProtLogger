"""Whole-run comparisons require matched trials and consistent recovery settings."""
import unittest

import checkout_paths  # noqa: F401
from pipeline import wisdom_plan as wp


def run_rows(reserve=.4, rate=.05):
    first = dict(seconds=10, wait=0, threat=100, taken=80, lowest=.5, deaths=0, wisdom=0, mana_end=.1)
    second = dict(first, wait=10)
    return dict(zone="Run", pulls=2, recovery=dict(reserve=reserve, rate=rate),
                ways={"Wisdom": [first, first], wp.BASE: [first, second]})


class WisdomReport(unittest.TestCase):
    def test_baseline_and_candidate_average_rates_the_same_way(self):
        text = wp.report([dict(chains=[run_rows()])])
        self.assertIn("5.00% of maximum mana per second", text)
        # Mean baseline rate (10 + 5) / 2 = 7.5. The plan's 10 is a third more.
        self.assertIn("| +33.3% |", text)
        self.assertIn("| +0.0% |", text)
        self.assertIn("| Run | 2 | Wisdom |", text)

    def test_different_assumptions_and_incomplete_trials_are_rejected(self):
        for other in (run_rows(0), run_rows(rate=.006)):
            with self.assertRaisesRegex(ValueError, "recovery"):
                wp.report([dict(chains=[run_rows(), other])])
        broken = run_rows()
        broken["ways"]["Wisdom"].pop()
        with self.assertRaisesRegex(ValueError, "per baseline trial"):
            wp.report([dict(chains=[broken])])

    def test_no_data_and_unmeasured_intervals(self):
        self.assertIn("No eligible runs", wp.report([dict(chains=[None])]))
        run = run_rows(0)
        for key, values in run["ways"].items():
            run["ways"][key] = [dict(values[0], threat=0, taken=0)]
        text = wp.report([dict(chains=[run])])
        self.assertIn("No extra waiting", text)
        self.assertIn("| n/a | n/a |", text)
        self.assertNotIn("±", text)
        del run["recovery"]
        self.assertIn("not saved", wp.report([dict(chains=[run])]))
