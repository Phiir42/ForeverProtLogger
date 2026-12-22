"""One changed decision in a run with a second occurrence of the same disagreement."""
from types import SimpleNamespace
import unittest

from tools import replay_branch as rb
from pipeline import play_disagreements as pd


class Branch(unittest.TestCase):
    def test_match_exact_decision_and_leave_a_second_occurrence_alone(self):
        cases = [pd.Instance("instead", "Holy Strike", "Consecration", 2.001, 0),
                 pd.Instance("instead", "Holy Strike", "Consecration", 8, 1)]
        choice = dict(yours="Holy Strike", advice="Consecration")
        self.assertIs(rb.match(cases, choice, 2), cases[0])
        self.assertIsNone(rb.match(cases, choice, 2.02))
        self.assertIsNone(rb.match(cases, dict(choice, advice="Holy Shield"), 2))
        self.assertIsNone(rb.match(cases + cases, choice, 2))

    def test_compare_only_from_the_edit_and_keep_paired_noise(self):
        def result(opening, threat, hp):
            return SimpleNamespace(open=opening, measures=dict(threat=threat, taken=10, lowest=hp, mana_end=70,
                                                               survival=None, skipped=0, dealt=40))

        cases = [SimpleNamespace(index=n, casts=[1], setup=SimpleNamespace(char={"MANA": 500})) for n in (2, 5, 9)]
        base = [[result(500, 1, .8), result(300, 100, .5), result(250, 50, None)] for i in range(2)]
        alt = [[b[0], result(300, t, .6), result(200, 30, None)] for b, t in zip(base, (110, 120))]
        rows = rb.impacts(alt, base, cases, 1)
        self.assertEqual([r["index"] for r in rows], [5, 9])
        self.assertEqual(rows[0]["effect"]["threat"], 15)
        self.assertAlmostEqual(rows[0]["noise"]["threat"], 10)
        self.assertAlmostEqual(rows[0]["effect"]["lowest"], .1)
        self.assertEqual(rows[1]["effect"]["open"], -50)
        self.assertIsNone(rows[1]["effect"]["lowest"])
        self.assertEqual(len(rb.impacts(base, base, cases, 1)), 1)
