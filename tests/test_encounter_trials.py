"""Synthetic proc opportunities and fixed combat outcomes."""
from collections import Counter, defaultdict
from types import SimpleNamespace
import unittest

import numpy as np

import checkout_paths  # noqa: F401
import defense_calibration as dc
import encounter_trials as et
import mana_audit
from procs import Wisdom
from rotation_search import FURY, WISDOM, GROUND
from rotation_search import Action, RotationRules, replay


class Calibration(unittest.TestCase):
    def test_match_excludes_clusters_and_respects_separate_cooldowns(self):
        ranks = {105626:5, 105627:4, 110874:2}
        attacks = [(t, True, "block", True, ranks, 4) for t in (0, .5, 2, 3, 4, 4.02)]
        effects = defaultdict(list, refund=[0, 3], reck=[0, 2], red=[4.03])
        counts = Counter()
        dc.match_attacks(attacks, effects, counts)
        self.assertEqual((counts["red_n"], counts["red"], counts["stack_n"]), (4, 0, 0))
        self.assertEqual((counts["refund_n"], counts["refund"]), (2, 2))
        self.assertEqual((counts["reck_4_block_n"], counts["reck_4_block"]), (2, 2))

    def test_fit_only_matching_rank_and_preserve_guarantee(self):
        v = dict(RECK_BLOCK=dict(value=.4), RECK_CRIT=dict(value=1))
        c = dict(reck_4_block_n=500, reck_5_block_n=30, reck_5_block=10, reck_5_crit_n=300,
                 red_n=29, outcomes=20, health=100, mana=300)
        items = dict(bags=[dict(item_id=280766, use_effect=dict(heal=1))])
        dc.apply(dict(Reckoning=(5,), Redoubt=(5,)), v, items, c)
        self.assertAlmostEqual(v["RECK_BLOCK"]["value"], 18/50)
        self.assertEqual(v["RECK_CRIT"]["value"], 1)
        self.assertNotIn("REDOUBT_PROC", v)
        self.assertEqual(items["bags"][0]["use_effect"], dict(heal=5, mana=15))

    def test_later_session_does_not_train_its_own_prediction(self):
        _, rows = dc.summarize({"b":dict(counts=dict(red_n=20, red=10)),
                                "a":dict(counts=dict(red_n=10, red=1))})
        self.assertEqual(rows, [("b", "red", 20, 2, 10)])

    def test_native_balance_does_not_change_failed_replay(self):
        r = RotationRules(100, {"Hit":Action(40)})
        casts = [(1, "Hit")]
        actual = replay(r, 3, 30, casts)
        p = SimpleNamespace(rules=r, duration=3, mana=30, actual=actual, casts=casts, fight={})
        readings = [dict(t=t, order=t, mana=30+t*10, mana_max=100, player_cast=False) for t in (0,1)]
        trace = dict(casts=[dict(name="Hit", mana=40)], mana_readings=readings, mana_changes=[],
                     carry_in=dict(last_spend=-1))
        result = mana_audit.audit(p, trace)
        self.assertEqual(result["quiet"]["mana"], 10)
        self.assertEqual(result["first"], (1, "Hit", 10))
        self.assertEqual(result["issues"], list(actual.issues))
        self.assertTrue(result["issues"])


