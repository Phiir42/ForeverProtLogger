"""Compare shared and separate trials, including choices made between global cooldowns."""
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_pull_sim import setup, mobs, ps, report
from model import priority_trials as trials
from pipeline import priority_comparison as comparison


class PriorityTrials(unittest.TestCase):
    def test_threat_change_error_pairs_seeds_for_the_whole_group(self):
        def swings(*values):
            return [SimpleNamespace(threat=x) for x in values]
        same = [swings(11, 22, 33), swings(33, 11, 22)]
        self.assertAlmostEqual(comparison.threat_change_se(same, [40, 30, 50]), 0)
        self.assertAlmostEqual(comparison.threat_change_se([swings(8, 12)], [10, 10]), .2)
        self.assertEqual(comparison.threat_change_se([swings(8, 12), swings(12, 8)], [20, 20]), 0)
        self.assertIsNone(comparison.threat_change_se(same, [0, 0, 0]))
        self.assertIsNone(comparison.threat_change_se([swings(8)], [10]))
        with self.assertRaises(ValueError):
            comparison.threat_change_se(same, [40, 30])

    def test_every_permutation_matches_a_separate_run(self):
        sheet = setup()
        low = "Consecration (Rank 1)"
        spells = {**sheet.spells, low: replace(sheet.spells[ps.GROUND], cost=65, family=ps.GROUND)}
        sheet = replace(sheet, spells=spells)
        enc = ps.Encounter(mobs=mobs(3), max_seconds=21)
        for mana, floor in ((830, 150), (125, 0)):
            case = sheet, enc, ps.Start(mana=mana, seal=None), [(6.0, ps.STRIKE, 0)]
            policies = {(o, r): report.policy_for(o, r, spells, floor)
                        for o, r in report.candidates(spells, single=True)}
            shared = trials.trials(case, policies, 3, 19)
            self.assertEqual(len(shared), 192)
            for key, policy in policies.items():
                separate = ps.simulate(*case[:3], policy, case[3], runs=3, seed=19)
                self.assertEqual(shared[key], [trials.Sample(r.threat, r.taken, r.mana_end, r.low_mana, r.health_min)
                                               for r in separate], (key, mana))

    def test_equal_choices_share_work_but_different_reserves_do_not(self):
        case = setup(), ps.Encounter(mobs=mobs(), max_seconds=1), ps.Start(mana=0), ()
        orders = [(ps.FURY, ps.GROUND), (ps.GROUND, ps.FURY)]
        policies = {(i, reserve): ps.Priority(order, {ps.GROUND: reserve})
                    for i, order in enumerate(orders) for reserve in (0, 200)}
        with patch.object(ps, "Pull", wraps=ps.Pull) as constructor:
            results = trials.trials(case, policies, 5, 3)
        self.assertEqual(constructor.call_count, 10)
        self.assertEqual(len(results), 4)
        self.assertTrue(all(len(rows) == 5 for rows in results.values()))

    def test_special_policies_are_outside_the_permutation_search(self):
        for policy in (ps.Priority([ps.FURY, ps.FURY]), ps.Priority([ps.FURY], not_before={ps.FURY: 3})):
            with self.assertRaises(ValueError):
                trials.trials(None, {"plan": policy}, 1, 0)

    def test_final_run_count_can_be_smaller_than_the_screening_sample(self):
        case = setup(), ps.Encounter(mobs=mobs(), max_seconds=10), ps.Start(mana=400), ()
        rows, _ = report.rank([case], runs=1, first_runs=3, seed=13)
        for row in rows:
            policy = report.policy_for(row["order"], row["reserve"], case[0].spells)
            one, = ps.simulate(*case[:3], policy, runs=1, seed=13)
            self.assertEqual(row["threat"], one.threat)
            self.assertEqual(row["threat_se"], 0)
