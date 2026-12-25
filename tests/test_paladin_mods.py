"""Tests of model/paladin_mods.py (item lines that change a paladin ability), the event simulator's Holy Shield block
value modifier and pipeline/modifier_events.py's changes to a simulator setup."""
import math
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import fpl_common
from model import encounter_scores
from model import item_effects
from model import line_values
from pipeline import modifier_events as me
from model import paladin_mods
from model import pull_sim as ps
from test_pull_sim import mobs, one, setup

TABLE = {"bands": {"1 attacker": {"stun:Hammer of Justice=0.5": 20.0, "cost:Cleanse=25": 0.0},
                   "2-4 attackers": {"stun:Hammer of Justice=0.5": 0.0, "cost:Cleanse=25": 0.0},
                   "Single boss": {"stun:Hammer of Justice=0.5": 8.0, "cost:Cleanse=25": 0.0}},
         "errors": {"1 attacker": {"stun:Hammer of Justice=0.5": 6.0, "cost:Cleanse=25": 0.0},
                    "Single boss": {"stun:Hammer of Justice=0.5": 9.0, "cost:Cleanse=25": 0.0}},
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

    def test_the_error_of_a_simulated_value_reaches_the_margins(self):
        """An item with only such a line had a margin of 0 whatever the simulator's dice did."""
        paladin_mods.load(TABLE)
        line = "Equip: Increases the duration of Hammer of Justice by 0.5 sec."
        inputs = {"CHAR": {}, "FIGHT": {"N_MOBS": 1, "MOB_SPEED": 2.0}, "ASSUMPTIONS": {}}
        rates = item_effects.rates(inputs)
        item = dict(effects=item_effects.parse(line))
        with mock.patch.object(encounter_scores.model_modes, "item_effects_of", side_effect=lambda x: x["effects"]):
            self.assertEqual(encounter_scores.rate_error([item], {"ITEM_RATES": rates}, {"Stamina": 1.5}, {}), 9.0)
            self.assertEqual(encounter_scores.rate_error([item], {"ITEM_RATES": dict(rates, boss=True)},
                                                         {"Stamina": 1.0}, {}), 9.0)
        with mock.patch.object(line_values, "_candidate_lines", return_value=[(line, 1, "Test Libram")]):
            self.assertEqual(line_values.errors_for(inputs, {"Stamina": 1.5}, {}, {}), [9.0])

    def test_a_table_without_errors_gives_no_margin(self):
        """Tables written before 25 December have "se" instead, which a unit near 0 made meaningless."""
        paladin_mods.load(dict(TABLE, errors=None, se=TABLE["errors"]))
        self.assertEqual(paladin_mods.dice_error(dict(kind="ability_mod", mod="stun:Hammer of Justice", amount=0.5),
                                                 dict(ability_mod_errors=paladin_mods.errors(), n_mobs=1)), 0.0)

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


class FakeEvents:
    """Two bands of one pull whose survival cost swings by 10% from run to run around 1. 10 Stamina save 5% in packs,
    but with fewer than 20 runs the dice say it costs 5%, and on bosses it always seems to. Every modifier saves 2%.
    Opening with Seal of the Crusader, an order only its modifiers add, saves 3% by itself."""
    mana_value, stamina_hp, modifier = 0.0, 150.0, None

    def __init__(self, ctx, history, rotation, runs, boss):
        self.runs, self.played = runs, []
        self.bands = {b: dict(cases=[(1.0, None)], orders=[("a",)], weight=1.0) for b in ("2-4 attackers", "Single boss")}

    def run(self, ranks, stamina=0.0):
        out = {}
        for name, b in self.bands.items():
            n = b.get("runs", self.runs)
            self.played.append((name, n, bool(stamina)))
            level = 0.98 if self.modifier and self.modifier[1] else 1.0
            if stamina:
                level = 0.95 if n >= 20 and name != "Single boss" else 1.05
            cost = [level * (0.9 if k % 2 else 1.1) for k in range(n)]
            opening = (1.0, 0.97) if self.modifier and self.modifier[0] in me.CRUSADER_MODS else (1.0,)
            out[name] = [[dict(weight=1.0, cost=[c * f for c in cost], threat=[100.0] * n, spend=[0.0] * n,
                               seconds=[10.0] * n, dealt=[100.0] * n, taken=[100.0] * n, raw=1000.0, hp=1000.0,
                               order=("a",))] for f in opening]
        return out


class Unit(unittest.TestCase):
    def test_the_unit_is_played_with_more_runs_and_a_band_without_a_clear_one_is_left_out(self):
        """On 25 December the unit came out below 0 on bosses, and Libram of Law scored -25 there."""
        ctx = SimpleNamespace(saved={}, lam=1.0, base=SimpleNamespace(char={"LEVEL": 55}))
        with mock.patch.object(me.te.tp, "make_context", return_value=ctx), \
                mock.patch.object(me, "ModifierEvents", FakeEvents):
            _, events, bands, errors, units = me.value_all(None, None, None, None, 2, [("judge_damage_pct", 4.0)])
        self.assertEqual(list(bands), ["2-4 attackers"])
        self.assertLess(units["Single boss"][0], 0)
        self.assertAlmostEqual(units["2-4 attackers"][0], -100 * math.log(0.95) / 10)
        self.assertAlmostEqual(bands["2-4 attackers"]["judge_damage_pct=4"], 10 * math.log(0.98) / math.log(0.95), 3)
        self.assertGreater(errors["2-4 attackers"]["judge_damage_pct=4"], 0)
        # the unit's pulls first, then the base build and the modifier with the ordinary runs
        self.assertEqual(events.played, [("2-4 attackers", 20, False), ("Single boss", 80, False),
                                         ("2-4 attackers", 20, True), ("Single boss", 80, True),
                                         ("2-4 attackers", 2, False), ("2-4 attackers", 2, False)])

    def test_a_crusader_line_is_not_credited_with_the_order_it_adds(self):
        """Libram of Fervor would have been paid for opening with Seal of the Crusader, which you can do without it."""
        ctx = SimpleNamespace(saved={}, lam=1.0, base=SimpleNamespace(char={"LEVEL": 55}))
        with mock.patch.object(me.te.tp, "make_context", return_value=ctx), \
                mock.patch.object(me, "ModifierEvents", FakeEvents):
            bands = me.value_all(None, None, None, None, 2, [("crusader_power", 33.0), ("seal_s", 4.0)])[2]
        for key in ("crusader_power=33", "seal_s=4"):
            self.assertAlmostEqual(bands["2-4 attackers"][key], 10 * math.log(0.98) / math.log(0.95), 3)

    def test_the_standard_error_of_a_value_counts_survival_and_threat(self):
        def rows(cost, threat):
            return [dict(weight=1.0, cost=cost, threat=threat, spend=[0.0] * 2, seconds=[10.0] * 2, dealt=[1.0] * 2,
                         taken=[1.0] * 2, raw=1000.0, hp=1000.0)]
        base = rows([1.0, 1.0], [100.0, 100.0])
        self.assertAlmostEqual(me.te.paired_value_se(rows([0.99, 1.01], [100.0] * 2), base, 1.0, 0.0), 1.0)
        self.assertAlmostEqual(me.te.paired_value_se(rows([1.0] * 2, [97.0, 103.0]), base, 0.5, 0.0), 1.5)
        # a run that costs 1% more life and gains 3% threat at half weight: 0.5 either side
        self.assertAlmostEqual(me.te.paired_value_se(rows([0.99, 1.01], [97.0, 103.0]), base, 0.5, 0.0), 0.5)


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
