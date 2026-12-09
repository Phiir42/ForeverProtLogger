"""Tests for scripts/fpl_export.py.

Unit tests feed made-up records to the exporter's pieces. The last class runs the whole export on the real
SavedVariables and combat log of the Zul'Farrak run (2026-12-09) when they're on this machine, and is skipped
otherwise.
"""
import io
import json
import math
import os
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import fpl_export as fe  # noqa: E402

CONSTS = fe.load_constants()


def tip(*lines):
    return [dict(l=x) for x in lines]


def aura(sid, name, text, mine=False, rank=None, source="party1"):
    return dict(spell_id=sid, name=name, rank=rank, filter="HELPFUL", mine=mine, source=source,
                tooltip=tip(name, text))


# ---------------------------------------------------------------------------
class ParseEffects(unittest.TestCase):
    def test_flat_stats(self):
        self.assertEqual(fe.parse_effects("Increases Stamina by 42."), {"sta": 42})
        self.assertEqual(fe.parse_effects("Increases armor by 180."), {"armor": 180})
        self.assertEqual(fe.parse_effects("Spell damage increased by up to 16."), {"sp": 16})
        self.assertEqual(fe.parse_effects("Restores 10 mana every 5 sec."), {"mp5": 10})

    def test_percent_stats_are_multipliers_not_flat(self):
        self.assertEqual(fe.parse_effects("Increases stats by 10%."), {"stat_mult": 1.1})
        self.assertEqual(fe.parse_effects("All stats increased by 8%."), {"stat_mult": 1.08})
        # a percentage is never read as a flat value
        self.assertEqual(fe.parse_effects("Increases Stamina by 10%."), {})

    def test_mana_ticks(self):
        self.assertEqual(fe.parse_effects("Gain 6 mana every 2 seconds."), {"mana_per_s": 3.0})

    def test_haste(self):
        self.assertEqual(fe.parse_effects("Grants 15% haste and 10 mana regen every 5 seconds.")["haste_pct"], 15)


class CampParts(unittest.TestCase):
    TEXT = ("Gained the following from your camp:\\nMana Well: Restores 29 mana every 5 sec.\\n"
            "Fish Bowl: All stats increased by 8%.\\nFirst Aid Kit: Increases Stamina by 20.")

    def test_split(self):
        parts = fe.camp_parts(self.TEXT)
        self.assertEqual([p[0] for p in parts], ["Mana Well", "Fish Bowl", "First Aid Kit"])

    def test_classify_reads_camp_values_from_the_tooltip(self):
        snap = dict(auras=[aura(1229741, "Camp Benefits", self.TEXT, source="player")])
        (rec,) = fe.classify_auras(snap, CONSTS, {})
        self.assertEqual(rec["kind"], "camp")
        self.assertEqual(rec["effects"], {"mp5": 29, "stat_mult": 1.08, "sta": 20})

    def test_unknown_camp_part_stops(self):
        snap = dict(auras=[aura(1229741, "Camp Benefits", "Gained the following:\\nRubber Duck: Increases Spirit by 3.")])
        with self.assertRaises(fe.UnknownBuffs) as cm:
            fe.classify_auras(snap, CONSTS, {})
        self.assertIn("Rubber Duck", str(cm.exception))


class ClassifyAuras(unittest.TestCase):
    def test_unknown_buff_stops_and_lists_it(self):
        snap = dict(auras=[aura(999999, "Mystery Buff", "Increases Strength by 12.")])
        with self.assertRaises(fe.UnknownBuffs) as cm:
            fe.classify_auras(snap, CONSTS, {})
        msg = str(cm.exception)
        self.assertIn("999999", msg)
        self.assertIn("Mystery Buff", msg)
        self.assertIn("'str': 12", msg)

    def test_unknown_rank_of_a_known_buff_names_the_ranks_on_file(self):
        snap = dict(auras=[aura(1245, "Power Word: Fortitude", "Increases Stamina by 8.", rank="Rank 1")])
        with self.assertRaises(fe.UnknownBuffs) as cm:
            fe.classify_auras(snap, CONSTS, {})
        self.assertIn("this rank isn't in the table", str(cm.exception))

    def test_tooltip_value_wins_over_the_table(self):
        snap = dict(auras=[aura(2791, "Power Word: Fortitude", "Increases Stamina by 43.", rank="Rank 4")])
        (rec,) = fe.classify_auras(snap, CONSTS, {})
        self.assertEqual(rec["effects"]["sta"], 43)
        self.assertEqual(rec["value_source"], "tooltip")
        self.assertTrue(rec["notes"])

    def test_class_buff_kind_follows_the_caster(self):
        mine = fe.classify_auras(dict(auras=[aura(20217, "Blessing of Kings", "Increases stats by 10%.", mine=True)]),
                                 CONSTS, {})
        theirs = fe.classify_auras(dict(auras=[aura(20217, "Blessing of Kings", "Increases stats by 10%.")]), CONSTS, {})
        self.assertEqual(mine[0]["kind"], "self")
        self.assertEqual(theirs[0]["kind"], "group")

    def test_harmful_auras_are_ignored(self):
        a = aura(999999, "Some Debuff", "Decreases armor by 100.")
        a["filter"] = "HARMFUL"
        self.assertEqual(fe.classify_auras(dict(auras=[a]), CONSTS, {}), [])


