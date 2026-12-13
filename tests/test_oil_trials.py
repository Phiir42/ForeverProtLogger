"""Paired attack rolls and mana recovery with and without Shadow Oil."""
from dataclasses import replace
import unittest

import numpy as np

import checkout_paths  # noqa: F401
import encounter_trials as et
from procs import Wisdom
from rotation_search import Action, FURY, RotationRules, WISDOM


class OilTrials(unittest.TestCase):
    def setUp(self):
        self.rules = RotationRules(100, {"Holy Strike": Action(25, cooldown=3, threat=3)},
                                   base_threat_per_second=4.5, spirit_mana_per_second=4)
        self.incoming = dict(incoming_table=(.1, 0, 0, .1, .45, 2, 1), health=150,
                             physical_hit=30, block_value=30, resolve=0, magic_dps=0, absorb_per_swing=0,
                             regular_swings=1, swings_out=1.5, landing=.75, judge_landing=.9)
        self.ev = dict(incoming=self.incoming, assumptions=dict(RF_ALL=.5, MANA_SPRING=.5, SS_ICD=3),
                       talents=dict(HS_BLOCK=0, REDOUBT=0, REDOUBT_ANY_SWING=True,
                                    REDOUBT_PROC=0, RECK_BLOCK=1, RECK_CRIT=1),
                       white_threat_per_second=4.5, shield_damage_threat_per_proc=0,
                       passive_mana=1, refund_fraction=.08)
        self.counts = dict(oil_hits=1, oil_attacks=3, oil_damage=8)

    def pair(self, fraction, casts=(), **kwargs):
        return [et.simulate(self.rules, self.ev, 4, fraction, casts, self.counts, 0, oil,
                            n=128, seed=7301, **kwargs) for oil in (False, True)]

    def test_oil_does_not_change_damage_taken_refunds_or_casts(self):
        bare, coated = self.pair(.05, [(3, "Holy Strike")], spirit_delay=np.linspace(0, 2, 128))
        for key in ("dead", "hp", "mana", "short", "spirit_delay"):
            self.assertGreater(np.unique(bare[key]).size, 1, key)
            np.testing.assert_array_equal(bare[key], coated[key], err_msg=key)
        delta = coated["tps"] - bare["tps"]
        self.assertTrue((delta >= 0).all() and (delta > 0).any())

    def test_guaranteed_bolt_on_each_landed_swing_reckoning_and_holy_strike(self):
        self.incoming["incoming_table"] = (0, 0, 0, 0, 1, 1, 1)
        self.counts["oil_attacks"] = 1
        bare, coated = self.pair(.8, [(0, "Holy Strike"), (3, "Holy Strike")])
        # Each landed attack gives 4 threat. The bolt adds 8 * 1.5 = 12.
        np.testing.assert_array_equal(coated["tps"], 4 * bare["tps"])

    def test_melee_oil_uses_the_trial_seed(self):
        # Four guaranteed hits per fight leave only the bolts random.
        self.incoming.update(incoming_table=(1, 0, 0, 0, 0, 1, 1), landing=1, swings_out=1)

        def threat(seed):
            return et.simulate(self.rules, self.ev, 4, 1, (), self.counts, 0, oil=True, n=64, seed=seed)["tps"]

        first = threat(91)
        np.testing.assert_array_equal(first, threat(91))
        self.assertFalse(np.array_equal(first, threat(92)))

    def test_zero_damage_oil_preserves_adaptive_attacks_and_wisdom_returns(self):
        self.incoming["incoming_table"] = (.1, 0, 0, .1, .45, 1, 1)
        self.counts["oil_damage"] = 0
        actions = {**self.rules.actions, WISDOM: Action(10), FURY: Action(10),
                   "Judgement": Action(0, cooldown=8, gcd=False, threat=18)}
        rates = {"Melee": .5, "Holy Strike": .5}
        wisdom = Wisdom(rates, rates, 3, 7, 1, 0, .75, .9)
        self.rules = replace(self.rules, actions=actions, wisdom=wisdom)
        bare, coated = self.pair(.35, plan="Judge Wisdom")
        self.assertTrue(bare["wisdom"].any())
        for key in ("tps", "wisdom", "mana", "spirit_delay"):
            np.testing.assert_array_equal(bare[key], coated[key], err_msg=key)

    def test_only_paid_casts_restart_the_spirit_timer(self):
        self.incoming["incoming_table"] = (1, 0, 0, 0, 0, 1, 1)
        result = et.simulate(self.rules, self.ev, 1, np.array([.25, .1, 0]), [(0, "Holy Strike")],
                             self.counts, 0, oil=True, n=3, spirit_delay=[.5, .5, 2])
        np.testing.assert_array_equal(result["short"], [False, True, True])
        np.testing.assert_array_equal(result["spirit_delay"], [4, 0, 1])
        np.testing.assert_array_equal(result["mana"], [1.5, 13.5, 1.5])
