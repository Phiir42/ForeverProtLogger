"""Melee rate calibration for native pull replays."""
import unittest

import checkout_paths  # noqa: F401
from model import forever_prot_weights_model as model
from model import model_modes
from pipeline.pull_haste import replay_fight
from model.rotation_calibration import calibrate


class PullHaste(unittest.TestCase):
    def setUp(self):
        self.fight = dict(N_MOBS=1, MOB_LVL=45, MOB_SPEED=2.0, MOB_RAW_HIT=250, PHYS_SHARE=.9)
        self.data = dict(CHAR=dict(buff_independent=dict(SPEED=dict(value=1.9))),
                         TALENTS={}, FIGHT={}, ASSUMPTIONS=dict(MELEE_ACTIVE=dict(value=.8)))
        self.inputs = model_modes.merged(model, self.data, "buff_independent")[0]

    def test_mixed_pulls_reuse_the_same_group_without_accumulating_haste(self):
        for haste in (1.15, 1, None, 1.15):
            saved = dict(haste=haste, swing_interval=1.652)
            adjusted = replay_fight(self.fight, saved, self.inputs)
            if haste == 1.15:
                self.assertAlmostEqual(adjusted["MELEE_ACTIVE"], .8 * 1.15)
            else:
                self.assertEqual(adjusted, self.fight)
            self.assertIsNot(adjusted, self.fight)
        self.assertNotIn("MELEE_ACTIVE", self.fight)
        self.assertEqual(self.inputs["ASSUMPTIONS"]["MELEE_ACTIVE"], .8)
        self.assertEqual(self.inputs["CHAR"]["SPEED"], 1.9)

    def test_pull_haste_replaces_any_haste_already_on_the_sheet(self):
        for saved in ({}, {"haste": 1.15}):
            self.assertEqual(replay_fight(self.fight, saved, self.inputs, sheet_haste=1.15), self.fight)
        slower = replay_fight(self.fight, dict(haste=1), self.inputs, sheet_haste=1.15)
        self.assertAlmostEqual(slower["MELEE_ACTIVE"], .8 / 1.15)

    def test_encounter_override_takes_precedence_even_at_zero(self):
        for active in (0, .94):
            fight = dict(self.fight, MELEE_ACTIVE=active)
            adjusted = replay_fight(fight, dict(haste=1.15), self.inputs)
            self.assertAlmostEqual(adjusted["MELEE_ACTIVE"], active * 1.15)
            self.assertEqual(fight["MELEE_ACTIVE"], active)

    def test_only_regular_swings_scale_before_reckoning(self):
        spells = {"Holy Shield": {}}
        base, direct, evidence = calibrate(model, self.data, self.fight, spells)
        adjusted = replay_fight(self.fight, dict(haste=1.15), self.inputs)
        fast, direct_fast, observed = calibrate(model, self.data, adjusted, spells)
        reckoning = evidence["incoming"]["reck_per_s"]
        self.assertGreater(reckoning, 0)
        self.assertAlmostEqual(evidence["swings"] - reckoning, .8 / 1.9)
        self.assertAlmostEqual(observed["swings"] - reckoning, .8 * 1.15 / 1.9)
        self.assertEqual(observed["extra_swings"], evidence["extra_swings"])
        self.assertEqual(direct_fast, direct)
        self.assertGreater(fast["fury_threat_per_second"], base["fury_threat_per_second"])
        self.assertEqual(fast["base_mana_per_second"], base["base_mana_per_second"])

    def test_invalid_multipliers_are_rejected(self):
        for bad in (0, -1, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                replay_fight(self.fight, dict(haste=bad), self.inputs)
            with self.assertRaises(ValueError):
                replay_fight(self.fight, dict(haste=1), self.inputs, sheet_haste=bad)