# ---------------------------------------------------------------------------
def char(**kw):
    base = dict(LEVEL=48, HP=5334, ARMOR=4495, DEF=267, AP=424, SP=67, DODGE=5.951, PARRY=7.011, BLOCK=6.08, STR=150,
                HIT=4.5, CRIT=10.67, EXP=0.0, W_MIN=82.54, W_MAX=104.5, SPEED=1.652, INT=74, SPI=115, MANA=2033, MP5=10)
    base.update(kw)
    return {k: fe.V(v, "snapshot") for k, v in base.items()}


def buff(name, kind, **eff):
    return dict(spell_id=0, name=name, kind=kind, effects=eff, notes=[], parts=[])


class BuffIndependent(unittest.TestCase):
    def setUp(self):
        self.items = dict(unit_stat=dict(str=150, agi=64, sta=277, int=74, spi=115), equipped=[], sets=[])

    def run_bi(self, auras, **kw):
        return fe.buff_independent(char(**kw), auras, CONSTS, {}, self.items, dict(min=25, max=47, speed=1.9))

    def test_group_stamina_under_own_kings(self):
        auras = [buff("Power Word: Fortitude", "group", sta=42), buff("Blessing of Kings", "self", stat_mult=1.1)]
        c, removed, kept, sp, info = self.run_bi(auras)
        hp_sta = CONSTS["conversions"]["HP_PER_STA"]
        self.assertAlmostEqual(c["HP"]["value"], 5334 - 42 * 1.1 * hp_sta, places=2)
        self.assertEqual(c["HP"]["source"], "snapshot-minus-buffs")
        self.assertEqual([b["name"] for b in removed], ["Power Word: Fortitude"])
        self.assertEqual(c["STR"]["value"], 150)            # untouched

    def test_world_buff_health_mp5_and_haste(self):
        auras = [buff("Warchief's Blessing", "world", hp=300, mp5=10, haste_pct=15)]
        c, *_ = self.run_bi(auras)
        self.assertAlmostEqual(c["HP"]["value"], 5334 - 300)
        self.assertAlmostEqual(c["MP5"]["value"], 0)
        self.assertAlmostEqual(c["SPEED"]["value"], 1.652 * 1.15, places=3)

    def test_strength_buff_moves_attack_power_and_weapon_damage(self):
        auras = [buff("Strength of Earth", "group", str=25)]
        c, *_ = self.run_bi(auras, STR=175, AP=474)
        ap_str, ap_dps = CONSTS["conversions"]["AP_PER_STR"], CONSTS["conversions"]["AP_PER_DPS"]
        self.assertAlmostEqual(c["STR"]["value"], 150)
        self.assertAlmostEqual(c["AP"]["value"], 474 - 25 * ap_str)
        self.assertAlmostEqual(c["W_MIN"]["value"], 82.54 - 25 * ap_str / ap_dps * 1.9, places=2)

    def test_camp_multiplier_is_taken_off(self):
        auras = [buff("Camp Benefits", "camp", stat_mult=1.08), buff("Blessing of Kings", "self", stat_mult=1.1)]
        c, *_ = self.run_bi(auras, STR=165)
        self.assertAlmostEqual(c["STR"]["value"], 165 / (1.08 * 1.1) * 1.1, places=2)

    def test_another_paladins_kings_stops(self):
        with self.assertRaises(fe.Stop):
            self.run_bi([buff("Blessing of Kings", "group", stat_mult=1.1)])

    def test_unexplained_spell_power_is_left_out(self):
        self.items["equipped"] = [dict(stats={"Spell power": 50})]
        c, removed, kept, sp, info = self.run_bi([], SP=67)
        self.assertEqual(sp["unexplained"], 17.0)
        self.assertEqual(c["SP"]["value"], 50)