class Trials(unittest.TestCase):
    def setUp(self):
        self.r = RotationRules(100, {"Holy Strike":Action(10, threat=100)})
        self.i = dict(incoming_table=(0,0,0,0,1,1,1), physical_hit=200, magic_dps=0, block_value=200,
                      health=100, regular_swings=1, landing=1, swings_out=1, resolve=0, absorb_per_swing=0)
        self.ev = dict(incoming=self.i, assumptions=dict(RF_ALL=0, MANA_SPRING=0, SS_ICD=3),
                       talents=dict(HS_BLOCK=0, REDOUBT=0, REDOUBT_ANY_SWING=True,
                                    REDOUBT_PROC=0, RECK_BLOCK=0, RECK_CRIT=0),
                       white_threat_per_second=0, shield_damage_threat_per_proc=0,
                       passive_mana=0, refund_fraction=.04)

    def sample(self):
        return et.simulate(self.r, self.ev, 4, 0, [(0, "Holy Strike")], {}, 0, n=100)

    def test_partial_spirit_interval_and_remaining_delay(self):
        self.ev["refund_fraction"] = 0
        rules = RotationRules(100, self.r.actions, spirit_mana_per_second=10)
        result = et.simulate(rules, self.ev, 1, .5, (), {}, 0, n=2, spirit_delay=[.6, 3])
        np.testing.assert_allclose(result["mana"], [54, 50])
        np.testing.assert_allclose(result["spirit_delay"], [0, 2])

    def adaptive(self, plan, duration=4, fraction=.5):
        self.ev["refund_fraction"] = 0
        self.i["judge_landing"] = 1
        return et.simulate(self.r, self.ev, duration, fraction, (), {}, 0, n=100, plan=plan)

    def test_downrank_obeys_shared_cooldown_and_scores_only_landed_ticks(self):
        self.r = RotationRules(100, {GROUND:Action(60, cooldown=8),
                                     "Low":Action(10, family=GROUND, ground_primary_threat_per_tick=3)},
                               consecration_threat_per_tick=10)
        result = self.adaptive("Downrank")
        self.assertTrue(result["policy"].lower.all())
        self.assertTrue((result["mana"] == 40).all())
        self.assertTrue((result["tps"] == 3).all())
        self.assertTrue(self.adaptive("Delay")["policy"].delayed.all())

    def test_delay_protects_next_shield_and_gcd(self):
        self.r = RotationRules(100, {"Holy Shield":Action(20, cooldown=4), GROUND:Action(25, cooldown=8)},
                               shield_charges=4, shield_duration=4, consecration_threat_per_tick=10)
        result = self.adaptive("Delay", 5)
        self.assertTrue((result["mana"] == 10).all())
        self.assertTrue(result["policy"].delayed.all())
        self.assertTrue((self.adaptive("Retry Fury", 5)["tps"] == 6).all())

    def wisdom_rules(self):
        w = Wisdom({"Melee":1}, {"Melee":1}, 3, 7, 1, 0, 1, 1)
        self.r = RotationRules(100, {WISDOM:Action(10), FURY:Action(10),
                                     "Judgement":Action(0, cooldown=8, gcd=False, threat=100)}, wisdom=w)

    def test_judged_wisdom_survives_resealing_and_does_no_fury_damage(self):
        self.wisdom_rules()
        result = self.adaptive("Judge Wisdom", 4)
        self.assertFalse(result["tps"].any())
        self.assertTrue((result["wisdom"] >= 31).all())
        self.assertTrue((result["wisdom"] <= 34).all())
        self.assertTrue((result["mana"] == 30+result["wisdom"]).all())
        self.assertNotIn("Judge Wisdom", list(et.adaptive.plans(self.r, 2)))

    def test_late_wisdom_requires_active_fury_and_time_to_recover(self):
        self.wisdom_rules()
        for seconds, used in ((15, False), (17, True)):
            result = self.adaptive("Late Wisdom", seconds, .30)
            self.assertTrue((result["policy"].used == used).all())
            self.assertTrue((result["tps"] >= 100/seconds).all())

    def test_shared_attack_rolls_when_cast_choices_diverge(self):
        self.wisdom_rules()
        self.i["incoming_table"] = (0,0,0,0,.8,1,1)
        a = self.adaptive("Judge Wisdom")
        b = self.adaptive("Retry Fury")
        self.assertTrue((a["dead"] == b["dead"]).all())

    def test_guaranteed_blocks_refund_twice_and_cannot_fund_opener(self):
        result = self.sample()
        self.assertTrue(result["short"].all())
        self.assertTrue((result["mana"] == 8).all())
        self.assertFalse(result["dead"].any())
        self.assertFalse(result["tps"].any())

    def test_swings_from_behind_miss_or_land_and_are_never_dodged_or_blocked(self):
        self.i["behind_share"] = 1
        self.assertTrue(self.sample()["dead"].all())            # block is 100%
        self.i["incoming_table"] = (0,1,0,0,0,1,1)
        self.assertTrue(self.sample()["dead"].all())            # dodge is 100%
        self.i["incoming_table"] = (1,0,0,0,0,1,1)
        self.assertFalse(self.sample()["dead"].any())
        self.i.update(incoming_table=(0,0,0,0,1,1,1), behind_share=.5)
        dead = self.sample()["dead"]
        self.assertTrue(dead.any() and not dead.all())

    def test_lethal_unblocked_hit_and_repeatable_seed(self):
        self.i["incoming_table"] = (0,0,0,0,0,1,1)
        self.assertTrue(self.sample()["dead"].all())
        self.i["incoming_table"] = (0,0,0,0,.8,1,1)
        dead = self.sample()["dead"]
        self.assertTrue(dead.any() and not dead.all())
        self.assertTrue((dead == self.sample()["dead"]).all())
