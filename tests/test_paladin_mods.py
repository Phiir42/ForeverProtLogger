"""Tests of model/paladin_mods.py (item lines that change a paladin ability), the event simulator's Holy Shield block
value modifier and pipeline/modifier_events.py's changes to a simulator setup."""
import unittest
from dataclasses import replace
from unittest import mock

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import fpl_common
from model import item_effects
from model import line_values
from pipeline import modifier_events as me
from model import paladin_mods
from model import pull_sim as ps
from test_pull_sim import mobs, one, setup

TABLE = {"bands": {"1 attacker": {"stun:Hammer of Justice=0.5": 20.0, "cost:Cleanse=25": 0.0},
                   "2-4 attackers": {"stun:Hammer of Justice=0.5": 0.0, "cost:Cleanse=25": 0.0},
                   "Single boss": {"stun:Hammer of Justice=0.5": 8.0, "cost:Cleanse=25": 0.0}},
         "reasons": {"cost:Cleanse=25": "your simulated pulls don't cast Cleanse"}}


class Reading(unittest.TestCase):
    def mods(self, line):
        return [(e["kind"], e.get("mod"), e.get("amount")) for e in item_effects.parse(line)]

    def test_ability_lines_read_into_modifiers(self):
        self.assertEqual(self.mods("Equip: Reduces the cooldown of your Hammer of Justice by 10 sec."),
                         [("ability_mod", "cooldown:Hammer of Justice", 10.0)])
        self.assertEqual(self.mods("Equip: Reduces the Mana cost of Purify and Cleanse by 10%."),
                         [("ability_mod", "cost_pct:Purify", 10.0), ("ability_mod", "cost_pct:Cleanse", 10.0)])
        self.assertEqual(self.mods("Equip: Reduces cooldown on your Lay on Hands by 12 min."),
                         [("ability_mod", "cooldown:Lay on Hands", 720.0)])
        self.assertEqual(self.mods("Equip: Increases the Block Value of your shield by 30% while Holy Shield is "
                                   "active."), [("ability_mod", "shield_block_pct", 30.0)])

    def test_lines_no_pull_can_use_say_why(self):
        for line in ("Equip: Increases the duration of all Blessings by 10%.",
                     "Equip: Your Flash of Light and Holy Light spells have a chance to imbue your target with "
                     "Holy Power."):
            parsed = item_effects.parse(line)
            self.assertEqual(parsed[0]["kind"], "none")
            self.assertTrue(parsed[0]["reason"])