# ---------------------------------------------------------------------------
JOF = dict(spell="Seal of Fury", pattern=r"inflicts (\d+) to (\d+) Holy damage", combine="mean")


def snap_with(sid, level, sp, lo, hi, talents=()):
    return dict(id=sid, complete=True, stats=dict(GetSpellBonusDamage=[0, sp]), header=dict(level=level),
                talents=dict(nodes=[dict(name=n, rank=r) for n, r in talents]),
                spellbook=dict(spells=[dict(name="Seal of Fury", rank="Rank 5",
                                            tooltip=tip("Seal of Fury", f"Judgement inflicts {lo} to {hi} Holy damage."))]))


class TooltipSeries(unittest.TestCase):
    def consts(self):
        return dict(abilities={"Judgement of Fury": dict(base="JOF_BASE", coef="C_JOF", tooltip=JOF)})

    def test_value_and_rounding(self):
        v, sd, other = fe.tooltip_value(dict(tooltip=tip("Judgement inflicts 118 to 127 Holy damage.")), JOF)
        self.assertEqual(v, 122.5)
        self.assertAlmostEqual(sd, math.sqrt(2 / 12) / 2)
        self.assertIsNone(other)

    def test_slope_within_a_level_and_base_by_level(self):
        snaps = [snap_with(1, 47, 83, 118, 127), snap_with(3, 47, 67, 112, 121), snap_with(5, 48, 67, 115, 124)]
        t = fe.tooltip_series(snaps, snaps[-1], self.consts())["Judgement of Fury"]
        self.assertAlmostEqual(t["coef"], 6 / 16)
        self.assertAlmostEqual(t["base0_by_level"][47], 116.5 - 6 / 16 * 67)
        self.assertAlmostEqual(t["base0_by_level"][48], 119.5 - 6 / 16 * 67)
        self.assertAlmostEqual(t["base0"], t["base0_by_level"][48])
        self.assertAlmostEqual(fe.tooltip_level_shift(t, 47), 3.0)
        self.assertIsNone(fe.tooltip_level_shift(t, 48))
        self.assertIsNone(fe.tooltip_level_shift(t, 45))

    def test_one_spell_power_per_level_gives_no_coefficient(self):
        snaps = [snap_with(3, 47, 67, 112, 121), snap_with(5, 48, 83, 121, 130)]
        t = fe.tooltip_series(snaps, snaps[-1], self.consts())["Judgement of Fury"]
        self.assertNotIn("coef", t)

    def test_disagreement_at_the_same_state_is_flagged(self):
        snaps = [snap_with(3, 47, 67, 112, 121), snap_with(4, 47, 67, 113, 122), snap_with(1, 47, 83, 118, 127)]
        t = fe.tooltip_series(snaps, snaps[-1], self.consts())["Judgement of Fury"]
        self.assertIn("disagree", t["note"])
        self.assertNotIn("coef", t)


class SlopeAndErrors(unittest.TestCase):
    def test_slope_fit(self):
        b, a, se, nx = fe.slope_fit([(0, 1), (1, 3), (2, 5)])
        self.assertAlmostEqual(b, 2)
        self.assertAlmostEqual(a, 1)
        self.assertAlmostEqual(se, 0)
        self.assertIsNone(fe.slope_fit([(1, 1), (1, 2)]))

    def test_rate_se_is_never_zero(self):
        s = fe.rate_se(0, 100, 100)
        self.assertGreater(s, 0)
        p = 2 / 104
        self.assertAlmostEqual(s, 100 * math.sqrt(p * (1 - p) / 104))
        self.assertIsNone(fe.rate_se(0, 0, 1))

    def test_combined_se_takes_the_largest(self):
        lv = {"X": 0.0, "X|x": 0, "X|n": 50}
        self.assertAlmostEqual(fe.combined_se(lv, {"X": 0.0}, "X", 100), fe.rate_se(0, 50, 100))
        self.assertAlmostEqual(fe.combined_se(lv, {"X": 9.0}, "X", 100), 9.0)


