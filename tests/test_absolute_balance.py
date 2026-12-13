"""Mana exactly equal to a spell cost at the start of a dungeon pull."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

import checkout_paths  # noqa: F401
import dungeon_trials as dungeon
import encounter_trials as trials
from rotation_search import Action, RotationRules


class AbsoluteBalance(unittest.TestCase):
    def setUp(self):
        self.rules = RotationRules(100, {"Holy Strike": Action(57, cooldown=5, threat=10)})
        self.ch = SimpleNamespace(fight=dict.fromkeys(dungeon.rt.FIGHT_KEYS, 1))
        self.ev = dict(
            incoming=dict(incoming_table=(1, 0, 0, 0, 0, 1, 2), health=100, regular_swings=0,
                          physical_hit=0, block_value=0, magic_dps=0, resolve=0, absorb_per_swing=0,
                          swings_out=0, landing=1, judge_landing=1),
            assumptions=dict(STACKING_STA=0, HP_PER_STA=10, KINGS=1, RF_ALL=0, MANA_SPRING=0, SS_ICD=3),
            talents=dict(HS_BLOCK=0, REDOUBT=0, REDOUBT_ANY_SWING=True, REDOUBT_PROC=0, RECK_BLOCK=0, RECK_CRIT=0),
            white_threat_per_second=0, shield_damage_threat_per_proc=0, passive_mana=0, refund_fraction=0)

    def test_carry_exact_cost_without_fraction_round_trip(self):
        # First pull starts at 50 and earns 7 mana. The second has no income.
        sequence = [(dict(length=1, start_mana=.5), dict(N_MOBS=1), None, 35),
                    (dict(length=1, start_mana=.1), dict(N_MOBS=1), 0, 0)]
        with patch.object(dungeon, "projected", return_value=(self.rules, self.ev)):
            result = dungeon.run(self.ch, {}, sequence, {}, "Retry Fury", n=2)
        np.testing.assert_array_equal(result["tps"], [5, 5])
        np.testing.assert_array_equal(result["wait"], [0, 0])
        np.testing.assert_array_equal(result["end"], [0, 0])

    def test_decimal_opening_pays_exact_cost_but_not_a_shortfall(self):
        for fraction, expected in ((.57, 10), (.5699, 0)):
            with self.subTest(fraction=fraction), patch.object(dungeon, "projected", return_value=(self.rules, self.ev)):
                sequence = [(dict(length=1, start_mana=fraction), dict(N_MOBS=1), None, 0)]
                result = dungeon.run(self.ch, {}, sequence, {}, "Retry Fury", n=1)
                self.assertEqual(result["tps"][0], expected)

    def test_absolute_input_is_copied_and_payment_remains_strict(self):
        balances = np.array([57., np.nextafter(57., 0.), 58., 0.])
        before = balances.copy()
        for plan in (None, "Retry Fury"):
            with self.subTest(plan=plan):
                result = trials.simulate(self.rules, self.ev, 1, balances/100, [(0, "Holy Strike")], {}, 0,
                                         n=4, plan=plan, starting_mana=balances)
                np.testing.assert_array_equal(result["tps"], [10, 0, 10, 0])
                np.testing.assert_array_equal(result["mana"], [0, before[1], 1, 0])
                np.testing.assert_array_equal(balances, before)

    def test_fraction_only_callers_keep_their_starting_fraction(self):
        result = trials.simulate(self.rules, self.ev, 1, np.array([.5, .6]), [(0, "Holy Strike")], {}, 0, n=2)
        np.testing.assert_array_equal(result["mana"], [50, 3])
