"""The survival cost in pipeline/live_encounters.py: which rows tie on it, when an incumbent or an order without an
added ability stays, and the earlier rule for rows without the group healer."""
import unittest
from types import SimpleNamespace as NS

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import live_encounters as le


def row(survival, value, se=0.001, taken=100.0, dps=10.0):
    return dict(survival=survival, survival_se=se, value=value, taken=taken, dps=dps, lowest=0.5, lowest_se=0.01)


class SafeRows(unittest.TestCase):
    def test_ties_within_two_standard_errors_or_the_tolerance(self):
        a, b, c = row(1.00, 1), row(1.015, 1), row(1.10, 1)
        self.assertEqual(le.safe_rows([a, b, c]), [a, b])
        wide = row(1.05, 1, se=0.03)
        self.assertEqual(le.safe_rows([a, wide]), [a, wide])

    def test_rows_without_the_healer_keep_lowest_health_then_damage_taken(self):
        a = dict(taken=100.0, lowest=0.50, lowest_se=0.01, survival=None)
        b = dict(taken=101.0, lowest=0.49, lowest_se=0.01, survival=None)
        c = dict(taken=90.0, lowest=0.40, lowest_se=0.01, survival=None)
        self.assertEqual(le.safe_rows([a, b, c]), [a, b])


class Picks(unittest.TestCase):
    def test_threat_decides_among_survival_ties(self):
        incumbent, other = row(1.00, 100), row(1.01, 120)
        self.assertIs(le.select([incumbent, other]), other)

    def test_incumbent_stays_within_the_replay_error(self):
        incumbent, safer = row(1.05, 100), row(1.00, 60)
        self.assertIs(le.select([incumbent, safer]), incumbent)
        self.assertIs(le.select([row(1.20, 100), safer]), safer)

    def test_an_incumbent_behind_on_survival_and_threat_is_replaced(self):
        # The boss order with Seal of the Crusader on Maraudon snapshot 216: survival cost 1.028 +/- 0.005 against
        # 1.003 +/- 0.005, net threat 286 against 338. Survival alone would not clear the replay error; threat does.
        better = row(1.003, 338, se=0.005)
        self.assertIs(le.select([row(1.028, 286, se=0.005), better]), better)
        # Tied on threat, the same survival gap keeps the incumbent.
        incumbent = row(1.028, 330, se=0.005)
        self.assertIs(le.select([incumbent, better]), incumbent)

    def test_a_copy_of_the_order_without_does_not_win(self):
        without, other, copy = row(1.10, 100), row(1.11, 90), row(1.10, 100)
        self.assertIsNone(le.exorcism_choice([without, other, copy]))

    def test_an_added_ability_with_a_survival_gain_past_the_error(self):
        without, added = row(1.20, 100), row(1.00, 90)
        self.assertIs(le.exorcism_choice([without, added]), added)


class DeathCostTest(unittest.TestCase):
    def test_a_death_never_costs_less_than_surviving(self):
        enc = NS(healer=object(), mobs=(NS(swing=500.0, speed=2.0, swing_uptime=1.0),), loose_net=1.0,
                 group_saved=0.0)
        survived = NS(healing=dict(healer_mana=1.8), health_min=100.0, at_risk=0.0, died_at=None)
        died = NS(healing=dict(healer_mana=0.3), health_min=0.0, at_risk=0.0, died_at=12.0)
        alive, dead = le.survival_costs([survived, died], enc, 5000.0)
        self.assertGreater(dead, alive)
        self.assertAlmostEqual(dead, 0.3 + le.LOWEST_RATE + le.DEATH_COST)



if __name__ == "__main__":
    unittest.main()