# ---------------------------------------------------------------------------
class ItemRecord(unittest.TestCase):
    def item(self, **kw):
        it = dict(name="Test Helm", item_id=1, slot=1, equip_loc="INVTYPE_HEAD", **{"class": "Armor"},
                  subclass="Plate", req_level=45,
                  stats={"ITEM_MOD_STAMINA_SHORT": 10, "ITEM_MOD_HIT_RATING_SHORT": 10, "RESISTANCE0_NAME": 500,
                         "ITEM_MOD_SHADOW_DAMAGE_DONE_SHORT": 5},
                  tooltip=[dict(l="Test Helm"), dict(l="Equip: Improves your chance to hit by 1.0%."),
                           dict(l="Enchanted: +7 Strength"), dict(l="Krol'dok Battlegear (5/5)", c="ffd200"),
                           dict(l="Set: +100 Armor.", c="00ff00"), dict(l="(3) Set: Increased Defense +5.", c="808080"),
                           dict(l="Equip: Chance on block to heal you.")])
        it.update(kw)
        return it

    def test_stats_lines_enchants_and_sets(self):
        rp = {"CR_HIT_MELEE": 10}
        r = fe.item_record(self.item(), CONSTS, rp, 48)
        self.assertEqual(r["stats"]["Stamina"], 10)
        self.assertEqual(r["stats"]["Armor"], 500)
        self.assertEqual(r["stats"]["Hit (1%)"], 1.0)          # the % line, not rating/10 added on top
        self.assertEqual(r["enchant"], {"Strength": 7})
        self.assertEqual(r["set_name"], "Krol'dok Battlegear")
        self.assertEqual([x["active"] for x in r["set_lines"]], [True, False])
        self.assertIn("Equip: Chance on block to heal you.", r["unscored"])
        self.assertNotIn("ITEM_MOD_SHADOW_DAMAGE_DONE_SHORT 5", r["unscored"])   # known, not modelled
        self.assertTrue(r["usable"])

    def test_level_and_proficiency(self):
        self.assertEqual(fe.item_record(self.item(), CONSTS, {}, 44)["why_not"], "requires level 45")
        r = fe.item_record(self.item(subclass="Bows", **{"class": "Weapon"}), CONSTS, {}, 48)
        self.assertFalse(r["usable"])

    def test_unknown_rating_is_not_scored(self):
        it = self.item(stats={"ITEM_MOD_DODGE_RATING_SHORT": 12}, tooltip=[dict(l="Test Helm")])
        r = fe.item_record(it, CONSTS, {}, 48)
        self.assertNotIn("Dodge (1%)", r["stats"])
        self.assertTrue(any("rating conversion unknown" in u for u in r["unscored"]))

    def test_weapon_line(self):
        it = self.item(**{"class": "Weapon"}, subclass="One-Handed Swords", equip_loc="INVTYPE_WEAPON", stats={},
                       tooltip=[dict(l="Sacrificial Sword"), dict(l="25 - 47 Damage", r="Speed 1.90")])
        self.assertEqual(fe.item_record(it, CONSTS, {}, 48)["weapon"], dict(min=25, max=47, speed=1.9))


# ---------------------------------------------------------------------------
class ApOffsets(unittest.TestCase):
    def test_swings_calibrate_a_log_without_snapshots(self):
        w = dict(min=25, max=47, speed=1.9)
        swings = [(634, 36 + 425 / 14 * 1.9 + d) for d in (-10, -5, 0, 5, 10) * 8]
        lps = [dict(log="a.txt", _weapon=w, _swings=swings)]
        r = fe.ap_offsets(lps, {}, CONSTS)["a.txt"]
        self.assertEqual(r["from"], "swings")
        self.assertAlmostEqual(r["used"], 209, places=0)

    def test_snapshots_win_when_present(self):
        lps = [dict(log="a.txt", _weapon=None, _swings=[])]
        r = fe.ap_offsets(lps, {"a.txt": [209, 209]}, CONSTS)["a.txt"]
        self.assertEqual((r["used"], r["from"]), (209, "snapshots"))

    def test_too_few_swings(self):
        lps = [dict(log="a.txt", _weapon=dict(min=1, max=2, speed=2.0), _swings=[(100, 10)] * 3)]
        self.assertIsNone(fe.ap_offsets(lps, {}, CONSTS)["a.txt"]["used"])