class Values(unittest.TestCase):
    def tearDown(self):
        fpl_common.load_ability_mods()

    def test_value_takes_the_band_then_scales_the_amount(self):
        paladin_mods.load(TABLE)
        r = dict(ability_mods=paladin_mods.table())
        stun = dict(kind="ability_mod", mod="stun:Hammer of Justice", amount=0.5)
        self.assertEqual(paladin_mods.value(stun, dict(r, n_mobs=1)), 20.0)
        self.assertEqual(paladin_mods.value(stun, dict(r, boss=True)), 8.0)
        self.assertEqual(paladin_mods.value(dict(stun, amount=1.0), dict(r, n_mobs=1)), 40.0)
        # a band the table lacks takes the mean of the bands it has
        self.assertAlmostEqual(paladin_mods.value(stun, dict(r, n_mobs=8)), 28 / 3)
        self.assertIsNone(paladin_mods.value(dict(kind="ability_mod", mod="seal_s", amount=4), dict(r, n_mobs=1)))

    def test_the_simulated_value_reaches_the_score_of_an_item_with_the_line(self):
        """Its "Equip:" lines happen at no rate, and the score dropped every effect without a rate."""
        paladin_mods.load(TABLE)
        inputs = {"CHAR": {}, "FIGHT": {"N_MOBS": 1, "MOB_SPEED": 2.0}, "ASSUMPTIONS": {}}
        line = "Equip: Increases the duration of Hammer of Justice by 0.5 sec."
        self.assertEqual(item_effects.stats_for(item_effects.parse(line), item_effects.rates(inputs)), {"Stamina": 20.0})
        with mock.patch.object(line_values, "_candidate_lines", return_value=[(line, 1, "Test Libram")]):
            values = line_values.values_for(inputs, {"Stamina": 1.0}, {})
        self.assertEqual(values[line_values.addon_key(line)], 20.0)

    def test_a_pack_profile_takes_the_band_its_label_names(self):
        """The 5+ attackers profile has 4 enemies on you at once on average and took the 2-4 attackers value."""
        table = {b: {"seal_s=4": v} for b, v in (("2-4 attackers", 2.7), ("5+ attackers", 9.5))}
        seal = dict(kind="ability_mod", mod="seal_s", amount=4.0)
        self.assertEqual(paladin_mods.value(seal, dict(ability_mods=table, n_mobs=4.0, use_band="5+")), 9.5)
        self.assertEqual(paladin_mods.value(seal, dict(ability_mods=table, n_mobs=4.0, use_band="")), 2.7)

    def test_a_lower_mana_cost_on_equip_counts_although_it_happens_at_no_rate(self):
        r = item_effects.rates({"CHAR": {}, "FIGHT": {"N_MOBS": 3, "MOB_SPEED": 2.0}, "ASSUMPTIONS": {}})
        got = item_effects.stats_for(item_effects.parse("Equip: Reduces the Mana cost of spells by 1%."), r)
        self.assertAlmostEqual(got["MP5"], 0.01 * r["mana_cost"] * r["spell_casts"] * 5)

    def test_reason_names_why_a_modifier_is_worth_nothing(self):
        cleanse = [dict(kind="ability_mod", mod="cost:Cleanse", amount=25.0)]
        stun = [dict(kind="ability_mod", mod="stun:Hammer of Justice", amount=0.5)]
        paladin_mods.load(TABLE)
        self.assertEqual(paladin_mods.reason(cleanse), "your simulated pulls don't cast Cleanse")
        self.assertIsNone(paladin_mods.reason(stun))
        paladin_mods.load({})
        self.assertIn("not valued yet", paladin_mods.reason(stun))

    def test_a_modifier_worth_nothing_moves_from_the_values_to_the_reasons(self):
        line = "Equip: Reduces the mana cost of your Cleanse spell by 25."
        key = line_values.addon_key(line)
        paladin_mods.load(TABLE)
        original = line_values._candidate_lines
        line_values._candidate_lines = lambda: [(line, 1, "Test Libram")]
        try:
            self.assertEqual(line_values.line_reasons()[key], "your simulated pulls don't cast Cleanse")
            self.assertNotIn(key, dict(line_values.known_lines()))
            # the simulator script still finds it to value
            self.assertIn(key, dict(line_values.known_lines(judge=False)))
        finally:
            line_values._candidate_lines = original


class Simulator(unittest.TestCase):
    def test_holy_shield_block_value_rises_only_while_holy_shield_is_up(self):
        s = setup(char=dict(BLOCK=200.0), values=dict(SHIELD_BV=20, BV_FLAT=0, SPIKE_DMG=0, HSHIELD_DMG=0),
                  talents=dict(REDOUBT=0.0, RECK_BLOCK=0.0))
        enc = ps.Encounter(mobs=mobs(1, swing_times=tuple(1.0 + 0.5 * i for i in range(16))), max_seconds=10)
        start = ps.Start(mana=1000, seal=None)
        base = one(s, enc, start, casts=[(0.5, ps.SHIELD, None)], seed=2)
        more = one(replace(s, shield_block_pct=50.0), enc, start, casts=[(0.5, ps.SHIELD, None)], seed=2)
        none = one(replace(s, shield_block_pct=50.0), enc, start, casts=[], seed=2)
        self.assertGreater(more.taken["blocked"], base.taken["blocked"])
        self.assertEqual(none.taken["blocked"], one(s, enc, start, casts=[], seed=2).taken["blocked"])

    def test_modifiers_change_the_setup(self):
        s = setup()
        enc = ps.Encounter(mobs=mobs(1), max_seconds=10)
        self.assertEqual(me.apply(s, enc, "cooldown:Judgement", 0.5)[0].spells[ps.JUDGE].cooldown, 7.5)
        self.assertEqual(me.apply(s, enc, "seal_s", 4)[0].seal_seconds, s.seal_seconds + 4)
        self.assertEqual(me.apply(s, enc, "shield_block_pct", 30)[0].shield_block_pct, 30)
        self.assertEqual(me.apply(s, enc, "crusader_power", 33)[0].crusader_power, s.crusader_power + 33)
        # a spell the setup lacks is left as it is
        self.assertEqual(me.apply(s, enc, "cost:Cleanse", 25)[0].spells, s.spells)
        with self.assertRaises(ValueError):
            me.apply(s, enc, "unknown", 1)


if __name__ == "__main__":
    unittest.main()
