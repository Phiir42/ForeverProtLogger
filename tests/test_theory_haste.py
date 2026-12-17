"""Timing of theoretical pulls with a recorded sheet or a pull-start haste reading."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
from model import forever_prot_weights_model as model
from pipeline import rotation_character as rt
from pipeline import rotation_theory as cli
from pipeline import pull_replay as replay
from test_ability_formulas import spellbook


class TheoryHaste(unittest.TestCase):
    def setUp(self):
        char = dict(model.CHAR, LEVEL=48, SPEED=1.9)
        spells = {
            rt.FURY: dict(mana_cost=126, cooldown=0, gcd=1.5),
            rt.WISDOM: dict(mana_cost=153, spell_id=20356, melee_mana=71, judgement_mana=46),
            rt.STRIKE: dict(mana_cost=15, cooldown=10, gcd=1.5),
            rt.SHIELD: dict(mana_cost=135, cooldown=10, gcd=1.5),
            rt.GROUND: dict(mana_cost=288, cooldown=8, gcd=1.5),
            rt.JUDGE: dict(mana_cost=65, cooldown=8, gcd=0),
        }
        self.data = dict(CHAR=dict(buff_independent=char), FIGHT={}, TALENTS={}, ASSUMPTIONS={},
                         buffs=dict(removed=[dict(effects=dict(haste_pct=15))]))
        self.ch = SimpleNamespace(model=model, char=char, spells=spells, proc_rows=[],
                                  weapon=dict(weapon=dict(speed=1.9)), which="buff_independent",
                                  bases=rt.af.rank_bases(spellbook(), 147), formula_data=lambda fight: self.data)
        self.fight = dict(MOB_LVL=45, N_MOBS=1, MOB_ARMOR=2050, MOB_SPEED=2, MOB_RAW_HIT=250, PHYS_SHARE=.9)

    def test_pull_timing_matches_seal_projection_without_hasting_reckoning(self):
        base, evidence = rt.rules_for(self.ch, self.data, self.fight)
        fast, _ = rt.rules_for(self.ch, self.data, self.fight, haste=1.15)
        projected = replay.event_setup(self.ch, self.fight)
        self.assertEqual(projected.spells[rt.STRIKE].cooldown, base.actions[rt.STRIKE].cooldown)
        self.assertEqual(projected.spells[rt.FURY].gcd, base.actions[rt.FURY].gcd)
        self.assertEqual(base.melee_swing_seconds, 1.9)
        self.assertEqual(fast.melee_swing_seconds, 1.9 / 1.15)
        reckoning = evidence["incoming"]["reck_per_s"]
        self.assertAlmostEqual(fast.wisdom.swings - reckoning, (base.wisdom.swings - reckoning) * 1.15)
        self.assertEqual(fast.wisdom.shield_swings, base.wisdom.shield_swings)
        self.assertEqual(fast.wisdom.seal, base.wisdom.seal)
        self.assertGreater(fast.fury_threat_per_second, base.fury_threat_per_second)
        for name in (rt.GROUND, "Consecration (Rank 1)", rt.SHIELD, rt.FURY, rt.WISDOM):
            self.assertEqual(fast.actions[name].gcd, 1.5 / 1.15)
            self.assertEqual(fast.actions[name].cooldown, base.actions[name].cooldown)
        for name in (rt.STRIKE, rt.JUDGE):
            self.assertEqual(fast.actions[name], base.actions[name])
        self.assertNotIn("MELEE_ACTIVE", self.fight)

    def test_recorded_speed_already_includes_haste(self):
        expected, _ = rt.rules_for(self.ch, self.data, self.fight, haste=1.15)
        self.ch.which = "recorded"
        self.ch.char["SPEED"] = 1.9 / 1.15
        self.ch.weapon = {}
        for haste in (None, 1.15):
            rules, _ = rt.rules_for(self.ch, self.data, self.fight, haste=haste)
            self.assertEqual(rules.melee_swing_seconds, 1.9 / 1.15)
            self.assertAlmostEqual(rules.wisdom.swings, expected.wisdom.swings)
            self.assertAlmostEqual(rules.wisdom.seal["Melee"], .475)
            self.assertAlmostEqual(rules.fury_threat_per_second, expected.fury_threat_per_second)
            self.assertEqual(rules.actions[rt.FURY].gcd, 1.5 / 1.15)
        self.assertEqual(self.ch.char["SPEED"], 1.9 / 1.15)

    def test_recorded_report_uses_base_speed_for_attack_power_and_hasted_interval_for_swings(self):
        recorded = dict(self.ch.char, SPEED=1.652)
        self.data["CHAR"]["recorded"] = {k: dict(value=v) for k, v in recorded.items()}
        self.data["snapshot"] = dict(id=1)
        self.data["items"] = dict(equipped=[dict(slot=16, weapon=dict(speed=1.9))])
        with patch.object(rt.recordings, "saved_character", return_value=({}, {}, None)), \
                patch.object(rt.wisdom_observations, "load", return_value={}):
            ch = rt.Character(self.data, {}, dict(character=dict(guid="me")), "recorded",
                              overrides={"AP": recorded["AP"] + 14})
        ch.spells = {name: self.ch.spells[name] for name in (rt.FURY, rt.STRIKE, rt.JUDGE)}
        self.assertAlmostEqual(ch.char["W_MIN"] - recorded["W_MIN"], 1.9)
        self.assertAlmostEqual(ch.char["W_MAX"] - recorded["W_MAX"], 1.9)
        report = cli.theory(ch, None, [1], 1.4, 1)
        self.assertIn("1.652 s", report)
        self.assertIn("1.304 s global cooldown", report)
        self.assertIn("Holy Strike 1", report)

    def test_slimmed_spellbook_uses_numeric_gcd_before_haste(self):
        for name in (rt.FURY, rt.SHIELD, rt.STRIKE, rt.JUDGE):
            self.ch.spells[name].update(cooldown=None, gcd=None)
        rules, _ = rt.rules_for(self.ch, self.data, self.fight, haste=1.15)
        self.assertEqual(rules.actions[rt.FURY].gcd, 1.5 / 1.15)
        self.assertEqual(rules.actions[rt.SHIELD].gcd, 1.5 / 1.15)
        self.assertEqual(rules.actions[rt.STRIKE].gcd, 1.5)
        self.assertFalse(rules.actions[rt.JUDGE].gcd)

    def test_other_haste_changes_swing_interval_only(self):
        rules, _ = rt.rules_for(self.ch, self.data, self.fight, haste=1.2)
        self.assertEqual(rules.melee_swing_seconds, 1.9 / 1.2)
        self.assertEqual(rules.actions[rt.FURY].gcd, 1.5)

    def test_check_uses_only_known_included_pull_readings(self):
        self.assertEqual(rt.typical_haste(self.data), 1)
        self.data["per_pull"] = [dict(haste=1), dict(haste=1, skip="short"), {}, dict(haste=None),
                                 dict(haste=1.15), dict(haste=1.15)]
        self.assertEqual(rt.typical_haste(self.data), 1.15)