# ---------------------------------------------------------------------------
class DiffRows(unittest.TestCase):
    def test_flags(self):
        model = types.SimpleNamespace(CHAR=dict(HP=5000), FIGHT=dict(MOB_LVL=41, N_MOBS=5), TALENTS={},
                                      ASSUMPTIONS=dict(SOF_BASE=20.8, RF="add", GONE=1.0))
        export = {"CHAR": {"recorded": {"HP": fe.V(5334, "snapshot")}},
                  "FIGHT": {"MOB_LVL": fe.V(45, "pulls", se=2.0), "N_MOBS": fe.V(5.5, "pulls", se=1.0)},
                  "TALENTS": {},
                  "ASSUMPTIONS": {"SOF_BASE": fe.V(22.2, "pulls", se=2.08), "RF": fe.V("multiply", "x"),
                                  "NEW_KEY": fe.V(3, "snapshots")}}
        rows = {r[1]: r for r in fe.diff_rows(export, model, CONSTS["export"]["flag_exact_tolerance"])}
        self.assertEqual(rows["HP"][6], "*")            # no se: any change
        self.assertEqual(rows["MOB_LVL"][6], "*")       # 4 > 2
        self.assertEqual(rows["N_MOBS"][6], "")         # 0.5 < 1
        self.assertEqual(rows["SOF_BASE"][6], "")       # 1.4 < 2.08
        self.assertEqual(rows["RF"][6], "*")
        self.assertEqual(rows["GONE"][7], "not filled")
        self.assertEqual(rows["NEW_KEY"][6], "new")


# ---------------------------------------------------------------------------
SV = CONSTS["paths"]["saved_variables"]


@unittest.skipUnless(os.path.exists(SV), "the game's SavedVariables aren't on this machine")
class RealZulFarrak(unittest.TestCase):
    """The whole export on the Zul'Farrak run: pulls from 02:04 to 02:30 on 2026-12-09, snapshot #9."""

    @classmethod
    def setUpClass(cls):
        db = fe.load_sv(SV)
        if 9 not in {s.get("id") for s in fe.snapshots(db)}:
            raise unittest.SkipTest("snapshot #9 is no longer in the SavedVariables")
        cls.tmp = tempfile.TemporaryDirectory()
        out = os.path.join(cls.tmp.name, "x.json")
        buf = io.StringIO()
        old = sys.stdout
        sys.stdout = buf
        try:
            cls.code = fe.main(["--snapshot", "9", "--since", "2026-12-09T02:04", "--until", "2026-12-09T02:30",
                                "--out", out, "--bootstrap", "5"])
        finally:
            sys.stdout = old
        cls.text = buf.getvalue()
        if cls.code == 2 and "none of the selected pulls is in a combat log" in cls.text:
            raise unittest.SkipTest("the Zul'Farrak combat log isn't on this machine")
        with open(out, encoding="utf-8") as f:
            cls.d = json.load(f)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_ran(self):
        self.assertIn(self.code, (0, None))
        self.assertIn("The model file is not edited.", self.text)

    def test_every_value_names_its_source(self):
        for sec in ("FIGHT", "TALENTS", "ASSUMPTIONS"):
            for k, v in self.d[sec].items():
                self.assertIn("source", v, f"{sec}.{k}")
                self.assertIn("value", v, f"{sec}.{k}")
        for which in ("recorded", "buff_independent"):
            for k, v in self.d["CHAR"][which].items():
                self.assertIn("source", v, f"CHAR.{which}.{k}")

    def test_selection(self):
        self.assertEqual(self.d["snapshot"]["id"], 9)
        self.assertEqual(len(self.d["per_pull"]), 18)

    def test_buff_independent_takes_off_group_and_world_buffs(self):
        removed = {b["name"] for b in self.d["buffs"]["removed"]}
        self.assertEqual(removed, {"Power Word: Fortitude", "Divine Spirit", "Warchief's Blessing"})
        self.assertAlmostEqual(self.d["CHAR"]["buff_independent"]["SPEED"]["value"], 1.9, places=2)

    def test_attack_power_calibration(self):
        r = self.d["checks"]["log_attack_power_offset"]["WoWCombatLog-120826_223605.txt"]
        self.assertEqual(r["used"], 209)
        self.assertLess(abs(r["swings"]["offset"] - 209), 3 * r["swings"]["se"] + 2)

    def test_judgement_coefficient_from_level_47_tooltips(self):
        c = self.d["ASSUMPTIONS"]["C_JOF"]
        self.assertEqual(c["source"], "tooltip")
        self.assertAlmostEqual(c["value"], 0.375, places=3)
        self.assertIn("+3.00 for level 48", self.d["ASSUMPTIONS"]["JOF_BASE"]["note"])

    def test_block_value_formula(self):
        bv = self.d["checks"]["block_value"]
        self.assertLessEqual(abs(bv["difference"]), 1)

    def test_not_filled_lists_the_modelling_choices(self):
        for k in ("RF", "LAM", "MANA_LIMITED"):
            self.assertIn(k, self.d["not_filled"])


if __name__ == "__main__":
    unittest.main()
