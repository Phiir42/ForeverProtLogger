"""Tests for pipeline/fpl_export.py.

Unit tests feed made-up records to the exporter's pieces. The last class runs the whole export on the real
SavedVariables and combat log of the Zul'Farrak run (2026-12-09) when they're on this machine, and is skipped
otherwise.
"""
import contextlib
import io
import json
import math
import os
import sys
import tempfile
import types
import unittest

import local_data
import yaml
from unittest.mock import patch


import checkout_paths  # noqa: F401  (the checkout root on the import path)
import log_clock
from pipeline import fpl_buffs
from pipeline import fpl_build
from pipeline import fpl_char
from pipeline import fpl_common
from pipeline import fpl_export
from pipeline import fpl_fits
from pipeline import fpl_items
from pipeline import fpl_logvalues
from pipeline import fpl_sections
from pipeline import fpl_sv
from pipeline import fpl_logs
from pipeline import combat_summary
from model import item_effects
from model import model_modes

setUpModule = log_clock.read_as_local

CONSTS = fpl_common.load_constants()


def tip(*lines):
    return [dict(l=x) for x in lines]


def aura(sid, name, text, mine=False, rank=None, source="party1"):
    return dict(spell_id=sid, name=name, rank=rank, filter="HELPFUL", mine=mine, source=source,
                tooltip=tip(name, text))


# ---------------------------------------------------------------------------
class LoadSV(unittest.TestCase):
    def test_the_rotation_table_may_come_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ForeverProtLogger.lua")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write('\nFPLRotationDB = {\n["pulls"] = {\n},\n}\nForeverProtLoggerDB = '
                         '{\n["schema_version"] = 3,\n}\n')
            self.assertEqual(fpl_sv.load_sv(path), {"schema_version": 3})


class ParseEffects(unittest.TestCase):
    def test_flat_stats(self):
        self.assertEqual(fpl_buffs.parse_effects("Increases Stamina by 42."), {"sta": 42})
        self.assertEqual(fpl_buffs.parse_effects("Increases armor by 180."), {"armor": 180})
        self.assertEqual(fpl_buffs.parse_effects("Spell damage increased by up to 16."), {"sp": 16})
        self.assertEqual(fpl_buffs.parse_effects("Restores 10 mana every 5 sec."), {"mp5": 10})
        rallying = ("Increases critical chance of all spells and attacks by 10%, increases Attack Power by 140, and "
                    "increases spell damage and healing by up to 80. No effect while in a raid instance.")
        self.assertEqual(fpl_buffs.parse_effects(rallying), {"crit_pct": 10, "ap": 140, "sp": 80})
        self.assertEqual(fpl_buffs.unread_numbers(rallying), [])

    def test_percent_stats_are_multipliers_not_flat(self):
        self.assertEqual(fpl_buffs.parse_effects("Increases stats by 10%."), {"stat_mult": 1.1})
        self.assertEqual(fpl_buffs.parse_effects("All stats increased by 8%."), {"stat_mult": 1.08})
        # a percentage is never read as a flat value
        self.assertEqual(fpl_buffs.parse_effects("Increases Stamina by 10%."), {})

    def test_mana_ticks(self):
        self.assertEqual(fpl_buffs.parse_effects("Gain 6 mana every 2 seconds."), {"mana_per_s": 3.0})

    def test_haste(self):
        self.assertEqual(fpl_buffs.parse_effects("Grants 15% haste and 10 mana regen every "
                                                 "5 seconds.")["haste_pct"], 15)


class CampParts(unittest.TestCase):
    TEXT = ("Gained the following from your camp:\\nMana Well: Restores 29 mana every 5 sec.\\n"
            "Fish Bowl: All stats increased by 8%.\\nFirst Aid Kit: Increases Stamina by 20.")

    def test_split(self):
        parts = fpl_buffs.camp_parts(self.TEXT)
        self.assertEqual([p[0] for p in parts], ["Mana Well", "Fish Bowl", "First Aid Kit"])

    def test_classify_reads_camp_values_from_the_tooltip(self):
        snap = dict(auras=[aura(1229741, "Camp Benefits", self.TEXT, source="player")])
        (rec,) = fpl_buffs.classify_auras(snap, CONSTS, {})
        self.assertEqual(rec["kind"], "camp")
        self.assertEqual(rec["effects"], {"mp5": 29, "stat_mult": 1.08, "sta": 20})

    def test_unknown_camp_part_stops(self):
        snap = dict(auras=[aura(1229741, "Camp Benefits",
                                "Gained the following:\\nRubber Duck: Increases Spirit by 3.")])
        with self.assertRaises(fpl_buffs.UnknownBuffs) as cm:
            fpl_buffs.classify_auras(snap, CONSTS, {})
        self.assertIn("Rubber Duck", str(cm.exception))


class EnchantRead(unittest.TestCase):
    def test_a_part_the_export_cant_value_is_not_fully_read(self):
        self.assertTrue(fpl_items.enchant_fully_read("Enchanted: +7 Stamina"))
        self.assertTrue(fpl_items.enchant_fully_read("Enchanted: +5 Spell Power and +32 Armor"))
        self.assertFalse(fpl_items.enchant_fully_read("Enchanted: +5 Stamina and Minor Speed Increase"))
        self.assertFalse(fpl_items.enchant_fully_read("Enchanted: Minor Speed Increase"))


class ClassifyAuras(unittest.TestCase):
    def test_water_walking_does_not_block_the_export_or_change_stats(self):
        text = "Allows walking over water and water-like surfaces."
        snap = dict(auras=[aura(11319, "Water Walking", text, mine=True, source="player")])
        record, = fpl_buffs.classify_auras(snap, CONSTS, {})
        self.assertEqual((record["kind"], record["effects"]), ("none", {}))
        with self.assertRaises(fpl_buffs.UnknownBuffs):
            fpl_buffs.classify_auras(dict(auras=[aura(990001, "Water Walking", text)]), CONSTS, {})

    def test_the_prep_lists_consumables_export_as_consumables(self):
        snap = dict(auras=[aura(1310077, "Holy Power", "Increases Holy spell damage by up to 40."),
                           aura(17539, "Greater Arcane Elixir", "Increases spell damage by up to 35."),
                           aura(1249520, "Well Fed", "Spell damage increased by up to 28.")])
        recs = fpl_buffs.classify_auras(snap, CONSTS, {})
        self.assertEqual([(r["kind"], r["effects"]) for r in recs],
                         [("consumable", {"sp": 40}), ("consumable", {"sp": 35}), ("consumable", {"sp": 28})])

    def test_the_consumables_files_buffs_export_as_consumables(self):
        # the table's number stands when the buff's text names no stat the export reads, and the text's wins when
        # it does
        snap = dict(auras=[aura(11348, "Greater Armor", "Armor increased by 450."),
                           aura(8101, "Stamina", "Stamina increased by 13."),
                           aura(1250931, "Greater Fortitude", "A drink for the stout of heart.")])
        recs = fpl_buffs.classify_auras(snap, CONSTS, {})
        self.assertEqual([(r["kind"], r["effects"]) for r in recs],
                         [("consumable", {"armor": 450}), ("consumable", {"sta": 13}), ("consumable", {"hp": 400})])

    def test_every_consumable_with_a_buff_is_in_the_table_but_the_melee_crit_elixirs(self):
        with open(os.path.join(fpl_common.REPO, "config", "consumables.yaml"), encoding="utf-8") as fh:
            entries = yaml.safe_load(fh)["consumables"]
        missing = sorted(e["name"] for e in entries if e.get("buff") and e["buff"] not in CONSTS["buffs"])
        self.assertEqual(missing, ["Elixir of the Grizzly", "Elixir of the Mongoose"])
        # constants.yaml's own row for a spell ID is the one kept
        self.assertEqual(CONSTS["buffs"][8095]["name"], "Armor")
        self.assertEqual(fpl_common.consumable_buffs(os.path.join(fpl_common.REPO, "config", "no-such-file.yaml")), {})

    def test_any_foods_well_fed_is_read_from_its_text(self):
        snap = dict(auras=[aura(990001, "Well Fed", "Stamina and Spirit increased by 12.")])
        recs = fpl_buffs.classify_auras(snap, CONSTS, {})
        self.assertEqual([(r["kind"], r["effects"], r["value_source"]) for r in recs],
                         [("consumable", {"sta": 12, "spi": 12}, "tooltip")])
        for text in ("You feel well fed.", "Stamina increased by 12 and gills by 3."):
            with self.assertRaises(fpl_buffs.UnknownBuffs):
                fpl_buffs.classify_auras(dict(auras=[aura(990001, "Well Fed", text)]), CONSTS, {})

    def test_the_level_52_buffs_are_known(self):
        snap = dict(auras=[aura(1326168, "Dark Inspiration", "Spirit increased by 15%."),
                           aura(1318002, "Stolen Power", "In a Forest or Grassland area, damage and healing done by "
                                "magical spells and effects increased by an additional 16."),
                           aura(1297774, "Magical Awareness", "Allows the acquisition of Motes of Unstable Magic.",
                                mine=True),
                           aura(1309410, "Night Watchman's Torch", "Holding the Night Watchman's Torch. This effect "
                                "will end if you enter combat.", mine=True)])
        recs = fpl_buffs.classify_auras(snap, CONSTS, {})
        self.assertEqual([(r["kind"], r["effects"]) for r in recs],
                         [("group", {"spi_pct": 15}), ("world", {}), ("none", {}), ("none", {})])

    def test_a_hunters_trueshot_aura_does_not_block_the_export_or_change_stats(self):
        # A hunter's higher rank has another spell ID, so the name is what counts.
        for spell in (19506, 990002):
            snap = dict(auras=[aura(spell, "Trueshot Aura", "Ranged Attack Power increased by 45.", rank="Rank 3",
                                    source="party4")])
            record, = fpl_buffs.classify_auras(snap, CONSTS, {})
            self.assertEqual((record["kind"], record["effects"]), ("none", {}))

    def test_your_own_procs_and_harmless_party_buffs_do_not_block_the_export(self):
        # Mark of the Chosen's proc was up in four saved snapshots; the model adds its average, so the sheet loses it.
        snap = dict(auras=[aura(21970, "Mark of the Chosen", "All stats increased by 21.", mine=True),
                           aura(1328551, "Shieldsworn", "Able to Block spells.", mine=True),
                           aura(12766, "Cloud of Chained Essence", "", mine=True),
                           aura(9756, "Thorns", "Causes 18 Nature damage to attackers.", rank="Rank 5"),
                           aura(26157, "Winter Wondervolt", "")])
        recs = fpl_buffs.classify_auras(snap, CONSTS, {})
        self.assertEqual([(r["kind"], r["effects"]) for r in recs],
                         [("proc", {"all_stats": 21})] + [("none", {})] * 4)
        self.assertIn("proc", fpl_char.REMOVED_KINDS)

    def test_a_percent_of_one_stat_is_read_apart_from_points(self):
        self.assertEqual(fpl_buffs.parse_effects("Spirit increased by 15%."), {"spi_pct": 15})
        self.assertEqual(fpl_buffs.parse_effects("Spirit increased by 15."), {"spi": 15})

    def test_unknown_buff_stops_and_lists_it(self):
        snap = dict(auras=[aura(999999, "Mystery Buff", "Increases Strength by 12.")])
        with self.assertRaises(fpl_buffs.UnknownBuffs) as cm:
            fpl_buffs.classify_auras(snap, CONSTS, {})
        msg = str(cm.exception)
        self.assertIn("999999", msg)
        self.assertIn("Mystery Buff", msg)
        self.assertIn("'str': 12", msg)

    def test_unknown_rank_of_a_known_buff_names_the_ranks_on_file(self):
        snap = dict(auras=[aura(999998, "Power Word: Fortitude", "Increases Stamina by 8.", rank="Rank 9")])
        with self.assertRaises(fpl_buffs.UnknownBuffs) as cm:
            fpl_buffs.classify_auras(snap, CONSTS, {})
        self.assertIn("this rank isn't in the table", str(cm.exception))

    def test_tooltip_value_wins_over_the_table(self):
        snap = dict(auras=[aura(2791, "Power Word: Fortitude", "Increases Stamina by 43.", rank="Rank 4")])
        (rec,) = fpl_buffs.classify_auras(snap, CONSTS, {})
        self.assertEqual(rec["effects"]["sta"], 43)
        self.assertEqual(rec["value_source"], "tooltip")
        self.assertTrue(rec["notes"])

    def test_a_stacking_set_proc_counts_each_stack_and_comes_off(self):
        a = aura(1324308, "Ogre Dominance", "")
        a["stacks"] = 3
        (rec,) = fpl_buffs.classify_auras(dict(auras=[a]), CONSTS, {})
        self.assertEqual((rec["kind"], rec["effects"]), ("proc", {"sta": 3}))
        self.assertIn("proc", fpl_char.REMOVED_KINDS)

    def test_ogre_dominance_tooltip_already_counts_all_stacks(self):
        a = aura(1324308, "Ogre Dominance", "Stamina increased by 16.")
        a["stacks"] = 16
        (rec,) = fpl_buffs.classify_auras(dict(auras=[a]), CONSTS, {})
        self.assertEqual(rec["effects"], {"sta": 16})
        self.assertEqual(rec["value_source"], "tooltip")
        self.assertEqual(rec["notes"], ["16 stacks"])

    def test_your_own_resistance_aura_is_kept_with_its_points(self):
        for text in ("Increases Fire resistance by 30.",
                     "Gives 30 additional Fire resistance to all party members within 30 yards."):
            snap = dict(auras=[aura(19891, "Fire Resistance Aura", text, mine=True)])
            (rec,) = fpl_buffs.classify_auras(snap, CONSTS, {})
            self.assertEqual((rec["kind"], rec["effects"]), ("self", {"resist_fire": 30}), text)

    def test_class_buff_kind_follows_the_caster(self):
        mine = fpl_buffs.classify_auras(dict(auras=[aura(20217, "Blessing of Kings",
            "Increases stats by 10%.", mine=True)]),
                                 CONSTS, {})
        theirs = fpl_buffs.classify_auras(dict(auras=[aura(20217, "Blessing of Kings", "Increases stats by 10%.")]),
                                          CONSTS, {})
        self.assertEqual(mine[0]["kind"], "self")
        self.assertEqual(theirs[0]["kind"], "group")

    def test_harmful_auras_are_ignored(self):
        a = aura(999999, "Some Debuff", "Decreases armor by 100.")
        a["filter"] = "HARMFUL"
        self.assertEqual(fpl_buffs.classify_auras(dict(auras=[a]), CONSTS, {}), [])


# ---------------------------------------------------------------------------
def char(**kw):
    base = dict(LEVEL=48, HP=5334, ARMOR=4495, DEF=267, AP=424, SP=67, DODGE=5.951, PARRY=7.011, BLOCK=6.08, STR=150,
                HIT=4.5, CRIT=10.67, EXP=0.0, W_MIN=82.54, W_MAX=104.5, SPEED=1.652, INT=74, SPI=115, MANA=2033, MP5=10)
    base.update(kw)
    return {k: fpl_common.V(v, "snapshot") for k, v in base.items()}


def buff(name, kind, **eff):
    return dict(spell_id=0, name=name, kind=kind, effects=eff, notes=[], parts=[])


class BuffIndependent(unittest.TestCase):
    def test_inspiration_uses_consistent_nearby_armor_before_flat_adjustments(self):
        snap = dict(id=7, complete=True, time=100, header=dict(guid="p", level=48),
                    stats=dict(UnitStat=[[100, 100], [64, 64]], UnitArmor=[334, 5660]),
                    equipped=[dict(slot=5, link="coat")], talents=dict(nodes=[dict(node_id=3, rank=1)]))
        inspiration = dict(buff("Inspiration", "group", armor_pct=25), spell_id=14893)
        effects = [inspiration]
        other = dict(snap, id=8, time=110, stats=dict(snap["stats"], UnitArmor=[301, 4548]),
                     auras=[aura(10300, "Retribution Aura", "", mine=True)])
        def reference(*rows):
            return fpl_char.inspiration_reference(snap, rows, effects, CONSTS, {})

        self.assertEqual(reference(other, dict(other, time=80, id=6)), (8, 4548))
        for change in (dict(time=4000), dict(complete=False), dict(auras=[]),
                       dict(header=dict(guid="other", level=48)),
                       dict(equipped=[dict(slot=5, link="new")]),
                       dict(talents=dict(nodes=[dict(node_id=3, rank=2)])),
                       dict(stats=dict(other["stats"], UnitStat=[[100, 100], [66, 66]])),
                       dict(auras=[aura(14893, "Inspiration", "Increases armor by 25%.")])):
            self.assertIsNone(reference(dict(other, **change)))
        self.assertIsNone(reference(other, dict(other, id=6, stats=dict(other["stats"], UnitArmor=[301, 4530]))))
        def export(ref):
            return fpl_char.buff_independent(char(ARMOR=5660), effects, CONSTS, {}, self.items,
                                       dict(min=25, max=47, speed=1.9), armor_reference=ref)[0]["ARMOR"]

        self.assertEqual(export(reference(other))["value"], 4548)
        self.assertIn("snapshot #8", export(reference(other))["note"])
        self.assertEqual(export((8, 4200))["value"], 4528)
        self.assertEqual(export(None)["value"], 4528)
        effects.append(buff("Armor", "group", armor=100))
        self.assertIsNone(reference(other))
        self.assertEqual(export((8, 4548))["value"], 4448)

    def test_holy_sheet_uses_the_holy_school_and_loses_only_intellect_and_shared_crit_buffs(self):
        st = {"GetSpellCritChance": {2: 11.75, 3: 99.0}, "GetCritChance": 8.5}
        self.assertEqual(fpl_char.char_recorded({"stats": st}, [])["HOLY_CRIT"]["value"], 11.75)
        self.assertIsNone(fpl_char.char_recorded({"stats": {"GetSpellCritChance": {3: 99}}}, [])["HOLY_CRIT"]["value"])
        c, *_ = self.run_bi([buff("Group", "group", int=10, agi=20, crit_pct=1)], HOLY_CRIT=11.75)
        self.assertAlmostEqual(c["HOLY_CRIT"]["value"], 10.75 - 10 / CONSTS["conversions"]["INT_PER_SPELL_CRIT"],
                               places=3)

    def setUp(self):
        self.items = dict(unit_stat=dict(str=150, agi=64, sta=277, int=74, spi=115), equipped=[], sets=[])

    def run_bi(self, auras, **kw):
        return fpl_char.buff_independent(char(**kw), auras, CONSTS, {}, self.items, dict(min=25, max=47, speed=1.9))

    def test_group_stamina_under_own_kings(self):
        auras = [buff("Power Word: Fortitude", "group", sta=42), buff("Blessing of Kings", "self", stat_mult=1.1)]
        c, removed, kept, sp, info = self.run_bi(auras)
        hp_sta = CONSTS["conversions"]["HP_PER_STA"]
        self.assertAlmostEqual(c["HP"]["value"], 5334 - 42 * 1.1 * hp_sta, places=2)
        self.assertEqual(c["HP"]["source"], "snapshot-minus-buffs")
        self.assertEqual([b["name"] for b in removed], ["Power Word: Fortitude"])
        self.assertEqual(c["STR"]["value"], 150)            # untouched

    def test_a_percent_spirit_buff_is_divided_out_with_kings_kept(self):
        auras = [buff("Dark Inspiration", "group", spi_pct=15), buff("Blessing of Kings", "self", stat_mult=1.1)]
        c, removed, kept, sp, info = self.run_bi(auras, SPI=115)
        self.assertAlmostEqual(c["SPI"]["value"], 115 / 1.15, places=2)
        self.assertEqual(c["STR"]["value"], 150)            # only Spirit changes
        self.assertEqual(info["stat_mult_now"], 1.1)

    def test_resistance_buffs_come_off_their_school(self):
        auras = [buff("Shadow Protection", "group", resist_shadow=60), buff("Mark of the Wild", "group", resist=20)]
        c, *_ = self.run_bi(auras, RES_SHADOW=87, RES_FIRE=27)
        self.assertEqual((c["RES_SHADOW"]["value"], c["RES_FIRE"]["value"]), (7, 7))

    def test_a_percent_armor_buff_is_divided_out(self):
        c, *_ = self.run_bi([buff("Sayge's Dark Fortune of Armor", "world", armor_pct=10)], ARMOR=3300)
        self.assertAlmostEqual(c["ARMOR"]["value"], 3000, places=2)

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

    def test_another_paladins_kings_counts_as_your_own(self):
        theirs = self.run_bi([buff("Blessing of Kings", "group", stat_mult=1.1)], STR=165)
        mine = self.run_bi([buff("Blessing of Kings", "self", stat_mult=1.1)], STR=165)
        self.assertEqual(theirs[0]["STR"]["value"], mine[0]["STR"]["value"])
        self.assertEqual(theirs[1], [])
        self.assertIn("another paladin", theirs[4]["kings"])
        self.assertIsNone(mine[4]["kings"])

    def test_unexplained_spell_power_is_left_out(self):
        self.items["equipped"] = [dict(stats={"Spell power": 50})]
        c, removed, kept, sp, info = self.run_bi([], SP=67)
        self.assertEqual(sp["unexplained"], 17.0)
        self.assertEqual(c["SP"]["value"], 50)

    def test_an_enchants_spell_power_counts_with_the_item(self):
        self.items["equipped"] = [dict(stats={"Spell power": 50}, enchant={"Spell power": 5, "Armor": 32})]
        c, removed, kept, sp, info = self.run_bi([], SP=55)
        self.assertEqual(sp["unexplained"], 0.0)
        self.assertEqual(c["SP"]["value"], 55)


# ---------------------------------------------------------------------------
JOF = dict(spell="Seal of Fury", pattern=r"inflicts (\d+) to (\d+) Holy damage", combine="mean")


def snap_with(sid, level, sp, lo, hi, talents=()):
    return dict(id=sid, complete=True, stats=dict(GetSpellBonusDamage=[0, sp]), header=dict(level=level),
                talents=dict(nodes=[dict(name=n, rank=r) for n, r in talents]),
                spellbook=dict(spells=[dict(name="Seal of Fury", rank="Rank 5",
                                            tooltip=tip("Seal of Fury",
                                                f"Judgement inflicts {lo} to {hi} Holy damage."))]))


class TooltipSeries(unittest.TestCase):
    def consts(self):
        return dict(abilities={"Judgement of Fury": dict(base="JOF_BASE", coef="C_JOF", tooltip=JOF)})

    def test_value_and_rounding(self):
        v, sd, other = fpl_fits.tooltip_value(dict(tooltip=tip("Judgement inflicts 118 to 127 Holy damage.")), JOF)
        self.assertEqual(v, 122.5)
        self.assertAlmostEqual(sd, math.sqrt(2 / 12) / 2)
        self.assertIsNone(other)

    def test_slope_within_a_level_and_base_by_level(self):
        snaps = [snap_with(1, 47, 83, 118, 127), snap_with(3, 47, 67, 112, 121), snap_with(5, 48, 67, 115, 124)]
        t = fpl_fits.tooltip_series(snaps, snaps[-1], self.consts())["Judgement of Fury"]
        self.assertAlmostEqual(t["coef"], 6 / 16)
        self.assertAlmostEqual(t["base0_by_level"][47], 116.5 - 6 / 16 * 67)
        self.assertAlmostEqual(t["base0_by_level"][48], 119.5 - 6 / 16 * 67)
        self.assertAlmostEqual(t["base0"], t["base0_by_level"][48])
        self.assertAlmostEqual(fpl_fits.tooltip_level_shift(t, 47), 3.0)
        self.assertIsNone(fpl_fits.tooltip_level_shift(t, 48))
        self.assertIsNone(fpl_fits.tooltip_level_shift(t, 45))

    def test_one_spell_power_per_level_gives_no_coefficient(self):
        snaps = [snap_with(3, 47, 67, 112, 121), snap_with(5, 48, 83, 121, 130)]
        t = fpl_fits.tooltip_series(snaps, snaps[-1], self.consts())["Judgement of Fury"]
        self.assertNotIn("coef", t)

    def test_disagreement_at_the_same_state_is_flagged(self):
        snaps = [snap_with(3, 47, 67, 112, 121), snap_with(4, 47, 67, 113, 122), snap_with(1, 47, 83, 118, 127)]
        t = fpl_fits.tooltip_series(snaps, snaps[-1], self.consts())["Judgement of Fury"]
        self.assertIn("disagree", t["note"])
        self.assertNotIn("coef", t)


    def test_a_tooltip_from_another_spell_power_is_left_out(self):
        snaps = [snap_with(1, 47, 83, 118, 127), snap_with(3, 47, 67, 112, 121), snap_with(4, 47, 67, 118, 127),
                 snap_with(5, 48, 67, 115, 124)]
        snaps[2]["spellbook"]["spells"][0]["tooltip_inferred"] = True       # read at 83, filled into #4 at 67
        t = fpl_fits.tooltip_series(snaps, snaps[-1], self.consts())["Judgement of Fury"]
        self.assertNotIn("note", t)
        self.assertAlmostEqual(t["coef"], 6 / 16)
        snaps[-1]["spellbook"]["spells"][0]["tooltip_inferred"] = True
        self.assertNotIn("Judgement of Fury", fpl_fits.tooltip_series(snaps, snaps[-1], self.consts()))


class SlopeAndErrors(unittest.TestCase):
    def test_slope_fit(self):
        b, a, se, nx = fpl_fits.slope_fit([(0, 1), (1, 3), (2, 5)])
        self.assertAlmostEqual(b, 2)
        self.assertAlmostEqual(a, 1)
        self.assertAlmostEqual(se, 0)
        self.assertIsNone(fpl_fits.slope_fit([(1, 1), (1, 2)]))

    def test_conflicting_hp_anchor_does_not_change_hp_or_filter_other_fits(self):
        rows = [(200, 3600, 75), (230, 4050, 85), (250, 4350, 80), (250, 4650, 90)]
        snaps = [
            dict(id=i, complete=True, header={"level": 48},
                 stats={"UnitStat": {3: [sta, sta], 4: [intel, intel]},
                        "UnitHealthMax": hp, "UnitPowerMax": 600 + 15 * intel})
            for i, (sta, hp, intel) in enumerate(rows, 1)
        ]
        converted = fpl_fits.measure_conversions(snaps, snaps[-1], CONSTS, {})
        hp, mana = (converted[k] for k in ("HP_PER_STA", "MANA_PER_INT"))
        self.assertEqual((hp["value"], hp["source"], hp["n"]), (15, "snapshots:n=2", 2))
        self.assertIn("health changed with Stamina unchanged between #3 and #4 (+300), so the changes in and next to "
                      "that span are left out", hp["note"])
        self.assertEqual((mana["value"], mana["source"], mana["n"]), (15, "snapshots:n=4", 4))
        too_few = fpl_fits.measure_conversions(snaps[1:], snaps[-1], CONSTS, {})
        hp = too_few["HP_PER_STA"]                     # its only change is next to the step: constants.yaml, and why
        self.assertEqual((hp["value"], hp["source"]), (CONSTS["conversions"]["HP_PER_STA"], "constants.yaml"))
        self.assertEqual(hp["note"], "not measured from the snapshots at level 48: health changed with Stamina "
                                     "unchanged between #3 and #4 (+300), and every change between consecutive "
                                     "snapshots is in or next to that span")
        self.assertEqual(too_few["MANA_PER_INT"]["source"], "snapshots:n=3")

    def test_a_return_to_an_earlier_value_with_a_different_result_is_a_step(self):
        # check of a1b4ac8..be14061, export-snapshots-1: #3 has 300 health more than #1 at the same Stamina (an unread
        # aura, say); the change from #2 to #3 would give 10 health per Stamina
        rows = [(249, 4344), (279, 4794), (249, 4644), (279, 5094), (300, 5409)]
        snaps = [dict(id=i, complete=True, header={"level": 48},
                      stats={"UnitStat": {3: [sta, sta]}, "UnitHealthMax": hp})
                 for i, (sta, hp) in enumerate(rows, 1)]
        hp = fpl_fits.measure_conversions(snaps, snaps[-1], CONSTS, {})["HP_PER_STA"]
        self.assertEqual((hp["value"], hp["source"], hp["n"]), (15, "snapshots:n=2", 2))
        self.assertIn("health at #3 is +300 from #1's at the same Stamina, so the changes in and next to that span are "
                      "left out", hp["note"])
        hp = fpl_fits.measure_conversions(snaps[:3], snaps[2], CONSTS, {})["HP_PER_STA"]
        self.assertEqual((hp["value"], hp["source"]), (15, "constants.yaml"))
        self.assertIn("every change between consecutive snapshots is in or next to that span", hp["note"])

    def test_a_repeated_state_keeps_its_place_in_the_changes(self):
        # check of a1b4ac8..be14061, export-snapshots-1: the addon stores a snapshot whose hash equals an older one's;
        # dropped, #3 would leave #2 -> #4 looking like a change with the crit step in it
        rows = [(66, 10.6712, "a"), (60, 10.2920, "b"), (66, 10.6712, "a"), (66, 10.8312, "c")]
        snaps = [dict(id=i, hash=h, complete=True, header={"level": 48},
                      stats={"UnitStat": {2: [agi, agi]}, "GetCritChance": crit})
                 for i, (agi, crit, h) in enumerate(rows, 1)]
        crit = fpl_fits.measure_conversions(snaps, snaps[-1], CONSTS, {})["AGI_PER_CRIT"]
        self.assertAlmostEqual(crit["value"], 15.823, places=3)
        self.assertIn("between #3 and #4 (+0.16)", crit["note"])

    def test_steps_next_to_every_change_are_named_in_the_fallback(self):
        # check of a1b4ac8..be14061, export-snapshots-5: Kings comes off, then a skill-up at Agility 60
        rows = [(66, 10.6712), (60, 10.2920), (60, 10.4520)]
        snaps = [dict(id=i, complete=True, header={"level": 48},
                      stats={"UnitStat": {2: [agi, agi]}, "GetCritChance": crit})
                 for i, (agi, crit) in enumerate(rows, 1)]
        crit = fpl_fits.measure_conversions(snaps, snaps[-1], CONSTS, {})["AGI_PER_CRIT"]
        self.assertEqual((crit["value"], crit["source"]), (15.8, "constants.yaml"))
        self.assertIn("melee crit changed with Agility unchanged between #2 and #3 (+0.16)", crit["note"])

    @staticmethod
    def crit_snaps(level, rows):
        return [dict(id=i, complete=True, header={"level": level},
                     stats={"UnitStat": {2: [agi, agi]}, "GetCritChance": crit})
                for i, (agi, crit) in enumerate(rows, 1)]

    def test_agility_per_crit_follows_the_level_until_it_is_measured(self):
        # At level 55 the export kept Classic's level 60 value of 20, so Agility's crit counted a tenth too little.
        for level, expected in ((55, 18.005), (60, 19.58)):
            snaps = self.crit_snaps(level, [(71, 11.0)])
            crit = fpl_fits.measure_conversions(snaps, snaps[-1], CONSTS, {})["AGI_PER_CRIT"]
            self.assertAlmostEqual(crit["value"], expected, places=2)
            self.assertEqual(crit["source"], "constants.yaml")

    def test_a_fit_that_holds_a_trinkets_crit_gives_way_to_the_levels_value(self):
        # A trinket with 0.5% crit goes on with 28 Agility: the change reads as 13.6 Agility per 1%.
        snaps = self.crit_snaps(55, [(71, 11.0), (99, 11.0 + 28 / 18.0 + 0.5)])
        crit = fpl_fits.measure_conversions(snaps, snaps[-1], CONSTS, {})["AGI_PER_CRIT"]
        self.assertAlmostEqual(crit["value"], 18.005, places=2)
        self.assertIn("the snapshots gave 13.6", crit["note"])
        clean = self.crit_snaps(55, [(71, 11.0), (99, 11.0 + 28 / 18.2)])
        crit = fpl_fits.measure_conversions(clean, clean[-1], CONSTS, {})["AGI_PER_CRIT"]
        self.assertAlmostEqual(crit["value"], 18.2, places=2)

    def test_a_snapshot_whose_auras_werent_read_stays_out_of_the_fits(self):
        # Forever client, 9 Dec: #12 listed no aura while Warchief's Blessing was in its stats (300 health, the haste
        # in its attack speed). With #6 alone it gave 5 health per Stamina; with #11, which listed the blessing, it
        # looked like a step of 300 health (check of a1b4ac8..be14061)
        sword = dict(slot=16, name="Sword", item_id=1, equip_loc="INVTYPE_WEAPON", **{"class": "Weapon"},
                     subclass="One-Handed Swords", req_level=40, stats={},
                     tooltip=[dict(l="Sword"), dict(l="25 - 47 Damage", r="Speed 1.90")])

        def snap(i, sta, hp, auras, speed):
            return dict(id=i, time=i, complete=True, header={"level": 48}, auras=auras, equipped=[sword],
                        stats={"UnitStat": {3: [sta, sta]}, "UnitHealthMax": hp, "UnitAttackSpeed": speed})
        ret = [dict(spell_id=7294, name="Retribution Aura", mine=True)]
        wb = [dict(spell_id=16609, name="Warchief's Blessing")]
        six, eleven, twelve = (snap(6, 279, 4794, ret, 1.9), snap(11, 249, 4644, wb, 1.652),
                               snap(12, 249, 4644, [], 1.652))
        hp = fpl_fits.measure_conversions([six, twelve], twelve, CONSTS, {})["HP_PER_STA"]
        self.assertEqual((hp["value"], hp["source"]), (CONSTS["conversions"]["HP_PER_STA"], "constants.yaml"))
        self.assertEqual(hp["note"], "not measured from the snapshots at level 48 (it needs two with different "
                                     "values); #12 is left out: it lists no aura while its stats show buffs")
        hp = fpl_fits.measure_conversions([six, eleven, twelve], twelve, CONSTS, {})["HP_PER_STA"]
        self.assertEqual((hp["value"], hp["source"], hp["n"]), (15, "snapshots:n=2", 2))
        self.assertTrue(hp["note"].endswith("; #12 is left out: it lists no aura while its stats show buffs"))
        self.assertNotIn("unchanged between", hp["note"])

    SWORD = dict(slot=16, name="Sword", item_id=1, equip_loc="INVTYPE_WEAPON", **{"class": "Weapon"},
                 subclass="One-Handed Swords", req_level=40, stats={},
                 tooltip=[dict(l="Sword"), dict(l="25 - 47 Damage", r="Speed 1.90")])
    LEFT_OUT = "#12 is left out: it lists no aura while its stats show buffs"

    def test_spirit_regeneration_names_the_snapshot_it_leaves_out(self):
        # check of a1b4ac8..be14061 (b7f8754): with #12 left out only one Spirit value was left, and both values fell
        # back with the note for a conversion nothing was known about
        def snap(i, spi, regen, auras, speed):
            return dict(id=i, time=i, complete=True, header={"level": 48}, auras=auras, equipped=[self.SWORD],
                        stats={"UnitStat": {5: [spi, spi]}, "GetManaRegen": [regen, 0], "UnitAttackSpeed": speed})
        ret = [dict(spell_id=7294, name="Retribution Aura", mine=True)]
        nine, ten, twelve = snap(9, 100, 18.75, ret, 1.9), snap(10, 120, 21.25, ret, 1.9), snap(12, 90, 17, [], 1.652)
        out = fpl_fits.measure_conversions([nine, twelve], twelve, CONSTS, {})
        for k in ("SPI_REGEN", "REGEN_BASE"):
            self.assertEqual((out[k]["value"], out[k]["source"]), (CONSTS["conversions"][k], "constants.yaml"))
            self.assertEqual(out[k]["note"], "not measured from the snapshots at level 48 (it needs two with "
                                             "different values); " + self.LEFT_OUT)
        out = fpl_fits.measure_conversions([nine, ten, twelve], twelve, CONSTS, {})
        self.assertEqual((out["SPI_REGEN"]["value"], out["REGEN_BASE"]["value"]), (0.125, 6.25))
        for k in ("SPI_REGEN", "REGEN_BASE"):
            self.assertTrue(out[k]["note"].endswith("; " + self.LEFT_OUT), out[k]["note"])

    def test_one_stat_value_needs_a_second_before_its_steps(self):
        # check of a1b4ac8..be14061 (59beaf4): the step was given as the reason when the stat never changed
        snaps = [dict(id=i, complete=True, header={"level": 48},
                      stats={"UnitStat": {2: [66, 66]}, "GetCritChance": crit})
                 for i, crit in enumerate((10.6712, 10.8312), 1)]
        crit = fpl_fits.measure_conversions(snaps, snaps[-1], CONSTS, {})["AGI_PER_CRIT"]
        self.assertEqual((crit["value"], crit["source"]), (15.8, "constants.yaml"))
        self.assertEqual(crit["note"], "the value for level 48; not measured from the snapshots at level 48 (it needs two with different "
                                       "values); melee crit changed with Agility unchanged between #1 and #2 (+0.16)")

    def test_a_snapshot_with_an_unknown_buff_is_named(self):
        # check of a1b4ac8..be14061 (59beaf4): a snapshot left out for a buff constants.yaml doesn't have went unnamed
        rows = [(60, 10.292, []), (66, 10.6712, [dict(spell_id=999999, name="Unknown Buff")]),
                (63, 10.4816, []), (66, 10.6712, [])]
        snaps = [dict(id=i, complete=True, header={"level": 48}, auras=auras,
                      stats={"UnitStat": {2: [agi, agi]}, "GetCritChance": crit})
                 for i, (agi, crit, auras) in enumerate(rows, 1)]
        crit = fpl_fits.measure_conversions(snaps, snaps[-1], CONSTS, {})["AGI_PER_CRIT"]
        self.assertEqual(crit["source"], "snapshots:n=3")
        self.assertTrue(crit["note"].endswith("; #2 is left out: it lists a buff that constants.yaml doesn't have"))

    def test_secret_ratings_of_other_snapshots_dont_stop_the_fits(self):
        # check of a1b4ac8..be14061 (b7f8754): the unread-aura check reads other snapshots' ratings and recorded
        # stats, and the addon stores a rating it can't read as "<secret>"
        secret = [dict(name="CR_HIT_MELEE", rating="<secret>", bonus="<secret>")]
        rp, src = fpl_items.ratings_table(dict(stats={"ratings": secret}), CONSTS)
        self.assertNotEqual(src.get("CR_HIT_MELEE"), "snapshot")
        hit = fpl_char.char_recorded(dict(stats={"ratings": secret}), [])["HIT"]
        self.assertIsNone(hit["value"])
        self.assertIn("'<secret>'", hit["note"])

        def snap(i, sta, hp, auras, speed, ratings=()):
            return dict(id=i, time=i, complete=True, header={"level": 48}, auras=auras, equipped=[self.SWORD],
                        stats={"UnitStat": {3: [sta, sta]}, "UnitHealthMax": hp, "UnitAttackSpeed": speed,
                               "ratings": list(ratings)})
        ret = [dict(spell_id=7294, name="Retribution Aura", mine=True)]
        wb = [dict(spell_id=16609, name="Warchief's Blessing")]
        six = snap(6, 279, 4794, ret, 1.9)
        twelve = snap(12, 249, 4644, [], 1.652, secret)
        hp = fpl_fits.measure_conversions([six, twelve], twelve, CONSTS, {})["HP_PER_STA"]
        self.assertEqual(hp["source"], "constants.yaml")
        eleven = snap(11, 249, 4644, wb, 1.652, [dict(name="CR_HIT_MELEE", rating=10, bonus="<secret>")])
        hp = fpl_fits.measure_conversions([six, eleven, snap(12, 249, 4644, [], 1.652)], six, CONSTS, {})["HP_PER_STA"]
        self.assertEqual((hp["value"], hp["source"]), (15, "snapshots:n=2"))

    def test_a_crit_step_at_equal_agility_stays_out_of_agility_per_crit(self):
        # level 48 on 9 Dec: Kings moved Agility 66 -> 60 -> 66; later melee crit rose 0.16% at Agility 66 with a
        # defense skill-up (weapon skill isn't recorded)
        rows = [(66, 10.6712), (60, 10.2920)] + [(66, 10.6712)] * 5 + [(66, 10.8312)] * 3    # snapshots #6-#15
        snaps = [dict(id=i, complete=True, header={"level": 48},
                      stats={"UnitStat": {2: [agi, agi]}, "GetCritChance": crit})
                 for i, (agi, crit) in enumerate(rows, 1)]
        crit = fpl_fits.measure_conversions(snaps, snaps[-1], CONSTS, {})["AGI_PER_CRIT"]
        self.assertAlmostEqual(crit["value"], 15.823, places=3)
        self.assertEqual((crit["source"], crit["n"]), ("snapshots:n=3", 2))
        self.assertIn("melee crit changed with Agility unchanged between #7 and #8 (+0.16)", crit["note"])
        pooled = fpl_fits.slope_fit([(x, y) for x, y in rows])
        self.assertAlmostEqual(1 / pooled[0], 13.872, places=3)      # what the fit over every snapshot gave

    def test_change_fit(self):
        f = fpl_fits.change_fit([(0, 1, 1), (1, 3, 2), (3, 7, 3), (3, 9, 4), (5, 13, 5)])
        self.assertAlmostEqual(f["slope"], 2)
        self.assertEqual((f["n"], f["nx"]), (2, 2))         # the changes next to the step at #3 -> #4 are left out
        self.assertEqual(f["steps"], [((3, 7, 3), (3, 9, 4))])
        self.assertIsNone(f["se"])
        f = fpl_fits.change_fit([(0, 1, 1), (1, 3, 2), (2, 5.5, 3)])
        self.assertAlmostEqual(f["slope"], 2.25)
        self.assertGreater(f["se"], 0)
        self.assertIsNone(fpl_fits.change_fit([(1, 1, 1), (1, 2, 2)])["slope"])
        # a step that isn't next to its first point: every change from #1 to #3, and next to them, is left out
        f = fpl_fits.change_fit([(0, 1, 1), (1, 3, 2), (0, 2, 3), (2, 6, 4), (3, 8, 5)])
        self.assertEqual(f["steps"], [((0, 1, 1), (0, 2, 3))])
        self.assertAlmostEqual(f["slope"], 2)
        self.assertEqual((f["n"], f["nx"]), (2, 2))
        # the memory starts again after a step, so a return to a value from before it is not a step
        f = fpl_fits.change_fit([(0, 1, 1), (0, 2, 2), (1, 4, 3), (0, 2, 4), (2, 6, 5)])
        self.assertEqual(f["steps"], [((0, 1, 1), (0, 2, 2))])
        self.assertAlmostEqual(f["slope"], 2)

    def test_rate_se_is_never_zero(self):
        s = fpl_logvalues.rate_se(0, 100, 100)
        self.assertGreater(s, 0)
        p = 2 / 104
        self.assertAlmostEqual(s, 100 * math.sqrt(p * (1 - p) / 104))
        self.assertIsNone(fpl_logvalues.rate_se(0, 0, 1))

    def test_combined_se_takes_the_largest(self):
        lv = {"X": 0.0, "X|x": 0, "X|n": 50}
        self.assertAlmostEqual(fpl_logvalues.combined_se(lv, {"X": 0.0}, "X", 100), fpl_logvalues.rate_se(0, 50, 100))
        self.assertAlmostEqual(fpl_logvalues.combined_se(lv, {"X": 9.0}, "X", 100), 9.0)


# ---------------------------------------------------------------------------
class ItemRecord(unittest.TestCase):
    def test_printed_mana_regeneration_counts_once(self):
        line = "Equip: Restores 6 Mana per 5 sec."
        for stats in ({}, {"ITEM_MOD_MANA_REGENERATION_SHORT": 6}):
            item = self.item(stats=stats, tooltip=[dict(l=line)])
            row = fpl_items.item_record(item, CONSTS, {}, 50)
            self.assertEqual(row["stats"]["MP5"], 6)
            self.assertEqual(row["unscored"], [])
        conditional = "Equip: Restores 6 Mana per 5 sec while stunned."
        row = fpl_items.item_record(self.item(stats={}, tooltip=[dict(l=conditional)]), CONSTS, {}, 50)
        self.assertNotIn("MP5", row["stats"])
        self.assertEqual(row["unscored"], [conditional])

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
        r = fpl_items.item_record(self.item(), CONSTS, rp, 48)
        self.assertEqual(r["stats"]["Stamina"], 10)
        self.assertEqual(r["stats"]["Armor"], 500)
        self.assertEqual(r["stats"]["Hit (1%)"], 1.0)          # the % line, not rating/10 added on top
        self.assertEqual(r["enchant"], {"Strength": 7})
        self.assertEqual(r["set_name"], "Krol'dok Battlegear")
        self.assertEqual([x["active"] for x in r["set_lines"]], [True, False])
        self.assertIn("Equip: Chance on block to heal you.", r["unscored"])
        self.assertNotIn("ITEM_MOD_SHADOW_DAMAGE_DONE_SHORT 5", r["unscored"])   # known, not modelled
        self.assertTrue(r["usable"])

    def test_a_listed_use_effect_is_scored(self):
        satchel = dict(name="Satchel of Potions", item_id=280766, slot=13, equip_loc="INVTYPE_TRINKET",
                       **{"class": "Armor"}, subclass="Miscellaneous", req_level=1, stats={},
                       tooltip=[dict(l="Satchel of Potions"),
                                dict(l="Use: Reach into the bag and hope for the best. (10 Min Cooldown)")])
        r = fpl_items.item_record(satchel, CONSTS, {}, 48)
        self.assertEqual(r["use_effect"], dict(cooldown_s=600, heal=80, mana=188))
        self.assertEqual(r["unscored"], [])
        line = "Use: Activates your Mechanical Dragonling to fight for you for 1 min. (1 Hour Cooldown)"
        dragonling = dict(satchel, name="Mechanical Dragonling", item_id=4396, tooltip=[dict(l=line)])
        r = fpl_items.item_record(dragonling, CONSTS, {}, 48)
        self.assertNotIn("use_effect", r)
        self.assertEqual(r["unscored"], [line])
        self.assertEqual(r["effects"][0]["reason"], "summoned helper (damage unmeasured)")

    def test_a_proc_without_a_number_takes_the_items_known_forever_rate(self):
        hammer = item_effects.with_known_rate(item_effects.parse("Chance on hit: Deal 112 Fire damage."), 8708)
        self.assertEqual((hammer[0]["ppm"], hammer[0]["rate_source"]), (1.85, "observed"))
        self.assertEqual(item_effects.rate_sd(hammer[0]), item_effects.RATE_SD["observed"])
        flurry = item_effects.with_known_rate(
            item_effects.parse("Chance on hit: Grants 1 extra attack on your next swing."), None, name="Flurry Axe")
        self.assertEqual(flurry[0]["ppm"], 1.75)
        unknown = item_effects.with_known_rate(item_effects.parse("Chance on hit: Deal 5 Fire damage."), 1)
        self.assertEqual((unknown[0]["rate_source"], item_effects.rate_sd(unknown[0])), ("default", 0.46))
        marked = item_effects.with_known_rate(item_effects.parse(
            "Equip: Has a 2% chance when struck in combat of increasing all stats by 21 for 1 min."), 17774)
        self.assertEqual((marked[0]["rate_source"], item_effects.rate_sd(marked[0])), ("tooltip", 0.0))
        haste = item_effects.parse("Chance on hit: Haste. (Approximately 3 procs per minute)")
        self.assertEqual([e["kind"] for e in haste], ["none"])     # no size in the tooltip: listed with its reason
        mana = item_effects.parse("Chance on hit: Restore 30 mana. (Approximately 3 procs per minute)")
        self.assertEqual((mana[0]["ppm"], mana[0]["rate_source"]), (3.0, "wowhead"))

    def test_argent_defender_waits_between_its_blocks(self):
        # Scored without its 20 s pause and at the guessed 5% a hit, its block looked too good in large pulls.
        effect, = item_effects.with_known_rate(item_effects.parse(
            "Equip: Has a chance when struck in combat to increase your chance to block by 18% for 10 sec. Undead that "
            "strike you are 2 times as likely to activate this effect."), 13243)
        self.assertEqual((effect["chance"], effect["cooldown_s"]), (0.0167, 20.0))
        rates = dict(struck=100.0, weapon_speed=2.0, defaults=dict(item_effects.DEFAULTS))
        self.assertLess(item_effects.uptime(effect, dict(rates, hits=0, attacks=0, spells=0, blocks=0)), 0.5)
        # The addon's own estimates read the pauses from the table.
        self.assertEqual(item_effects.struck_cooldowns()[13243], 20.0)
        self.assertNotIn(10847, item_effects.struck_cooldowns())     # Dragon's Call procs on your hits

    def test_chance_on_hit_effects_are_read_as_effects(self):
        fist = dict(name="Fist of Stone", item_id=1, slot=16, equip_loc="INVTYPE_WEAPON", **{"class": "Weapon"},
                    subclass="One-Handed Maces", req_level=40, stats={"ITEM_MOD_STAMINA_SHORT": 5},
                    tooltip=[dict(l="Fist of Stone"), dict(l="Equip: Restores 2 mana per 5 sec."),
                             dict(l="Chance on hit to restore 32 mana. Restores 3 times as much if attacking an "
                                    "Earth Elemental, Golem, or Titan-forged enemy."),
                             dict(l="Chance on hit: Increases attack power by 84 for 10 sec."),
                             dict(l="Chance on hit: Wounds the target for 70 Physical damage.")])
        r = fpl_items.item_record(fist, CONSTS, {}, 48)
        self.assertEqual(r["stats"]["MP5"], 2)               # the procs count per encounter, not in the stats
        self.assertEqual([e["kind"] for e in r["effects"]], ["mana", "stats", "damage"])
        self.assertEqual(r["effects"][0]["vs"], {"Earth Elemental": 3.0, "Golem": 3.0, "Titan-forged": 3.0})
        self.assertEqual(len(r["procs"]), 3)                  # no chance given: the default rate is assumed
        self.assertEqual(r["unscored"], [])
        self.assertIn("Assumed proc rate: restore 32 mana. Restores 3 times as mu…", model_modes.unscored_caveats(r))
        a = {"PULL_INTERVAL": 60}
        self.assertEqual(model_modes.use_effect_stats(r, a), {})           # no encounter rates: nothing counted
        rates = dict(item_effects.rates({}), hits=1.0, weapon_speed=2.4)
        got = model_modes.use_effect_stats(r, dict(a, ITEM_RATES=rates))
        per_s = 1.0 * item_effects.DEFAULTS["hit_ppm"] * 2.4 / 60   # the default rate a minute of hits at 2.4 s
        self.assertAlmostEqual(got["MP5"], 32 * per_s * 5)
        self.assertAlmostEqual(got["Attack power"], 84 * (1 - math.exp(-per_s * item_effects.combat_seconds(10, rates))))
        self.assertGreater(got["Item physical damage per s"], 0)

    def test_struck_stat_buff_counts_at_its_uptime(self):
        text = "Equip: Has a 2% chance when struck in combat of increasing all stats by 21 for 1 min."
        mark = dict(name="Mark of the Chosen", item_id=17774, slot=13, equip_loc="INVTYPE_TRINKET",
                    **{"class": "Armor"}, subclass="Miscellaneous", req_level=39, stats={},
                    tooltip=[dict(l="Mark of the Chosen"), dict(l=text)])
        r = fpl_items.item_record(mark, CONSTS, {}, 50)
        self.assertEqual(r["unscored"], [])
        (effect,) = r["effects"]
        self.assertEqual(effect["cooldown_s"], 120)           # constants.yaml struck_cooldowns
        self.assertEqual(effect["seconds"], 60)
        self.assertEqual(set(effect["stats"]), {"Strength", "Agility", "Stamina", "Intellect", "Spirit"})
        # 1 swing a second that reaches you, 0.78 of them doing damage: 0.0156 procs a second, up 0.0156 x 60 /
        # (1 + 0.0156 x 120) of combat, if one pull never ended
        rates = dict(item_effects.rates({}), struck=1.0, t_pull=60.0, interval=60.0)
        got = model_modes.use_effect_stats(r, {"PULL_INTERVAL": 60, "ITEM_RATES": rates})
        self.assertAlmostEqual(got["Stamina"], 21 * 0.936 / 2.872)
        self.assertAlmostEqual(item_effects.uptime(dict(effect, cooldown_s=0), rates), 1 - math.exp(-0.0156 * 60))
        # With pulls of 30 s and pauses of 30 s, 60 s from a moment in combat hold 30 + 0.5 x 15 x (1 - e^-4) s of combat and
        # 120 s hold 60 + 7.5 s: the buff and its cooldown both run on between pulls.
        paced = dict(rates, t_pull=30.0)
        up, wait = 30 + 7.5 * (1 - math.exp(-4)), 60 + 7.5 * (1 - math.exp(-8))
        self.assertAlmostEqual(item_effects.combat_seconds(60, paced), up)
        self.assertAlmostEqual(item_effects.proc_rate(effect, paced), 0.0156 / (1 + 0.0156 * wait))
        self.assertAlmostEqual(item_effects.uptime(effect, paced), 0.0156 * up / (1 + 0.0156 * wait))
        self.assertAlmostEqual(item_effects.uptime(dict(effect, cooldown_s=0), paced), 1 - math.exp(-0.0156 * up))
        # 2 enemies at 2 s, defense 250 against level 50 (miss 5%), dodge 6%, parry 5%, a quarter from behind
        inputs = dict(CHAR=dict(DEF=250, DODGE=6, PARRY=5), FIGHT=dict(N_MOBS=2, MOB_SPEED=2.0, MOB_LVL=50, BEHIND=.25))
        self.assertAlmostEqual(item_effects.rates(inputs)["struck"], 1.0 * (.75 * .84 + .25 * .95))

    def test_pull_interval_is_the_pace_within_each_log(self):
        pulls = [dict(log="a", t_start=0), dict(log="a", t_start=60), dict(log="a", t_start=60),
                 dict(log="a", t_start=2000), dict(log="b", t_start=5000), dict(log="b", t_start=5090)]
        # gaps 60, 600 (1940 capped: a break), 90; the duplicate is a bootstrap resample's
        self.assertEqual(fpl_logvalues.pull_interval(pulls, CONSTS), (250, 3))
        self.assertEqual(fpl_logvalues.pull_interval(pulls[:1], CONSTS), (None, 0))

    def test_a_slimmed_item_keeps_its_item_string_as_the_link(self):
        self.assertEqual(fpl_items.item_record(self.item(item_string="item:1:0"), CONSTS, {}, 48)["link"], "item:1:0")
        self.assertEqual(fpl_items.item_record(self.item(item_string="item:1:0", link="|Hitem:1|h[Test Helm]|h"),
                                        CONSTS, {}, 48)["link"], "|Hitem:1|h[Test Helm]|h")

    def test_level_and_proficiency(self):
        self.assertEqual(fpl_items.item_record(self.item(), CONSTS, {}, 44)["why_not"], "requires level 45")
        r = fpl_items.item_record(self.item(subclass="Bows", **{"class": "Weapon"}), CONSTS, {}, 48)
        self.assertFalse(r["usable"])

    def test_resistances_are_scored_once(self):
        # Desert Ziggurat Drape (snapshot #9): each resistance has two tokens and one tooltip line; RESISTANCE<n>_NAME
        # is the one scored
        it = self.item(name="Desert Ziggurat Drape", equip_loc="INVTYPE_CLOAK", subclass="Cloth",
                       stats={"ITEM_MOD_STAMINA_SHORT": 9, "RESISTANCE0_NAME": 34, "RESISTANCE2_NAME": 7,
                              "ITEM_MOD_FIRE_RESISTANCE_SHORT": 7, "RESISTANCE3_NAME": 7,
                              "ITEM_MOD_NATURE_RESISTANCE_SHORT": 7},
                       tooltip=[dict(l="Desert Ziggurat Drape"), dict(l="34 Armor"), dict(l="+9 Stamina"),
                                dict(l="+7 Fire Resistance"), dict(l="+7 Nature Resistance")])
        r = fpl_items.item_record(it, CONSTS, {}, 48)
        self.assertEqual(r["stats"], {"Stamina": 9, "Armor": 34, "Fire resistance": 7, "Nature resistance": 7})
        self.assertEqual(r["unscored"], [])
        # a negative resistance, an all-schools line with "to" (the client's wording for that line hasn't been seen;
        # Holy, school 1, isn't scored) and a Holy line, which is named as not scored
        cases = (("-10 Frost Resistance", {"RESISTANCE4_NAME": -10}, {"Frost resistance": -10}, []),
                 ("+5 to All Resistances", {f"RESISTANCE{i}_NAME": 5 for i in range(1, 7)},
                  {s + " resistance": 5 for s in ("Fire", "Nature", "Frost", "Shadow", "Arcane")}, []),
                 ("+5 Holy Resistance", {"RESISTANCE1_NAME": 5}, {}, ["+5 Holy Resistance"]))
        for line, token, stats, unscored in cases:
            with self.subTest(line=line):
                it = self.item(name="Test Cloak", equip_loc="INVTYPE_CLOAK", subclass="Cloth", stats=token,
                               tooltip=[dict(l="Test Cloak"), dict(l=line)])
                r = fpl_items.item_record(it, CONSTS, {}, 48)
                self.assertEqual((r["stats"], r["unscored"]), (stats, unscored))

    def test_unknown_rating_is_not_scored(self):
        it = self.item(stats={"ITEM_MOD_DODGE_RATING_SHORT": 12}, tooltip=[dict(l="Test Helm")])
        r = fpl_items.item_record(it, CONSTS, {}, 48)
        self.assertNotIn("Dodge (1%)", r["stats"])
        self.assertTrue(any("rating conversion unknown" in u for u in r["unscored"]))

    def test_weapon_line(self):
        it = self.item(**{"class": "Weapon"}, subclass="One-Handed Swords", equip_loc="INVTYPE_WEAPON", stats={},
                       tooltip=[dict(l="Sacrificial Sword"), dict(l="25 - 47 Damage", r="Speed 1.90")])
        self.assertEqual(fpl_items.item_record(it, CONSTS, {}, 48)["weapon"], dict(min=25, max=47, speed=1.9))


# ---------------------------------------------------------------------------
class KroldokResolve(unittest.TestCase):
    def test_only_self_resolve_healing_uses_each_nearby_melee_block_once(self):
        me, npc = "Player-1", "Creature-1"
        pull = {"t_start": 10, "t_end": 20, "_resolve_blocks": __import__("collections").deque(),
                "_resolve": __import__("collections").Counter()}
        def event(t, ev, src, sfx, spell=1324296):
            return types.SimpleNamespace(t=t, ev=ev, src=src, dst=me, src_flags="0xA48", sfx=sfx, spell_id=spell)

        for e in (event(11, "SWING_MISSED", npc, ["BLOCK"]),
                  event(11.008, "SPELL_HEAL", me, ["44", "44", "4", "5"]),
                  event(11.009, "SPELL_HEAL", me, ["44", "44", "0", "0"]),
                  event(12, "SPELL_HEAL", npc, ["99", "99", "0", "0"]),
                  event(12, "SPELL_HEAL", me, ["99", "99", "0", "0"], 123),
                  event(21, "SPELL_HEAL", me, ["100", "100", "0", "0"])):
            fpl_logs.record_resolve(pull, e, me, 1324296, 0.05)
        self.assertEqual(pull["_resolve"], dict(heals=2, raw=88, overheal=4, absorbed=5, effective=79,
                                                melee_heals=1, melee_effective=35))

    def test_only_known_worn_set_pulls_calibrate_one_zone(self):
        config = CONSTS["kroldok_resolve"]
        eq = dict(set_id=config["set_id"])
        snaps = [dict(id=1, complete=True, equipped=[eq] * 4)]
        worn = [dict(set_id=config["set_id"], pieces=4)]
        stats = dict(heals=40, melee_heals=35, melee_effective=1200)
        pull = dict(_snapshot=1, zone="Zul'Farrak", incoming_melee={"none": {"block_partial": 40}}, _resolve=stats)
        unknown = dict(pull, _snapshot=None)
        self.assertEqual(fpl_logs.resolve_check([pull, unknown], snaps, worn, config)["healing_per_block"], 30)
        calibrated = fpl_logs.resolve_check([pull], snaps, [], config)
        self.assertFalse(calibrated["equipped"])
        self.assertEqual(calibrated["healing_per_block"], 30)
        other = dict(pull, zone="Another dungeon")
        self.assertIsNone(fpl_logs.resolve_check([pull, other], snaps, worn, config)["healing_per_block"])
        self.assertIsNone(fpl_logs.resolve_check([pull, dict(other, _snapshot=None)], snaps,
                                                 worn, config)["healing_per_block"])

    def test_a_run_with_few_blocks_still_prices_the_block_heal(self):
        """The first pulls in a new dungeon used to leave no price, and a set search counted losing the bonus as nothing."""
        from pipeline import fpl_build
        config = CONSTS["kroldok_resolve"]
        snaps = [dict(id=1, complete=True, equipped=[dict(set_id=config["set_id"])] * 4)]
        items = dict(sets=[dict(set_id=config["set_id"], pieces=4)])
        stats = dict(heals=9, melee_heals=9, melee_effective=396)
        for zone, blocks, expected in (("Blackrock Depths", 9, 28), ("Maraudon", 9, 12), ("Maraudon", 0, 12),
                                       ("Nowhere", 9, None)):
            pull = dict(_snapshot=1, zone=zone, incoming_melee={"none": {"block_partial": blocks}}, _resolve=stats)
            asm = {}
            check = fpl_build._resolve(asm, [pull], snaps, items, CONSTS)
            self.assertEqual((check["healing_per_block"], check["measured"]), (expected, False))
            self.assertEqual(asm.get("KROLDOK_HEAL_PER_BLOCK", {}).get("value"), expected)


class ApOffsets(unittest.TestCase):
    def test_unreadable_attack_power_is_not_zero(self):
        def sheet(*fields):
            return dict(complete=True, time=1, stats=dict(UnitAttackPower=list(fields)))
        good = sheet(464, 140, -10)
        points = list(fpl_logs._ap_readings([good, sheet(464, "<secret>", 0), sheet(464, 140)]))
        self.assertEqual(points, [(good, 594)])

    def test_weapon_calibration_needs_three_distinct_readings_and_a_majority(self):
        points = [dict(equipped=[dict(slot=16, item_id=i)]) for i in (1, 1, 1, 1, 2, 2, 2)]
        best = {i: (1, v, i) for i, v in enumerate((209, 209, 209, 225, 300, 300, 300))}
        offsets = fpl_logs.weapon_offsets(points, best, 16)
        self.assertEqual(offsets[1], dict(item_id=1, offset=209, matches=3, readings=4))
        self.assertEqual(offsets[2]["offset"], 300)
        best[6] = (2, 300, 5)
        self.assertNotIn(2, fpl_logs.weapon_offsets(points, best, 16))
        best[6] = (1, 300, 2)
        self.assertEqual(fpl_logs.weapon_offsets(points, best, 16), {})
        best[6] = (2, 300, 2)
        self.assertEqual(set(fpl_logs.weapon_offsets(points, best, 16)), {1})
        best[1] = (1, 225, 1)
        self.assertEqual(fpl_logs.weapon_offsets(points, best, 16), {})

    def test_swings_calibrate_a_log_without_snapshots(self):
        w = dict(min=25, max=47, speed=1.9)
        swings = [(634, 36 + 425 / 14 * 1.9 + d) for d in (-10, -5, 0, 5, 10) * 8]
        lps = [dict(log="a.txt", _weapon=w, _swings=swings)]
        r = fpl_logs.ap_offsets(lps, {}, CONSTS)["a.txt"]
        self.assertEqual(r["from"], "swings")
        self.assertAlmostEqual(r["used"], 209, places=0)

    def test_snapshots_win_when_present(self):
        lps = [dict(log="a.txt", _weapon=None, _swings=[])]
        r = fpl_logs.ap_offsets(lps, {"a.txt": [209, 209]}, CONSTS)["a.txt"]
        self.assertEqual((r["used"], r["from"]), (209, "snapshots"))

    def test_too_few_swings(self):
        lps = [dict(log="a.txt", _weapon=dict(min=1, max=2, speed=2.0), _swings=[(100, 10)] * 3)]
        self.assertIsNone(fpl_logs.ap_offsets(lps, {}, CONSTS)["a.txt"]["used"])


# ---------------------------------------------------------------------------
class DiffRows(unittest.TestCase):
    def test_flags(self):
        model = types.SimpleNamespace(CHAR=dict(HP=5000), FIGHT=dict(MOB_LVL=41, N_MOBS=5), TALENTS={},
                                      ASSUMPTIONS=dict(SOF_BASE=20.8, RF="add", GONE=1.0))
        export = {"CHAR": {"recorded": {"HP": fpl_common.V(5334, "snapshot")}},
                  "FIGHT": {"MOB_LVL": fpl_common.V(45, "pulls", se=2.0), "N_MOBS": fpl_common.V(5.5, "pulls", se=1.0)},
                  "TALENTS": {},
                  "ASSUMPTIONS": {"SOF_BASE": fpl_common.V(22.2, "pulls", se=2.08), "RF": fpl_common.V("multiply", "x"),
                                  "NEW_KEY": fpl_common.V(3, "snapshots")}}
        rows = {r[1]: r for r in fpl_build.diff_rows(export, model, CONSTS["export"]["flag_exact_tolerance"])}
        self.assertEqual(rows["HP"][6], "*")            # no se: any change
        self.assertEqual(rows["MOB_LVL"][6], "*")       # 4 > 2
        self.assertEqual(rows["N_MOBS"][6], "")         # 0.5 < 1
        self.assertEqual(rows["SOF_BASE"][6], "")       # 1.4 < 2.08
        self.assertEqual(rows["RF"][6], "*")
        self.assertEqual(rows["GONE"][7], "not filled")
        self.assertEqual(rows["NEW_KEY"][6], "new")


# ---------------------------------------------------------------------------
class BuffTexts(unittest.TestCase):
    def test_two_stats_in_one_text(self):
        for text in ("Stamina and Spirit increased by 12.", "Increases Stamina and Spirit by 12.",
                     "Increases your Stamina by 12 and your Spirit by 12."):
            self.assertEqual(fpl_buffs.parse_effects(text), {"sta": 12, "spi": 12}, text)
        self.assertEqual(fpl_buffs.parse_effects("Increases attack power by 140 and chance to hit by 5%."),
                         {"ap": 140, "hit_pct": 5})

    def test_unread_numbers(self):
        self.assertEqual(fpl_buffs.unread_numbers("Increases Stamina by 12 and your Frobs by 8."), ["8"])
        self.assertEqual(fpl_buffs.unread_numbers("Stamina increased by 15 for 30 min."), [])

    def test_grouped_stats_require_a_positive_effect(self):
        self.assertEqual(fpl_buffs.parse_effects("Increases Stamina and Armor by 12."), {"sta": 12, "armor": 12})
        self.assertEqual(fpl_buffs.parse_effects("Stamina and Spirit reduced by 12."), {})
        self.assertEqual(fpl_buffs.unread_numbers("Stamina and Spirit reduced by 12."), ["12"])
        self.assertEqual(fpl_buffs.unread_numbers("Reduces Stamina and Armor by 12."), ["12"])

    def test_ranged_attack_power_is_not_used_for_melee(self):
        text = "Ranged attack power increased by 140. Melee attack power increased by 80."
        self.assertEqual(fpl_buffs.parse_effects(text), {"ap": 80})
        self.assertEqual(fpl_buffs.unread_numbers(text), [])

    def test_conflicting_tooltip_values_are_not_silently_ignored(self):
        text = "Stamina increased by 12. Increases Stamina by 15."
        self.assertEqual(fpl_buffs.parse_effects(text), {})
        self.assertEqual(fpl_buffs.unread_numbers(text), ["12", "15"])

    def test_resistance_disagreement_is_reported(self):
        snap = dict(auras=[aura(10957, "Shadow Protection", "Shadow resistance increased by 48.")])
        (rec,) = fpl_buffs.classify_auras(snap, CONSTS, {})
        self.assertEqual(rec["effects"], {"resist_shadow": 48})
        self.assertIn("resist_shadow 48 differs", rec["notes"][0])

    def test_iron_creed_is_temporary_mitigation_without_sheet_stats(self):
        snap = dict(auras=[aura(1311033, "Iron Creed", "Damage taken reduced by 2%.", mine=True),
                           aura(10612, "Windfury Totem", "Main hand attacks have a 20% chance to grant "
                                "1 extra attack with 246 increased attack power."),
                           aura(14893, "Inspiration", "Increases armor by 25%.")])
        rec, wind, inspiration = fpl_buffs.classify_auras(snap, CONSTS, {})
        self.assertEqual((rec["kind"], rec["effects"]), ("self", {}))
        self.assertEqual((wind["kind"], wind["effects"]), ("group", {}))
        self.assertEqual(inspiration["effects"], {"armor_pct": 25})

    def test_well_fed_experience_is_not_a_combat_stat(self):
        text = "Your Attack Power is increased by 20. Experience gained from kills increased by 5%."
        (rec,) = fpl_buffs.classify_auras(dict(auras=[aura(1249519, "Well Fed", text)]), CONSTS, {})
        self.assertEqual(rec["effects"], {"ap": 20})
        with self.assertRaises(fpl_buffs.UnknownBuffs):
            fpl_buffs.classify_auras(dict(auras=[aura(1249519, "Well Fed", text + " Frobs by 8.")]), CONSTS, {})

    def test_tooltip_buff_with_a_number_it_cant_read_stops(self):
        snap = dict(auras=[aura(1249519, "Well Fed", "Increases Stamina by 12 and your Frobs by 8.")])
        with self.assertRaises(fpl_buffs.UnknownBuffs) as cm:
            fpl_buffs.classify_auras(snap, CONSTS, {})
        self.assertIn("the numbers ['8'] in it weren't read", str(cm.exception))

    def test_tooltip_buff_with_two_stats(self):
        (rec,) = fpl_buffs.classify_auras(dict(auras=[aura(1249519, "Well Fed",
            "Stamina and Spirit increased by 12.")]),
                                   CONSTS, {})
        self.assertEqual(rec["effects"], {"sta": 12, "spi": 12})

    def test_level_scaled_group_buff_reads_its_tooltip(self):
        (rec,) = fpl_buffs.classify_auras(dict(auras=[aura(11767, "Blood Pact", "Stamina increased by 51.",
            rank="Rank 5")]),
                                   CONSTS, {})
        self.assertEqual((rec["kind"], rec["effects"]), ("group", {"sta": 51}))

    def test_camp_part_naming_more_than_its_row_stops(self):
        text = "Gained the following:\\nFirst Aid Kit: Increases Stamina by 20 and Spirit by 4."
        with self.assertRaises(fpl_buffs.UnknownBuffs) as cm:
            fpl_buffs.classify_auras(dict(auras=[aura(1229741, "Camp Benefits", text)]), CONSTS, {})
        self.assertIn("the text also names ['spi']", str(cm.exception))


class ByNameAuras(unittest.TestCase):
    def test_another_paladins_aura_is_taken_off_with_its_stats(self):
        (rec,) = fpl_buffs.classify_auras(dict(auras=[aura(424242, "Devotion Aura", "Armor increased by 505.")]),
                                          CONSTS, {})
        self.assertEqual((rec["kind"], rec["effects"]), ("group", {"armor": 505}))
        self.assertIn("cast by party1, not you", rec["notes"])

    def test_your_own_is_kept(self):
        (rec,) = fpl_buffs.classify_auras(dict(auras=[aura(424242, "Devotion Aura",
            "Armor increased by 505.", mine=True,
                                                    source="player")]), CONSTS, {})
        self.assertEqual(rec["kind"], "self")

    def test_retribution_aura_needs_to_be_yours(self):
        theirs = fpl_buffs.classify_auras(dict(auras=[aura(10301, "Retribution Aura", "Does 20 Holy damage.")]),
                                          CONSTS, {})
        self.assertEqual(theirs[0]["kind"], "group")
        self.assertEqual(theirs[0]["effects"], {})


class WeaponOils(unittest.TestCase):
    def oiled(self, name):
        return dict(auras=[], equipped=[dict(slot=16, name="Sacrificial Sword",
                                             tooltip=[dict(l="Sacrificial Sword"), dict(l=name, v_left="(18 min)")])])

    def test_known_oil_is_a_consumable(self):
        (rec,) = fpl_buffs.classify_auras(self.oiled("Lesser Wizard Oil"), CONSTS, {})
        self.assertEqual((rec["kind"], rec["effects"], rec["spell_id"]), ("consumable", {"sp": 16}, None))
        self.assertIn("(18 min) left", rec["notes"])

    def test_unknown_oil_stops(self):
        with self.assertRaises(fpl_buffs.UnknownBuffs) as cm:
            fpl_buffs.classify_auras(self.oiled("Dense Sharpening Stone"), CONSTS, {})
        self.assertIn("weapon enchant Dense Sharpening Stone", str(cm.exception))

    def test_oil_spell_power_comes_off(self):
        items = dict(unit_stat=dict(str=150, agi=64, sta=277, int=74, spi=115),
                     equipped=[dict(stats={"Spell power": 51})],
                     sets=[])
        (oil,) = fpl_buffs.classify_auras(self.oiled("Lesser Wizard Oil"), CONSTS, {})
        c, removed, kept, sp, info = fpl_char.buff_independent(char(SP=67), [oil], CONSTS, {}, items,
                                                         dict(min=25, max=47, speed=1.9))
        self.assertEqual(c["SP"]["value"], 51)
        self.assertEqual(sp["unexplained"], 0.0)


class Kings(unittest.TestCase):
    def test_every_stat_multiplier_counts(self):
        camp = buff("Camp Benefits", "camp", stat_mult=1.08)
        camp["parts"] = [dict(name="Fish Bowl", effects={"stat_mult": 1.08})]
        v = fpl_sections.kings_value([camp, buff("Blessing of Kings", "self", stat_mult=1.1)], "the snapshot's")
        self.assertAlmostEqual(v["value"], 1.188)
        self.assertIn("Fish Bowl x1.08", v["note"])
        self.assertEqual(fpl_sections.kings_value([], "your own")["value"], 1.0)


class ItemLines(unittest.TestCase):
    def rec(self, *lines):
        it = dict(name="Thing", item_id=1, slot=13, equip_loc="INVTYPE_TRINKET", **{"class": "Armor"},
                  subclass="Miscellaneous", req_level=40, stats={}, tooltip=[dict(l="Thing")] + list(lines))
        return fpl_items.item_record(it, CONSTS, {}, 48)

    def test_use_and_proc_lines_are_not_stats(self):
        r = self.rec(dict(l="Use: Increases the block value of your shield by 200 for 20 sec."),
                     dict(l="Equip: Increased Defense +3."))
        self.assertEqual(r["stats"], {"Defense": 3.0})
        self.assertEqual([(e["trigger"], e["stats"], e["seconds"]) for e in r["effects"]],
                         [("use", {"Block value": 200.0}, 20.0)])

    def test_set_lines_carry_pieces_and_stats(self):
        r = self.rec(dict(l="Set: +100 Armor.", c="00ff00"), dict(l="(3) Set: Increased Defense +5.", c="808080"))
        self.assertEqual([(x["pieces"], x["stats"], x["active"]) for x in r["set_lines"]],
                         [(None, {"Armor": 100.0}, True), (3, {"Defense": 5.0}, False)])

    def test_temporary_weapon_enchant(self):
        r = self.rec(dict(l="Lesser Wizard Oil", v_left="(18 min)"))
        self.assertEqual(r["temp_enchants"], [dict(name="Lesser Wizard Oil", left="(18 min)")])
        self.assertEqual(r["stats"], {})

    def test_shield_spike_id_survives_without_tooltip(self):
        shield = {"name": "Shield", "class": "Armor", "subclass": "Shields", "equip_loc": "INVTYPE_SHIELD"}
        self.assertTrue(fpl_items.item_record(dict(shield, enchant_id=463), CONSTS, {}, 48)["mithril_spike"])
        self.assertFalse(fpl_items.item_record(dict(shield, enchant_id=0), CONSTS, {}, 48)["mithril_spike"])
        self.assertNotIn("mithril_spike", fpl_items.item_record(shield, CONSTS, {}, 48))


class WeaponEnchantHistory(unittest.TestCase):
    oil = "Lesser Wizard Oil"

    def snapshot(self, stamp, item_id, ench=None, duplicate=False, remaining="(14 min)"):
        lines = [dict(l="25 - 50 Damage")]
        if ench:
            lines.append(dict(l=ench, v_left=remaining))
        gear = [dict(slot=16, item_id=item_id, tooltip=lines)]
        if duplicate:
            gear.append(dict(slot=17, item_id=item_id))
        return dict(id=stamp, time=stamp, complete=True, equipped=gear)

    def test_no_future_snapshot_and_native_removal_on_the_actual_main_hand(self):
        snaps = [self.snapshot(12, 456, self.oil), self.snapshot(28, 789)]
        events = [(5, "log start", None, None), (16, "ENCHANT_REMOVED", 789, self.oil),
                  (20, "ENCHANT_REMOVED", 456, self.oil)]
        timeline = fpl_logs.weapon_enchant_history(snaps, events, CONSTS)
        pull = dict(t0=15, duration_s=7)
        r = fpl_logs.weapon_enchant_for_pull(pull, [dict(id=1, start=11), dict(id=2, start=21)], timeline)
        self.assertEqual(r["start"]["name"], self.oil)
        self.assertEqual(r["start"]["snapshot"], 12)
        self.assertEqual([(a["id"], a["observation"]["state"]) for a in r["addon_starts"]],
                         [(1, "unknown"), (2, "none")])
        self.assertEqual([(s["state"], s["source"]) for s in r["changes"]], [("none", "ENCHANT_REMOVED")])

    def test_same_time_changes_and_two_copies_of_an_item_are_ambiguous(self):
        snaps = [self.snapshot(10, 456, self.oil), self.snapshot(25, 789, duplicate=True)]
        events = [(12, "ENCHANT_REMOVED", 456, self.oil), (12, "ENCHANT_APPLIED", 456, self.oil),
                  (25, "ENCHANT_APPLIED", 789, self.oil), (26, "ENCHANT_APPLIED", 789, self.oil)]
        timeline = fpl_logs.weapon_enchant_history(snaps, events, CONSTS)
        r = fpl_logs.weapon_enchant_for_pull(dict(t0=12, duration_s=17),
                                       [dict(id=1, start=13), dict(id=2, start=27)], timeline)
        self.assertEqual(r["start"]["state"], "unknown")
        self.assertEqual(r["addon_starts"][0]["observation"]["source"], "conflicting evidence")
        self.assertEqual(r["addon_starts"][1]["observation"]["state"], "unknown")
        self.assertEqual(r["addon_starts"][1]["observation"]["source"], "matching item in another slot")

    def test_timed_tooltip_becomes_unknown_after_rounded_upper_bound(self):
        snaps = [self.snapshot(10, 456, self.oil, remaining="(2 sec)")]
        timeline = fpl_logs.weapon_enchant_history(snaps, [], CONSTS)
        r = fpl_logs.weapon_enchant_for_pull(dict(t0=12.5, duration_s=2), [dict(id=1, start=14)], timeline)
        self.assertEqual(r["start"]["state"], "active")
        self.assertEqual(r["addon_starts"][0]["observation"]["state"], "unknown")
        self.assertEqual([s["source"] for s in r["changes"]], ["tooltip time elapsed"])

    def test_fresh_tooltip_or_native_event_supersedes_an_old_expiry(self):
        older = self.snapshot(10, 456, self.oil, remaining="(2 sec)")
        newer = self.snapshot(12, 456, self.oil, remaining="(4 sec)")
        pull = dict(t0=14, duration_s=5)
        starts = [dict(id=1, start=18)]
        with_refresh = fpl_logs.weapon_enchant_history([older, newer], [], CONSTS)
        r = fpl_logs.weapon_enchant_for_pull(pull, starts, with_refresh)
        self.assertEqual((r["start"]["state"], r["start"]["snapshot"]), ("active", 12))
        self.assertEqual(r["addon_starts"][0]["observation"]["source"], "tooltip time elapsed")
        with_removal = fpl_logs.weapon_enchant_history([older, newer], [(16, "ENCHANT_REMOVED", 456, self.oil)], CONSTS)
        r = fpl_logs.weapon_enchant_for_pull(pull, starts, with_removal)
        self.assertEqual(r["addon_starts"][0]["observation"]["state"], "none")
        self.assertEqual([s["source"] for s in r["changes"]], ["ENCHANT_REMOVED"])
        with_apply = fpl_logs.weapon_enchant_history([older], [(12, "ENCHANT_APPLIED", 456, self.oil)], CONSTS)
        r = fpl_logs.weapon_enchant_for_pull(pull, starts, with_apply)
        self.assertEqual(r["start"]["source"], "ENCHANT_APPLIED")
        self.assertEqual(r["changes"], [])

    def test_native_application_and_logging_boundary(self):
        snaps = [self.snapshot(10, 456)]
        events = [(15, "ENCHANT_APPLIED", 456, self.oil), (20, "log start", None, None)]
        timeline = fpl_logs.weapon_enchant_history(snaps, events, CONSTS)
        r = fpl_logs.weapon_enchant_for_pull(dict(t0=14, duration_s=11),
                                       [dict(id=1, start=19), dict(id=2, start=21)], timeline)
        self.assertEqual(r["start"]["state"], "none")
        self.assertEqual([a["observation"]["state"] for a in r["addon_starts"]], ["active", "unknown"])
        self.assertEqual([s["source"] for s in r["changes"]], ["ENCHANT_APPLIED", "log start"])


class FindLogs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.active = os.path.join(tmp.name, "active")
        self.archive = os.path.join(tmp.name, "archive")
        os.mkdir(self.active)
        os.mkdir(self.archive)
        self.consts = dict(CONSTS, paths=dict(combat_logs_dir=self.active, combat_log_archive=self.archive))

    def write_log(self, directory, name, first, last, copy_time=None, tail=""):
        path = os.path.join(directory, name)
        with open(path, "wb") as fh:
            fh.write((first + "  COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1\r\n").encode())
            fh.write((last + "  ZONE_CHANGE,1,End,0\r\n" + tail).encode())
        if copy_time is not None:
            os.utime(path, (copy_time, copy_time))
        return path

    def find(self, start, end, explicit=None):
        return fpl_logs.find_logs(self.consts, explicit, fpl_sv.epoch_of(start), fpl_sv.epoch_of(end))

    def test_archive_overlap_uses_real_timestamp_and_supports_both_names(self):
        archived = self.write_log(self.archive, "Archive-WoWCombatLog-110826_232039.txt",
                                  "11/8/2026 23:20:39.193-5", "11/9/2026 00:23:16.429-5",
                                  tail="partial trailer " + "x" * 20000)
        plain = self.write_log(self.archive, "WoWCombatLog-110926_002500.txt",
                                "11/9/2026 00:25:00.125-5", "11/9/2026 00:37:16.429-5")
        self.assertEqual(self.find("2026-11-09T00:15", "2026-11-09T00:33"), [archived, plain])

    def test_archive_copy_time_does_not_make_distant_log_overlap(self):
        copied = fpl_sv.epoch_of("2026-12-06T21:29")
        self.write_log(self.archive, "Archive-WoWCombatLog-110726_213548.txt",
                       "11/7/2026 21:35:48.634-5", "11/7/2026 23:30:47.963-5", copy_time=copied)
        current = self.write_log(self.archive, "Archive-WoWCombatLog-120626_202402.txt",
                                  "12/6/2026 20:24:02.626-5", "12/6/2026 21:30:11.000-5", copy_time=copied)
        self.assertEqual(self.find("2026-12-06T21:15", "2026-12-06T21:25"), [current])

    def test_active_copy_wins_for_matching_session_filename(self):
        archived = self.write_log(self.archive, "Archive-WoWCombatLog-120626_202402.txt",
                                  "12/6/2026 20:24:02.626-5", "12/6/2026 21:30:11.000-5")
        active = self.write_log(self.active, "WoWCombatLog-120626_202402.txt",
                                "12/6/2026 20:24:02.626-5", "12/6/2026 21:30:11.000-5",
                                copy_time=fpl_sv.epoch_of("2026-12-06T21:31"))
        self.assertEqual(self.find("2026-12-06T21:15", "2026-12-06T21:25"), [active])
        self.assertEqual(self.find("2026-12-09T21:15", "2026-12-09T21:25", explicit=[archived, active]),
                         [archived, active])
        with self.assertRaisesRegex(fpl_common.Stop, "no such combat log"):
            self.find("2026-12-06T21:15", "2026-12-06T21:25", explicit=[os.path.join(self.active, "missing.txt")])


class MatchPulls(unittest.TestCase):
    def lp(self, index, t0, dur):
        return dict(index=index, t0=t0, t1=t0 + dur, duration_s=dur)

    def match(self, a, lps):
        return fpl_logs.match_pulls([a], lps, 3.0, CONSTS["pulls"]["min_pull_s"], CONSTS["export"]["min_match_cover"])

    def test_stray_swing_is_turned_down(self):
        pairs, rej = self.match(dict(id=18, start=1000.0, stop=1028.1), [self.lp(58, 1001.0, 0.023)])
        self.assertIsNone(pairs[0][1])
        self.assertIn("only 0.023 s of it (log pull 58)", rej[0][2])

    def test_low_cover_is_turned_down(self):
        pairs, rej = self.match(dict(id=1, start=1000.0, stop=1100.0), [self.lp(1, 1090.0, 10.0)])
        self.assertIsNone(pairs[0][1])
        self.assertIn("covers only 10%", rej[0][2])

    def test_short_real_pull_is_kept(self):
        lp = self.lp(44, 1000.5, 5.231)
        pairs, rej = self.match(dict(id=5, start=1000.0, stop=1006.9), [lp])
        self.assertIs(pairs[0][1], lp)
        self.assertEqual(rej, [])

    def test_start_tolerance_is_only_for_pulls_missing_an_end(self):
        old = dict(id=3, start=1000.0)
        farther, closer = self.lp(4, 998, 10), self.lp(7, 999, 8)
        pairs, _ = self.match(old, [farther, closer])
        self.assertIs(pairs[0][1], closer)
        pairs, _ = self.match(dict(old, stop=1004), [self.lp(5, 995, 4.5)])
        self.assertIsNone(pairs[0][1])


class Selection(unittest.TestCase):
    def snap(self, sid, t, level, item):
        return dict(id=sid, time=t, date=f"d{sid}", complete=True, header=dict(level=level),
                    equipped=[dict(slot=1, item_id=item), dict(slot=4, item_id=sid)])     # the shirt changes every time

    def test_default_runs_from_the_last_change_to_the_next(self):
        snaps = [self.snap(1, 100, 47, 1), self.snap(2, 200, 47, 1), self.snap(3, 300, 48, 1), self.snap(4, 400, 48, 2)]
        db = dict(pulls=[dict(id=i, start=t) for i, t in ((1, 150), (2, 250), (3, 350), (4, 450))])
        args = types.SimpleNamespace(since=None, until=None, instance=None)
        consts = dict(CONSTS, patches=[])
        sel, rule = fpl_sv.select_pulls(db, snaps, snaps[1], args, consts)
        self.assertEqual([p["id"] for p in sel], [1, 2])
        self.assertIn("no level-up or gear change up to snapshot #2", rule)
        self.assertIn("until the next one: snapshot #3 d3 (level 47 -> 48)", rule)
        sel, rule = fpl_sv.select_pulls(db, snaps, snaps[2], args, consts)
        self.assertEqual([p["id"] for p in sel], [3])
        self.assertIn("until the next one: snapshot #4 d4 (gear change)", rule)
        sel, rule = fpl_sv.select_pulls(db, snaps, snaps[3], args, consts)
        self.assertEqual([p["id"] for p in sel], [4])
        self.assertNotIn("until", rule)

    def test_gear_change_endpoint_is_exclusive_unless_until_is_explicit(self):
        epoch = fpl_sv.epoch_of("2026-12-01T00:00")
        snaps = [self.snap(1, epoch + 100, 47, 1), self.snap(2, epoch + 200, 48, 2)]
        db = dict(pulls=[dict(id=1, start=epoch + 150), dict(id=2, start=epoch + 200)])
        default = types.SimpleNamespace(since=None, until=None, instance=None)
        consts = dict(CONSTS, patches=[])
        pulls, _ = fpl_sv.select_pulls(db, snaps, snaps[0], default, consts)
        self.assertEqual([p["id"] for p in pulls], [1])
        pulls, _ = fpl_sv.select_pulls(db, snaps, snaps[1], default, consts)
        self.assertEqual([p["id"] for p in pulls], [2])
        iso_until = __import__("datetime").datetime.fromtimestamp(epoch + 200).isoformat()
        pulls, _ = fpl_sv.select_pulls(db, snaps, snaps[0], types.SimpleNamespace(since=None, until=iso_until,
                                                                             instance=None), consts)
        self.assertEqual([p["id"] for p in pulls], [1, 2])

    def test_hint_uses_earlier_logged_pull_in_requested_instance(self):
        snaps = [dict(self.snap(i, t, lvl, i), stats={"some": 1}, spellbook={"spells": [1]})
                 for i, t, lvl in [(1, 100, 47), (2, 200, 48), (3, 300, 48), (4, 400, 48)]]
        db = dict(pulls=[dict(id=1, start=120, zone="Target", logging=True),
                         dict(id=2, start=240, zone="Other", logging=True),
                         dict(id=3, start=350, zone="Target", logging=False)])
        c = dict(CONSTS, patches=[])
        args = types.SimpleNamespace(since=None, until=None, instance="target")
        self.assertIn("--snapshot 1", fpl_sv.earlier_snapshot_hint(db, snaps, snaps[-1], args, c))
        args.instance = None
        self.assertIn("--snapshot 2", fpl_sv.earlier_snapshot_hint(db, snaps, snaps[-1], args, c))
        args.since = __import__("datetime").datetime.fromtimestamp(200).isoformat()
        self.assertNotIn("--snapshot 2", fpl_sv.earlier_snapshot_hint(db, snaps, snaps[-1], args, c))

    def test_snapshot_list_uses_only_saved_variables(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "SavedVariables.lua")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write('ForeverProtLoggerDB = {snapshots = {{id=1, time=100, date="early", complete=true, '
                         'header={zone="Dungeon", level=47}, stats={s=1}, spellbook={spells={1}}, reason="gear", '
                         'auras={{name="Retribution Aura", spell_id=10300}}}, '
                         '{id=2, time=300, date="later", complete=true, stats={s=2}}}, '
                         'pulls={{id=3, start=50, logging=true}, {id=1, start=150, logging=true}, '
                         '{id=2, start=250, logging=false}}}')
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(fpl_export.main(["--list-snapshots", "--sv", path, "--logs", "unavailable.txt"]), 0)
        self.assertIn("#1  early  level 47  Dungeon  gear (complete): 2 pull(s), 1 with logging on", output.getvalue())
        self.assertIn("#2  later  level ?  ?  ? (spellbook unavailable, no auras listed): 0 pull(s)", output.getvalue())
        self.assertIn("Before the first complete snapshot: 1 pull(s), 1 with logging on.", output.getvalue())


class SlimSnapshots(unittest.TestCase):
    """Snap.slimOld removes the spellbook, bags, item links and tooltips, aura texts and talent descriptions from
    snapshots older than the newest keep_full_snapshots."""

    def test_a_slimmed_snapshot_is_not_exported_and_is_marked(self):
        snaps = [dict(id=1, time=100, complete=True, slim=True, stats={"s": 1}, header={"level": 47}),
                 dict(id=2, time=200, complete=True, stats={"s": 2}, header={"level": 48}, spellbook={"spells": [1]},
                      auras=[dict(name="Retribution Aura", spell_id=10300)])]
        with self.assertRaisesRegex(fpl_common.Stop, "snapshot #1 was slimmed by the addon"):
            fpl_sv.pick_snapshot(snaps, 1)
        self.assertEqual(fpl_sv.pick_snapshot(snaps)["id"], 2)
        out = io.StringIO()
        fpl_sv.list_snapshots(dict(snapshots=snaps, pulls=[]), out)
        self.assertIn("#1  ?  level 47  ?  ? (slimmed: tooltips, spellbook, bags and talent texts removed, can't be "
                      "exported)", out.getvalue())

    def test_the_default_pick_stops_on_a_slimmed_snapshot(self):
        # check of a1b4ac8..be14061, docs-5: the newest complete snapshot is slimmed when keep_full_snapshots
        # incomplete snapshots follow it
        snaps = [dict(id=1, time=100, complete=True, slim=True, stats={"s": 1}),
                 dict(id=2, time=200, complete=False, stats={"s": 2})]
        with self.assertRaisesRegex(fpl_common.Stop, r"the newest complete snapshot, #1, was slimmed by the addon.*"
                                             r"/fpl snapshot"):
            fpl_sv.pick_snapshot(snaps)

    def test_pulls_with_a_slimmed_snapshot_in_effect_say_so(self):
        # check of a1b4ac8..be14061, export-snapshots-4: the weapon and spell ranks of such a pull are unknown
        slim = dict(id=1, time=100, complete=True, slim=True, stats={"s": 1}, header={"level": 48},
                    equipped=[dict(slot=16, item_id=7, item_string="item:7")])
        whole = dict(id=2, time=300, complete=True, stats={"s": 2}, header={"level": 48}, spellbook={"spells": []},
                     equipped=[])
        a1, a2 = dict(id=1, start=150), dict(id=2, start=350)
        lp1 = dict(log="a", index=0, casts={}, _hits={"Holy Strike": [(80, 30, 31, 500)] * 3})
        lp2 = dict(log="a", index=1, casts={}, _hits={})
        fpl_logvalues.prepare_pulls([(a1, lp1), (a2, lp2)], [slim, whole], CONSTS, {})
        self.assertEqual(lp1["_snapshot"], 1)
        self.assertIn("snapshot #1, in effect for the pull, was slimmed by the addon", lp1["_no_weapon_why"])
        self.assertNotIn("_weapon", lp1)
        rank, why = lp1["_ranks"]["Holy Strike"]
        self.assertEqual(rank, "unverified")
        self.assertIn("snapshot #1, in effect for the pull, was slimmed by the addon", why)
        vs = fpl_sections.char_vs_pulls(whole, [], [(a1, lp1), (a1, lp1)] + [(a2, lp2)], CONSTS, {}, [slim, whole])
        self.assertIn("snapshot #1, in effect for 2 pulls, was slimmed by the addon: its item tooltips (the weapon's "
                      "damage and speed) and its spellbook are gone", vs["text"])
        self.assertNotIn("--snapshot 1", vs["text"])

    def archive_db(self, keep_texts=3000):
        tip = lambda text: [dict(l=text)]
        whole = dict(id=3, time=300, complete=True, stats={"s": 3}, header={"level": 48},
                     talents=dict(nodes=[dict(name="Holy Shield", rank=0), dict(name="Seal of Fury", rank=1)]),
                     spellbook={"spells": []}, equipped=[])
        slim = dict(id=2, time=200, complete=True, slim=True, stats={"s": 2}, header={"level": 48},
                    talents=dict(nodes=[dict(name="Seal of Fury", rank=1)]),
                    equipped=[dict(slot=16, item_string="item:7"), dict(slot=1, item_string="item:8")])
        texts = dict(
            item={"item:7#a": dict(item_string="item:7", lines=tip("Mace"), first=1, last=5),
                  "item:8#a": dict(item_string="item:8", lines=tip("Helm A"), first=1, last=3),
                  "item:8#b": dict(item_string="item:8", lines=tip("Helm B"), first=2, last=2)},
            spell={"10#a": dict(spell_id=10, name="Holy Strike", rank="Rank 3", lines=tip("Old"), first=1, last=1),
                   "10#b": dict(spell_id=10, name="Holy Strike", rank="Rank 3", lines=tip("Mid"), first=1, last=4),
                   "10#c": dict(spell_id=10, name="Holy Strike", rank="Rank 3", lines=tip("New"), first=2, last=2),
                   "11#a": dict(spell_id=11, name="Consecration", rank="Rank 2", lines=tip("Cons"), first=1, last=9),
                   "12#a": dict(spell_id=12, name="Holy Shield", rank="Rank 1", lines=tip("HS"), first=1, last=9),
                   "13#a": dict(spell_id=13, name="Seal of Fury", rank="Rank 1", lines=tip("SoF"), first=1, last=9),
                   "14#a": dict(spell_id=14, name="Later", rank="Rank 1", lines=tip("L"), first=3, last=9)})
        return dict(texts=texts, settings=dict(keep_texts=keep_texts)), [slim, whole]

    def test_restore_restricts_archive_to_observed_spell_ids(self):
        db, snaps = self.archive_db()
        snaps[0]["spell_ids"] = "11,12,14,99"
        fpl_sv.restore_slimmed(db, snaps)
        # 14 has only a future tooltip and 99 has none.
        self.assertEqual([s["spell_id"] for s in snaps[0]["spellbook"]["spells"]], [11, 12])

    def test_restore_gives_slimmed_snapshots_their_archived_texts(self):
        db, snaps = self.archive_db()
        got = fpl_sv.restore_slimmed(db, snaps)
        slim = snaps[0]
        tips = {i["item_string"]: i.get("tooltip") for i in slim["equipped"]}
        self.assertEqual(tips["item:7"], [dict(l="Mace")])           # one archived text covers #2
        self.assertIsNone(tips["item:8"])                             # two cover #2: left out
        book = {r["name"]: r for r in slim["spellbook"]["spells"]}
        self.assertEqual(book["Consecration"]["tooltip"], [dict(l="Cons")])
        self.assertEqual(book["Holy Strike"]["rank"], "Rank 3")
        self.assertNotIn("tooltip", book["Holy Strike"])               # "Mid" and "New" both cover #2
        self.assertNotIn("Holy Shield", book)                         # a talent spell #2's talents don't name
        self.assertIn("Seal of Fury", book)
        self.assertNotIn("Later", book)                               # first seen after #2
        self.assertTrue(slim["slim"])
        self.assertEqual(got[2], dict(items=1, items_of=2, spells=3, spell_tooltips=2))
        self.assertFalse(fpl_items.weapon_lost(slim, CONSTS))
        with self.assertRaisesRegex(fpl_common.Stop, "snapshot #2 was slimmed by the addon"):
            fpl_sv.pick_snapshot(snaps, 2)
        self.assertEqual(fpl_sv.restore_slimmed(db, snaps), {})           # once only
        self.assertIn("the export restored from the addon's text archive #2: 1 of 2 item tooltips, 3 spells",
                      fpl_sections.slimmed_snapshots(snaps)["note"])

    def test_a_checking_caller_accepts_a_slimmed_snapshot_with_every_tooltip_restored(self):
        db, snaps = self.archive_db()
        fpl_sv.restore_slimmed(db, snaps)
        with self.assertRaisesRegex(fpl_common.Stop, "snapshot #2 was slimmed"):
            fpl_sv.pick_snapshot(snaps, 2, restored=True)                  # item:8 has no tooltip
        snaps[0]["equipped"][1]["tooltip"] = [dict(l="Shield")]
        self.assertEqual(fpl_sv.pick_snapshot(snaps, 2, restored=True)["id"], 2)
        with self.assertRaisesRegex(fpl_common.Stop, "snapshot #2 was slimmed"):
            fpl_sv.pick_snapshot(snaps, 2)                                  # an export still refuses it

    def test_restore_after_pruning_trusts_only_texts_seen_at_the_snapshot(self):
        db, snaps = self.archive_db(keep_texts=3)
        fpl_sv.restore_slimmed(db, snaps)
        slim = snaps[0]
        self.assertIsNone(slim["equipped"][0].get("tooltip"))         # item:7 seen 1..5, maybe not at #2
        self.assertTrue(fpl_items.weapon_lost(slim, CONSTS))
        book = {r["name"]: r for r in slim["spellbook"]["spells"]}
        self.assertEqual(book["Holy Strike"]["tooltip"], [dict(l="New")])   # first and last seen at #2
        self.assertNotIn("Consecration", book)

    def test_a_restored_weapon_serves_the_pulls(self):
        db, snaps = self.archive_db()
        fpl_sv.restore_slimmed(db, snaps)
        lp = dict(log="a", index=0, casts={}, _hits={})
        fpl_logvalues.prepare_pulls([(dict(id=1, start=250), lp)], snaps, CONSTS, {})
        self.assertEqual(lp["_snapshot"], 2)
        self.assertNotIn("_no_weapon_why", lp)
        self.assertEqual(lp["_ranks"]["Holy Strike"], ("Rank 3", "snapshot #2"))

    def replay_db(self):
        """Snapshot #3 whole, #2 slimmed as the addon does it, and the text archive the addon kept for both."""
        tip = lambda *lines: [dict(l=t) for t in lines]
        helm = dict(slot=1, item_string="item:8", stats={"STAMINA": 10})
        fury = dict(spell_id=20, name="Seal of Fury", rank="Rank 5")
        whole = dict(id=3, time=300, complete=True, stats=dict(GetSpellBonusDamage=[0, 80]), header=dict(level=49),
                     auras=[dict(spell_id=50, name="Well Fed", tooltip=tip("Stamina increased by 10."))],
                     talents=dict(nodes=[dict(name="Redoubt", entry_id=7, rank=5, desc_rank="30% block")]),
                     spellbook=dict(spells=[dict(fury, tooltip=tip("Fury 30"), cost=[dict(cost=126, type=0)],
                                                 base_cd=[0, 1500])]),
                     equipped=[dict(helm, tooltip=tip("Helm", "Set: +100 Armor."))])
        slim = dict(id=2, time=200, complete=True, slim=True, stats=dict(GetSpellBonusDamage=[0, 70]),
                    header=dict(level=49), spell_ids="20,21", auras=[dict(spell_id=50, name="Well Fed")],
                    talents=dict(nodes=[dict(name="Redoubt", entry_id=7, rank=5)]), equipped=[dict(helm)])
        one = dict(id=1, time=100, complete=True, slim=True, stats=dict(GetSpellBonusDamage=[0, 60]),
                   header=dict(level=49), talents=dict(nodes=[dict(name="Redoubt", entry_id=7, rank=5)]))
        texts = dict(
            item={"a": dict(item_string="item:8", lines=tip("Helm", "Set:"), first=1, last=3),
                  "b": dict(item_string="item:8", lines=tip("Helm", "Set: +100 Armor."), first=2, last=3)},
            aura={"a": dict(spell_id=50, name="Well Fed", lines=tip("Stamina increased by 10."), first=1, last=3)},
            talent={"a": dict(entry_id=7, rank=5, name="Redoubt", desc_rank="30% block", first=1, last=3)},
            spell={"a": dict(spell_id=20, name="Seal of Fury", rank="Rank 5", lines=tip("Fury 25"), first=1, last=2),
                   "b": dict(spell_id=20, name="Seal of Fury", rank="Rank 5", lines=tip("Fury 30"), first=2, last=3),
                   "c": dict(spell_id=21, name="Holy Strike", rank="Rank 6", lines=tip("15 Mana", "Strike 40"),
                             first=1, last=2),
                   "d": dict(spell_id=21, name="Holy Strike", rank="Rank 6", lines=tip("15 Mana", "Strike 41"),
                             first=1, last=2)})
        return dict(texts=texts, settings=dict(keep_texts=3000)), [one, slim, whole]

    def test_fill_for_replay_completes_a_slimmed_sheet_from_the_archive(self):
        db, snaps = self.replay_db()
        fpl_sv.restore_slimmed(db, snaps)
        slim = snaps[1]
        self.assertIsNone(slim["equipped"][0].get("tooltip"))            # two versions cover #2
        got = fpl_sv.fill_for_replay(db, snaps, slim)
        self.assertEqual(slim["equipped"][0]["tooltip"], [dict(l="Helm"), dict(l="Set: +100 Armor.")])   # longest
        self.assertEqual(slim["auras"][0]["tooltip"], [dict(l="Stamina increased by 10.")])
        self.assertEqual(slim["talents"]["nodes"][0]["desc_rank"], "30% block")
        book = {s["name"]: s for s in slim["spellbook"]["spells"]}
        # Fury: "Fury 30" was first seen at #2 (70 spell power); Strike: neither version was first seen at #2's power.
        self.assertEqual(book["Seal of Fury"]["tooltip"], [dict(l="Fury 30")])
        self.assertNotIn("tooltip_inferred", book["Seal of Fury"])
        self.assertTrue(book["Holy Strike"]["tooltip_inferred"])
        self.assertEqual(book["Holy Strike"]["tooltip_sp"], 60)
        self.assertEqual(book["Holy Strike"]["strike_talent"], 1.0)      # no Sacred Arbiter at the snapshot it is from
        self.assertEqual(book["Seal of Fury"]["cost"], [dict(cost=126, type=0)])          # same spell ID, whole #3
        self.assertEqual(book["Holy Strike"]["cost"][0]["cost"], 15)                      # from the tooltip
        self.assertEqual(got["items_covering"], 1)
        self.assertEqual(fpl_sv.pick_snapshot(snaps, 2, restored=True)["id"], 2)
        with self.assertRaisesRegex(fpl_common.Stop, "snapshot #2 was slimmed"):
            fpl_sv.pick_snapshot(snaps, 2)                                     # an export without --restored refuses it
        self.assertIsNone(fpl_sv.fill_for_replay(db, snaps, snaps[2]))        # a whole snapshot is left alone

    def test_fill_for_replay_needs_every_equipped_item_in_the_archive(self):
        db, snaps = self.replay_db()
        snaps[1]["equipped"].append(dict(slot=2, item_string="item:9"))
        self.assertIsNone(fpl_sv.fill_for_replay(db, snaps, snaps[1]))

    def test_the_export_names_slimmed_snapshots(self):
        # check of a1b4ac8..be14061 (f3a9f7c): only the printout named them, and only for the coefficients
        snaps = [dict(id=1, complete=True, slim=True), dict(id=2, complete=True, slim=True), dict(id=3, complete=True),
                 dict(id=4, complete=False, slim=True)]
        self.assertEqual(fpl_sections.slimmed_snapshots(snaps), dict(
            ids=[1, 2], note="the addon has slimmed snapshots #1, #2: their spell tooltips are gone, so the tooltip "
                             "coefficients, the damage bases and their level shifts use only the other snapshots"))
        self.assertIsNone(fpl_sections.slimmed_snapshots(snaps[2:]))


class UnreadAuras(unittest.TestCase):
    """A snapshot that lists no aura while its stats show buffs: the addon keeps only the auras it could read."""

    def snap(self, i, auras, t, hp=4644, speed=1.652, mana=2288):
        return dict(id=i, time=t, complete=True, header=dict(level=48), auras=auras,
                    stats=dict(UnitHealthMax=hp, UnitAttackSpeed=speed, UnitPowerMax=mana))

    def test_evidence(self):
        wb = [dict(spell_id=16609, name="Warchief's Blessing")]
        listed, empty = self.snap(11, wb, 100), self.snap(12, [], 200)
        weapon = dict(speed=1.9)
        why = fpl_char.unread_aura_evidence(empty, [listed, empty], CONSTS, {}, weapon)
        self.assertEqual(len(why), 2)
        self.assertIn("its attack speed 1.652 s is faster than the main-hand weapon's 1.9 s", why[0])
        self.assertIn("the same as snapshot #11's, which listed Warchief's Blessing", why[1])
        self.assertEqual(fpl_char.unread_aura_evidence(listed, [listed, empty], CONSTS, {}, weapon),
                         [], "it lists an aura")
        bare = self.snap(13, [], 300, hp=4344, speed=1.9, mana=2033)
        self.assertEqual(fpl_char.unread_aura_evidence(bare, [listed, empty, bare], CONSTS, {}, weapon), [],
                         "no auras, the weapon's speed, and stats no buffed snapshot had: unbuffed")
        no_effect = self.snap(14, [dict(spell_id=None, name="Find Minerals")], 400)
        self.assertEqual(fpl_char.unread_aura_evidence(self.snap(15, [], 500), [no_effect], CONSTS, {}, None), [],
                         "the same stats as a snapshot whose auras change nothing")

    def test_your_own_stat_buffs_count(self):
        # check of a1b4ac8..be14061, export-snapshots-2: alone, your own Blessing of Kings is the usual unread aura
        kings = self.snap(13, [dict(spell_id=20217, name="Blessing of Kings", mine=True),
                               dict(spell_id=7294, name="Retribution Aura", mine=True)], 100, speed=1.9)
        empty = self.snap(16, [], 200, speed=1.9)
        why = fpl_char.unread_aura_evidence(empty, [kings, empty], CONSTS, {}, dict(speed=1.9))
        self.assertEqual(why, ["its recorded stats are the same as snapshot #13's, which listed Blessing of Kings"])

    def test_a_twin_with_an_unknown_aura_still_counts(self):
        # check of a1b4ac8..be14061 (c5ab05c): a snapshot with the same stats was skipped when one of its auras
        # wasn't in constants.yaml, though the others are known
        kings = self.snap(13, [dict(spell_id=20217, name="Blessing of Kings", mine=True),
                               dict(spell_id=999999, name="Unknown Buff")], 100, speed=1.9)
        empty = self.snap(16, [], 200, speed=1.9)
        why = fpl_char.unread_aura_evidence(empty, [kings, empty], CONSTS, {}, dict(speed=1.9))
        self.assertEqual(why, ["its recorded stats are the same as snapshot #13's, which listed Blessing of Kings"])

    def test_buffs_the_recorded_stats_dont_show_dont_count(self):
        # check of a1b4ac8..be14061, export-snapshots-3: resistances and periodic mana aren't among the recorded stats
        group = self.snap(1, [dict(spell_id=7294, name="Retribution Aura", mine=True),
                              dict(spell_id=10957, name="Shadow Protection"), dict(spell_id=10491, name="Mana Spring")],
                          100, speed=1.9)
        empty = self.snap(2, [], 200, speed=1.9)
        self.assertEqual(fpl_char.unread_aura_evidence(empty, [group, empty], CONSTS, {}, dict(speed=1.9)), [])

    def test_an_oil_the_snapshot_carries_itself_doesnt_count(self):
        # check of a1b4ac8..be14061, export-snapshots-3: the oil is on both weapons' tooltips, so it is no unread aura
        def oiled(i, auras, t):
            s = self.snap(i, auras, t, speed=1.9)
            s["equipped"] = [dict(slot=16, name="Sword", tooltip=[dict(l="Sword"),
                                                                  dict(l="Lesser Wizard Oil", v_left="(27 min)")])]
            return s
        listed, empty = oiled(1, [dict(spell_id=7294, name="Retribution Aura", mine=True)], 100), oiled(2, [], 200)
        self.assertEqual(fpl_char.unread_aura_evidence(empty, [listed, empty], CONSTS, {}, dict(speed=1.9)), [])
        del empty["equipped"]                       # without the oil of its own, the same stats need the oil
        self.assertEqual(fpl_char.unread_aura_evidence(empty, [listed, empty], CONSTS, {}, dict(speed=1.9)),
                         ["its recorded stats are the same as snapshot #1's, which listed Lesser Wizard Oil"])


def at(iso):
    return fpl_sv.epoch_of(iso)


class Patches(unittest.TestCase):
    """constants.yaml's patches: a patch that lists keys bounds the default selection like a gear change."""
    CONSTS = dict(CONSTS, model_logs_until="2026-12-02T00:00", patches=[
        dict(date="2026-12-04", name="first wave", keys=["C_SOF", "IMP_RF"]),
        dict(date="2026-12-07", name="second wave", keys=[])])
    ARGS = types.SimpleNamespace(since=None, until=None, instance=None)

    def snap(self, sid, iso):
        return dict(id=sid, time=at(iso), date=iso, complete=True, header=dict(level=47),
                    equipped=[dict(slot=1, item_id=7)])

    def db(self):
        return dict(pulls=[dict(id=i, start=at(iso)) for i, iso in
                           ((1, "2026-12-03T20:00"), (2, "2026-12-05T20:00"), (3, "2026-12-08T20:00"))])

    def test_dates(self):
        self.assertEqual(fpl_sv.patch_time(dict(date="2026-12-04")), at("2026-12-04T00:00"))
        self.assertEqual(fpl_sv.patch_time(dict(date="2026-12-07T10:30")), at("2026-12-07T10:30"))
        self.assertEqual([p["name"] for t, p in fpl_sv.keyed_patches(self.CONSTS)], ["first wave"])
        self.assertEqual([p["name"] for t, p in fpl_sv.keyed_patches(CONSTS)], ["class tuning, first wave"])

    def test_latest_snapshot_takes_the_pulls_after_the_last_patch(self):
        snaps = [self.snap(1, "2026-12-03T12:00"), self.snap(2, "2026-12-05T12:00")]
        sel, rule = fpl_sv.select_pulls(self.db(), snaps, snaps[1], self.ARGS, self.CONSTS)
        self.assertEqual([p["id"] for p in sel], [2, 3])            # the second wave lists no keys: no boundary
        self.assertIn("since the last patch that changed values measured from the logs: first wave (2026-12-04)", rule)
        sel, rule = fpl_sv.select_pulls(self.db(), snaps[:1], snaps[0], self.ARGS, self.CONSTS)
        self.assertEqual([p["id"] for p in sel], [2, 3])            # also when the snapshot is older than the patch

    def test_older_snapshot_stops_at_the_next_patch(self):
        snaps = [self.snap(1, "2026-12-03T12:00"), self.snap(2, "2026-12-05T12:00")]
        sel, rule = fpl_sv.select_pulls(self.db(), snaps, snaps[0], self.ARGS, self.CONSTS)
        self.assertEqual([p["id"] for p in sel], [1])
        self.assertIn("until the next patch: first wave (2026-12-04)", rule)

    def test_since_across_a_patch_is_reported(self):
        snaps = [self.snap(2, "2026-12-05T12:00")]
        args = types.SimpleNamespace(since="2026-12-03T00:00", until=None, instance=None)
        sel, rule = fpl_sv.select_pulls(self.db(), snaps, snaps[0], args, self.CONSTS)
        self.assertEqual([p["id"] for p in sel], [1, 2, 3])
        self.assertEqual([p["name"] for p in fpl_sv.patches_spanned(sel, self.CONSTS)], ["first wave"])
        self.assertEqual(fpl_sv.patches_spanned(sel[1:], self.CONSTS), [])

    def test_model_values_older_than_a_patch(self):
        pulls = self.db()["pulls"]
        self.assertEqual([p["name"] for p in fpl_sv.model_predates(pulls[1:], self.CONSTS)], ["first wave"])
        self.assertEqual(fpl_sv.model_predates(pulls[:1], self.CONSTS), [])  # the pulls are older than the patch
        self.assertEqual(fpl_sv.model_predates(pulls, dict(self.CONSTS, model_logs_until="2026-12-06T00:00")), [])
        self.assertEqual(fpl_sv.model_predates(pulls, CONSTS), [])  # the real file: nothing since 6 Dec

    def test_diff_marks_them(self):
        model = types.SimpleNamespace(CHAR={}, FIGHT={}, TALENTS={"IMP_RF": 0.09},
                                      ASSUMPTIONS={"C_SOF": 0.1, "C_JOF": 0.36})
        pre = [fpl_sv.patch_brief(self.CONSTS["patches"][0])]
        export = {"CHAR": {"recorded": {}}, "FIGHT": {}, "TALENTS": {"IMP_RF": dict(value=0.12, source="tooltip")},
                  "ASSUMPTIONS": {"C_SOF": dict(value=0.0878, source="pulls:n=17", se=0.0129),
                                  "C_JOF": dict(value=0.38, source="pulls:n=17", se=0.0169)},
                  "checks": {"patches": dict(model_logs_until="2026-12-02T00:00", model_predates=pre)}}
        rows = {r[1]: r for r in fpl_build.diff_rows(export, model, 1e-7)}
        self.assertEqual(rows["IMP_RF"][6], "*P")
        self.assertEqual(rows["C_SOF"][6], "P")       # within its standard error, but measured before the patch
        self.assertEqual(rows["C_JOF"][6], "*")
        buf = io.StringIO()
        fpl_build.print_diff(list(rows.values()), buf, export["checks"]["patches"])
        self.assertIn("2 flagged.", buf.getvalue())
        self.assertIn("P = the model's value was measured before a patch changed it", buf.getvalue())
        self.assertIn("first wave (2026-12-04): C_SOF, IMP_RF", buf.getvalue())


class RighteousFury(unittest.TestCase):
    def test_tooltip(self):
        m = fpl_sections.RF_TEXT.search("Increases all threat generated by 80%, and all threat "
                                        "generated by your Holy attacks by "
                              "an additional 90%.  Lasts 30 min.")
        self.assertEqual(m.groups(), ("80", "90"))

    def rows(self, ratio, n, base=200, armor=4000, level=45, stamp=15, observed=None, segment_start=None, creed=False):
        f = 1 - armor / (armor + 400 + 85 * level)
        return [(base * f * ratio, base, armor, level, stamp, observed, segment_start, creed)] * n

    def test_reduction_split_by_the_buff_at_the_pull_start(self):
        lp_up, lp_down = dict(_taken=self.rows(0.88, 30) + self.rows(0.5, 3, base=30)), dict(_taken=self.rows(1.0, 20))
        pairs = [(dict(id=1, start=10, buffs=[25780, 2791]), lp_up),
                 (dict(id=2, start=10, buffs=[25780]), lp_up),           # one log pull, twice
                 (dict(id=3, start=10, buffs=[2791]), lp_down), (dict(id=4, buffs=[25780]), None)]
        r = fpl_sections.rf_mitigation(pairs, CONSTS, {25780: dict(name="Righteous Fury")}, 0.12)
        self.assertEqual(r["with_rf"]["n"], 30)  # counted once; swings under 40 before mitigation out
        self.assertAlmostEqual(r["with_rf"]["ratio"], 0.88, places=4)
        self.assertAlmostEqual(r["with_rf"]["reduction"], 0.12, places=4)
        self.assertAlmostEqual(r["without_rf"]["ratio"], 1.0, places=4)
        self.assertEqual((r["pulls"], r["pulls_without_rf"]), (3, [3]))
        self.assertIn("tooltip says 12%", r["note"])

    def test_swings_under_iron_creed_are_compared_apart(self):
        # 9 Dec, Iron Creed 1/3: 0.8645 of the armor formula with its aura up, 0.882 with Righteous Fury alone
        lp = dict(_taken=self.rows(0.882, 30) + self.rows(0.8645, 20, creed=True))
        r = fpl_sections.rf_mitigation([(dict(id=1, start=10, buffs=[25780]), lp)], CONSTS, {}, 0.12)
        self.assertEqual((r["with_rf"]["n"], r["with_iron_creed"]["n"]), (30, 20))
        self.assertAlmostEqual(r["with_rf"]["reduction"], 0.118, places=4)
        self.assertAlmostEqual(r["with_iron_creed"]["own_reduction"], 1 - 0.8645 / 0.882, places=4)
        self.assertIn("Iron Creed takes off 2.0%", r["note"])

    def test_iron_creed_without_righteous_fury_is_a_plain_swing(self):
        lp = dict(_taken=self.rows(1.0, 4, creed=True))
        r = fpl_sections.rf_mitigation([(dict(id=1, start=10, buffs=[]), lp)], CONSTS, {}, 0.12)
        self.assertEqual(r["without_rf"]["n"], 4)
        self.assertNotIn("with_iron_creed", r)

    def test_aura_changes_before_and_within_native_pull_override_earlier_addon_read(self):
        lp = dict(t0=12, _taken=self.rows(1.00, 2, stamp=12, observed=(11, False)) +
                                 self.rows(0.88, 4, stamp=15, observed=(14, True)))
        r = fpl_sections.rf_mitigation([(dict(id=1, start=10, buffs=[25780]), lp)], CONSTS, {}, 0.12)
        self.assertEqual(r["with_rf"]["n"], 4)
        self.assertEqual(r["without_rf"]["n"], 2)
        self.assertEqual(r["native_state_swings"], 6)

    def test_cached_age_and_future_read_are_applied_at_observation_time(self):
        lp = dict(_taken=self.rows(1.00, 2, stamp=8, observed=(6, False)) +
                         self.rows(1.00, 2, stamp=8) +
                         self.rows(0.88, 4, stamp=10) +
                         self.rows(1.00, 2, stamp=12, observed=(11, False)))
        pull = dict(id=1, start=13, buffs=[25780], buffs_source="cache", buffs_age_s=4)
        r = fpl_sections.rf_mitigation([(pull, lp)], CONSTS, {}, 0.12)
        self.assertEqual(r["with_rf"]["n"], 4)
        self.assertEqual(r["without_rf"]["n"], 4)
        self.assertEqual(r["unresolved_state_swings"], 2)

    def test_new_log_segment_invalidates_earlier_addon_read(self):
        lp = dict(_taken=self.rows(0.88, 2, stamp=15, segment_start=12) +
                         self.rows(1.00, 2, stamp=17, observed=(16, False), segment_start=12))
        r = fpl_sections.rf_mitigation([(dict(id=1, start=10, buffs=[25780]), lp)], CONSTS, {}, 0.12)
        self.assertNotIn("with_rf", r)
        self.assertEqual(r["without_rf"]["n"], 2)
        self.assertEqual(r["unresolved_state_swings"], 2)

    def test_later_aura_in_an_out_of_order_record_cannot_label_an_earlier_swing(self):
        lp = dict(_taken=self.rows(1.0, 2, stamp=10, observed=(11, True)))
        r = fpl_sections.rf_mitigation([(dict(id=1, start=9, buffs=[]), lp)], CONSTS, {}, 0.12)
        self.assertEqual(r["without_rf"]["n"], 2)
        self.assertEqual(r["native_state_swings"], 0)

    def test_native_aura_can_resolve_missing_or_conflicting_addon_state(self):
        unknown = dict(_taken=self.rows(0.88, 2, observed=(12, True)))
        mixed = dict(log="a", index=2, _taken=self.rows(0.88, 2, observed=(9, True)) +
                                             self.rows(1.00, 2, observed=(13, False)))
        pairs = [(dict(id=1, start=10, buffs_source="unknown"), unknown),
                 (dict(id=2, start=10, buffs=[25780]), mixed), (dict(id=3, start=10, buffs=[]), mixed)]
        r = fpl_sections.rf_mitigation(pairs, CONSTS, {}, 0.12)
        self.assertEqual(r["with_rf"]["n"], 2)
        self.assertEqual(r["without_rf"]["n"], 2)
        self.assertEqual(r["unresolved_state_swings"], 2)

    def test_unknown_buffs_excluded_from_armor_comparison(self):
        lp = dict(_taken=self.rows(1.0, 20))
        pairs = [(dict(id=i, buffs=[], buffs_source=source), lp)
                 for i, source in enumerate(("unknown", "cache"), 1)]
        r = fpl_sections.rf_mitigation(pairs, CONSTS, {}, 0.12)
        self.assertEqual(r["pulls_unknown_rf"], [1, 2])
        self.assertEqual(r["pulls_without_rf"], [])
        self.assertNotIn("without_rf", r)

    def test_overlapping_addon_pulls_with_conflicting_rf_cannot_label_the_log_window(self):
        lp = dict(log="example.txt", index=1, _taken=self.rows(0.9, 20))
        pairs = [(dict(id=1, start=10, buffs=[25780]), lp), (dict(id=2, start=10, buffs=[]), lp)]
        for order in (pairs, reversed(pairs)):
            report = fpl_sections.rf_mitigation(order, CONSTS, {}, 0.12)
            self.assertEqual(report["mixed_log_pulls"], [dict(log="example.txt", index=1)])
            self.assertNotIn("with_rf", report)
            self.assertNotIn("without_rf", report)


class BossSheetCheck(unittest.TestCase):
    def test_sparse_sheet_does_not_assign_another_stat_or_compare_hidden_armor(self):
        snap = dict(id=4, stats={"UnitStat": {1: [150], 3: {2: 284}, 4: {1: 75, 3: 5}}})
        boss = dict(index=1, encounter_id=12, name="Boss", start="2026-12-06T23:56",
                    combatant={"stats": {"strength": 152, "stamina": 300}, "armor": 4504})
        result = fpl_logs.boss_sheet_check([dict(log="a", index=1, _boss_encounters=[boss])],
                                     snap, {"ARMOR": {"value": "<secret>"}})
        self.assertEqual(result["sheet"], dict(strength=None, agility=None, stamina=284,
                                               intellect=None, spirit=None, armor=None))
        self.assertEqual(result["encounters"][0]["difference_from_sheet"], {"stamina": 16})

    def test_groups_matched_pulls_and_keeps_advanced_readings_separate(self):
        snap = dict(id=4, stats={"UnitStat": [[0, n] for n in (179, 73, 284, 81, 126)]})
        player = dict(stats={"strength": 179, "agility": 73, "stamina": 325, "intellect": 81, "spirit": 126},
                      armor=4504)
        boss = dict(index=2, encounter_id=12, name="Boss", start="2026-12-06T23:56", combatant=player,
                    me_at_start={"hp_max": 5366, "sp": 89}, me_at_start_age_s=2.3)
        missing = dict(boss, index=3, name="Another boss", start="2026-12-07T00:12",
                       combatant=None, me_at_start=None, me_at_start_age_s=None)
        pulls = [dict(log="log-a", index=7, _boss_encounters=[boss]),
                 dict(log="log-a", index=8, _boss_encounters=[boss, missing]), dict(log="log-a", index=9)]
        result = fpl_logs.boss_sheet_check(pulls, snap, {"ARMOR": {"value": 4504}})
        first, second = result["encounters"]
        self.assertEqual(first["selected_log_pulls"], [7, 8])
        self.assertEqual(first["difference_from_sheet"]["stamina"], 41)
        self.assertEqual(first["preceding_advanced"]["sp"], 89)
        self.assertEqual(first["advanced_age_s"], 2.3)
        self.assertNotIn("sp", first["combatant_stats"])
        self.assertEqual(second["difference_from_sheet"], {})


class StartMana(unittest.TestCase):
    def lp(self, start, age, first=None, first_cast=None):
        return dict(mana=dict(max=2000, start=start, start_age_s=age, first_cast=first_cast), _mana_first=first)

    def test_fresh_reading(self):
        v, src = fpl_logvalues.start_mana(self.lp(1000, 0.0, first=(1500, 2000, 0.2)), 1.0)
        self.assertEqual(v, 0.5)
        self.assertEqual(src, "the last reading before the pull")

    def test_stale_reading_gives_way_to_the_first_in_the_pull(self):
        v, src = fpl_logvalues.start_mana(self.lp(216, 20.2, first=(450, 2000, 0.0)), 1.0)
        self.assertEqual(v, 0.225)
        self.assertIn("20.2 s old", src)

    def test_then_the_first_cast(self):
        v, src = fpl_logvalues.start_mana(self.lp(216, 20.2, first_cast=900), 1.0)
        self.assertEqual(v, 0.45)
        self.assertIn("first cast", src)

    def test_optional_start_spell_power_preserves_reading_source_and_age(self):
        log = dict(me_at_start=dict(sp=89), mana=dict(start_age_s=8.2))
        self.assertEqual(fpl_logvalues.pull_spell_power([dict(id=1)], log), dict(addon=[], log_sp=89, log_age_s=8.2))
        self.assertIsNone(fpl_logvalues.pull_spell_power([dict(id=1)], {}))
        report = fpl_logvalues.pull_spell_power([dict(id=1), dict(id=2, holy_sp=0, holy_sp_source="live"),
                                      dict(id=3, holy_sp=67, holy_sp_source="cache", holy_sp_age_s=0.3)], log)
        self.assertEqual(report, dict(addon=[dict(addon_id=2, holy_sp=0, source="live", age_s=None),
                                             dict(addon_id=3, holy_sp=67, source="cache", age_s=0.3)],
                                      log_sp=89, log_age_s=8.2))


class ChooseCoefs(unittest.TestCase):
    MODEL = fpl_build.load_model()

    def tip(self, coef, se, values):
        return dict(coef=coef, coef_se=se, n_sp=2, scope="level 47",
                    points=[dict(level=47, sp=sp, values=[v]) for sp, v in zip((67, 83), values)])

    def probe(self, name, coef, se, rng=16, hits=300):
        return {f"{name}|fit_coef": coef, f"{name}|fit_se": se, f"{name}|sp_range": rng, f"{name}|hits": hits}

    def test_rules(self):
        tips = {"Retribution Aura": self.tip(0.0, 0.0255, (16, 16)), "Seal of Fury": self.tip(0.0625, 0.0255, (26, 27)),
                "Holy Shield": self.tip(0.0625, 0.0255, (94, 95))}
        probe = {**self.probe("Retribution Aura", 0.0587, 0.0014), **self.probe("Seal of Fury", 0.0913, 0.0077),
                 **self.probe("Holy Shield", 0.05, 0.05), **self.probe("Consecration", 0.05, 0.005)}
        out = fpl_sections.choose_coefs(tips, probe, CONSTS, self.MODEL)
        ret, sof = out["Retribution Aura"], out["Seal of Fury"]
        self.assertEqual((ret["source"], ret["value"]), ("log", 0.0587))          # 2.3 se apart: the log
        self.assertIn("doesn't move with spell power", ret["note"])
        w1, w2 = 1 / 0.0077 ** 2, 1 / 0.0255 ** 2
        self.assertEqual(sof["source"], "log+tooltip")                            # 1.1 se apart: combined
        self.assertAlmostEqual(sof["value"], (w1 * 0.0913 + w2 * 0.0625) / (w1 + w2))
        self.assertAlmostEqual(sof["se"], math.sqrt(1 / (w1 + w2)))
        self.assertEqual(out["Holy Shield"]["source"], "tooltip")                 # log fit not resolved
        self.assertEqual(out["Consecration"]["source"], "log")                    # no tooltip slope
        self.assertEqual(out["Holy Strike"]["source"], "model")                   # neither

    def test_bootstrap_error_controls_agreement_weight_and_reported_error(self):
        name = "Seal of Fury"
        tips = {name: self.tip(0.0625, 0.012, (26, 27))}
        probe = self.probe(name, 0.0913, 0.005)
        self.assertEqual(fpl_sections.choose_coefs(tips, probe, CONSTS, self.MODEL)[name]["source"], "log")
        result = fpl_sections.choose_coefs(tips, probe, CONSTS, self.MODEL, {f"{name}|fit_coef": 0.015})[name]
        self.assertEqual(result["source"], "log+tooltip")
        w_log, w_tip = 1 / 0.015 ** 2, 1 / 0.012 ** 2
        self.assertAlmostEqual(result["value"], (w_log * 0.0913 + w_tip * 0.0625) / (w_log + w_tip))
        self.assertAlmostEqual(result["se"], math.sqrt(1 / (w_log + w_tip)))
        self.assertIn("0.0913 +/- 0.0150", result["note"])


class Ranks(unittest.TestCase):
    SNAPS = [dict(id=1, spellbook=dict(spells=[dict(name="Holy Shield", rank="Rank 1", spell_id=20925)])),
             dict(id=2, spellbook=dict(spells=[dict(name="Holy Shield", rank="Rank 2", spell_id=20927)]))]

    def test_cast_ids_name_the_rank(self):
        rank_of = fpl_logvalues.spell_ranks(self.SNAPS)
        lp = dict(casts={"Holy Shield": dict(ids=[20927])})
        self.assertEqual(fpl_logvalues.pull_ranks(lp, self.SNAPS[0], CONSTS, rank_of)["Holy Shield"],
                         ("Rank 2", "cast in the pull"))
        self.assertEqual(fpl_logvalues.pull_ranks(dict(casts={}), self.SNAPS[0], CONSTS, rank_of)["Holy Shield"],
                         ("Rank 1", "snapshot #1"))

    def test_lower_ranks_in_a_single_snapshot_are_available(self):
        snap = dict(id=2, spellbook=dict(spells=[s["spellbook"]["spells"][0] for s in self.SNAPS]))
        ranks = fpl_logvalues.spell_ranks([snap])
        for ids, expected in (([20925], "Rank 1"), ([20925, 20927], "mixed: Rank 1, Rank 2"),
                              ([20925, 1], "unverified")):
            with self.subTest(ids=ids):
                lp = dict(casts={"Holy Shield": dict(ids=ids)})
                self.assertEqual(fpl_logvalues.pull_ranks(lp, snap, CONSTS, ranks)["Holy Shield"][0], expected)

    def test_earliest_log_pull_cannot_inherit_a_future_snapshot(self):
        snap = dict(self.SNAPS[0], complete=True, time=101, stats={"known": 1})
        early = dict(t0=99, casts={})
        fpl_logvalues.prepare_pulls([(dict(start=100, buffs=[]), early)], [snap], CONSTS, {})
        self.assertNotIn("_snapshot", early)
        self.assertNotIn("_weapon", early)
        self.assertEqual(early["_ranks"]["Holy Shield"][0], "unverified")
        early_cast = dict(t0=99, casts={"Holy Shield": dict(ids=[20925])})
        fpl_logvalues.prepare_pulls([(dict(start=100, buffs=[]), early_cast)], [snap], CONSTS, {})
        self.assertEqual(early_cast["_ranks"]["Holy Shield"], ("Rank 1", "cast in the pull"))


class LogValues(unittest.TestCase):
    def test_extra_target_consecration_samples_are_distinct_from_full_ticks(self):
        p = self.pull(_hits={"Consecration": [(67, 19, 20, None), (67, 5, 6, None), (67, 4, 5, None)]})
        ab = dict(hits=3, crits=0, misses={}, crit_pct=0, miss_pct=0)
        lv = self.run_lv([p], dict(combat_s=10, abilities={"Consecration": ab}, casts={}), cons_split=12)
        self.assertEqual((lv["Consecration|hits"], lv["Consecration|other_n"], lv["Consecration|other_mean"]),
                         (1, 2, 5.5))

    """log_values on hand-made pulls, with the parser's summary replaced by a made-up one."""

    def pull(self, **kw):
        p = dict(duration_s=50.0, incoming_melee={}, outgoing_white=dict(outcomes={}), extra_attacks={}, abilities={},
                 attackers={}, incoming_landed=[], mana=dict(start=1000, max=2000, start_age_s=0.0, first_cast=None),
                 _hits={})
        p.update(kw)
        return p

    def run_lv(self, pulls, summary, **ctx):
        old = combat_summary.summarize
        combat_summary.summarize = lambda pulls, consts: summary
        try:
            return fpl_logvalues.log_values(pulls, CONSTS, dict(n_mobs=1, **ctx))
        finally:
            combat_summary.summarize = old

    def test_rates_without_a_denominator_are_not_measured(self):
        # like Hammer of Justice on the Zul'Farrak run: one cast, immune, so the parser's crit rate is NaN
        jdg = dict(hits=0, crits=0, misses={"IMMUNE": 1}, miss_pct=100.0, crit_pct=float("nan"))
        lv = self.run_lv([self.pull()], dict(combat_s=100.0, abilities={"Judgement of Fury": jdg}, casts={}))
        self.assertIsNone(lv["JUDGE_CRIT"])
        self.assertEqual(lv["JUDGE_MISS"], 100.0)
        safe = fpl_logvalues.json_safe({"a": [float("nan"), 1.5, (float("inf"), "x")],
                                        "b": {"c": float("-inf")}, 2: True})
        self.assertEqual(safe, {"a": [None, 1.5, [None, "x"]], "b": {"c": None}, 2: True})
        json.dumps(safe, allow_nan=False)

    def test_a_block_hidden_by_a_full_absorb_counts_as_a_block(self):
        spike = dict(hits=6, crits=0, misses={}, miss_pct=0.0, crit_pct=0.0, mean_hit=18)
        p = self.pull(incoming_melee={"none": {"block_partial": 3, "block_absorbed": 1, "absorb_full": 2, "hit": 4},
                                      "hs": {"block_full": 1, "crit_blocked": 1}})
        lv = self.run_lv([p], dict(combat_s=100.0, abilities={"Mithril Shield Spike": spike}, casts={}))
        self.assertEqual((lv["blocks"], lv["SPIKE_PER_BLOCK"]), (6, 1.0))

    def test_the_share_from_behind_and_the_front_block_bonuses_come_from_the_placed_swings(self):
        every = {"hs": dict(n=240, blocks=74, bonus_pct=24.0, bonus_se_pct=3.2)}
        front = {"hs": dict(n=200, blocks=74, bonus_pct=30.5, bonus_se_pct=3.6), "none": dict(n=300, blocks=20)}
        arc = dict(front=dict(n=430), behind=dict(n=70), placed=500, behind_share_pct=14.0, behind_share_se_pct=1.55)
        lv = self.run_lv([self.pull()], dict(combat_s=100.0, abilities={}, casts={}, block_by_state=every,
                                             block_by_state_front=front, incoming_arc=arc))
        self.assertEqual((lv["BEHIND"], lv["BEHIND|n"]), (0.14, 500))
        self.assertAlmostEqual(lv["BEHIND|se"], 0.0155)
        self.assertEqual((lv["HS_BLOCK"], lv["HS_BLOCK|n"]), (0.305, 200))
        self.assertNotIn("REDOUBT", lv)
        # pulls parsed without positions: no share, and no bonus over swings that include the ones from behind
        lv = self.run_lv([self.pull()], dict(combat_s=100.0, abilities={}, casts={}, block_by_state=every,
                                             block_by_state_front={}, incoming_arc={}))
        self.assertNotIn("BEHIND", lv)
        self.assertNotIn("HS_BLOCK", lv)

    def test_block_bonuses_are_the_talents_own_with_the_pulls_as_a_check(self):
        shield = "Increases chance to block by 30% for 10 sec, and deals 71 Holy damage for each attack blocked."
        redoubt = "Damaging melee attacks against you have a 10% chance to increase your chance to block by 18%."
        lv = {"HS_BLOCK": 0.312, "HS_BLOCK|se": 0.017, "HS_BLOCK|n": 949, "REDOUBT": 0.21,
              "REDOUBT|se": 0.03, "REDOUBT|n": 400}
        t = fpl_sections.talent_values({"Holy Shield": (1, shield), "Redoubt": (3, redoubt)}, {}, lv, {}, 12)
        self.assertEqual((t["HS_BLOCK"]["value"], t["HS_BLOCK"]["source"]), (0.30, "tooltip"))
        self.assertIn("give 0.312 +/- 0.017 (n 949)", t["HS_BLOCK"]["note"])
        self.assertEqual((t["REDOUBT"]["value"], t["REDOUBT"]["source"]), (0.18, "tooltip"))
        # a snapshot without the talents' texts: the pulls' own front-arc value
        t = fpl_sections.talent_values({"Holy Shield": (1, ""), "Redoubt": (5, "")}, {}, lv, {}, 12)
        self.assertEqual((t["HS_BLOCK"]["value"], t["HS_BLOCK"]["source"], t["HS_BLOCK"]["n"]),
                         (0.312, "pulls:n=12", 949))
        self.assertEqual((t["REDOUBT"]["value"], t["REDOUBT"]["se"]), (0.21, 0.03))
        # neither a text nor placed swings: the model's own value stands
        t = fpl_sections.talent_values({"Holy Shield": (1, ""), "Redoubt": (0, "")}, {}, {}, {}, 12)
        self.assertNotIn("HS_BLOCK", t)
        self.assertEqual(t["REDOUBT"]["value"], 0.0)

    def test_holy_strike_hits_without_a_known_weapon_are_counted(self):
        hs = dict(hits=4, crits=0, misses={}, miss_pct=0.0, crit_pct=0.0)
        w = dict(min=50, max=70, speed=2.0)
        known = self.pull(_weapon=w, _ap_offset=0, _hits={"Holy Strike": [(67, 100, 101, 300)]})
        no_snapshot = self.pull(_hits={"Holy Strike": [(67, 100, 101, 300)] * 2})
        no_ap = self.pull(_weapon=w, _ap_offset=0, _hits={"Holy Strike": [(67, 100, 101, None)]})
        lv = self.run_lv([known, no_snapshot, no_ap], dict(combat_s=100.0, abilities={"Holy Strike": hs}, casts={}),
                         hstrike_wpn=0.5)
        self.assertEqual((lv["Holy Strike|hits"], lv["Holy Strike|no_weapon_hits"]), (1, 3))
        # the weapon's own damage plus attack power over the strike's 2.4 s, not the weapon's 2.0 s
        self.assertAlmostEqual(lv["Holy Strike|w_mean"], 60 + 300 / 14 * 2.4)
        self.assertAlmostEqual(lv["Holy Strike|mean"], 101 - 0.5 * (60 + 300 / 14 * 2.4))

    def test_holy_strikes_from_before_sacred_arbiter_count_at_the_talented_size(self):
        hs = dict(hits=2, crits=0, misses={}, miss_pct=0.0, crit_pct=0.0)
        w = dict(min=50, max=70, speed=2.0)
        before = self.pull(_weapon=w, _ap_offset=0, _hits={"Holy Strike": [(67, 100, 100, 300)]}, _strike_talent=1.0)
        after = self.pull(_weapon=w, _ap_offset=0, _hits={"Holy Strike": [(67, 120, 120, 300)]}, _strike_talent=1.2)
        for pulls in ([before], [after], [before, after]):
            lv = self.run_lv(pulls, dict(combat_s=100.0, abilities={"Holy Strike": hs}, casts={}), hstrike_wpn=0.552,
                             strike_talent=1.2)
            self.assertAlmostEqual(lv["Holy Strike|mean"], 120 - 0.552 * (60 + 300 / 14 * 2.4))

    def test_judgement_rate_counts_every_judgement_of_fury(self):
        jof = dict(hits=10, crits=1, misses={"MISS": 1}, miss_pct=8.3, crit_pct=9.1)
        lv = self.run_lv([self.pull()], dict(combat_s=100.0, abilities={"Judgement of Fury": jof},
                                             casts={"Judgement": dict(n=9)}))
        self.assertAlmostEqual(lv["JUDGE_CD"], 100 / 12)
        self.assertEqual(lv["JUDGE_CD|n"], 12)

    def test_hits_at_another_rank_are_left_out(self):
        hs = dict(hits=4, crits=0, misses={}, miss_pct=0.0, crit_pct=0.0)
        old = self.pull(_ranks={"Holy Shield": ("Rank 1", "snapshot #1")},
                        _hits={"Holy Shield": [(67, 80, 80, None)] * 2})
        new = self.pull(_ranks={"Holy Shield": ("Rank 2", "cast in the pull")},
                        _hits={"Holy Shield": [(67, 95, 95, None)] * 2})
        lv = self.run_lv([old, new], dict(combat_s=100.0, abilities={"Holy Shield": hs}, casts={}),
                         ranks_now={"Holy Shield": "Rank 2"})
        self.assertEqual((lv["Holy Shield|hits"], lv["Holy Shield|other_rank_hits"]), (2, 2))
        self.assertEqual(lv["Holy Shield|mean"], 95)
        # check of a1b4ac8..be14061 (f3a9f7c): the reasons named only unverified hits, so they didn't add up
        self.assertEqual(lv["Holy Shield|unverified_rank_why"], {"cast at Rank 1": 2})

    def test_start_mana_uses_the_checked_reading(self):
        lv = self.run_lv([self.pull(_start_mana=(0.25, "x")), self.pull()],
                         dict(combat_s=100.0, abilities={}, casts={}))
        self.assertAlmostEqual(lv["START_MANA"], (0.25 + 0.5) / 2)

    def test_swing_uptime_counts_only_pulls_with_known_swing_intervals(self):
        known = self.pull(_speed=2.5, outgoing_white=dict(outcomes={"hit": 15}), extra_attacks={"proc": 2})
        unknown = self.pull(outgoing_white=dict(outcomes={"hit": 20}))
        lv = self.run_lv([known, unknown], dict(combat_s=100.0, abilities={}, casts={}))
        self.assertAlmostEqual(lv["MELEE_ACTIVE"], 13 / 20)
        self.assertEqual(lv["OWN_MISS|n"], 35)

    def test_sample_sizes(self):
        p = self.pull(attackers={"a": dict(level=45), "b": dict(level=-1)},
                      incoming_landed=[[100, 250, 0, False, "none", "hit"], [0, None, 0, False, "none", "absorb_full"]])
        lv = self.run_lv([p], dict(combat_s=100.0, abilities={}, casts={}, attacker_level_median=45,
                                   swing_base_median_all_landed=250))
        self.assertEqual((lv["MOB_LVL|n"], lv["MOB_RAW_HIT|n"]), (1, 1))


class CharVsPulls(unittest.TestCase):
    SNAPS = [dict(id=i, complete=True, time=i * 100, stats={"known": 1}) for i in range(1, 10)]

    def test_differences_are_named(self):
        auras = [dict(spell_id=16609, name="Warchief's Blessing", kind="world", effects={}),
                 dict(spell_id=2791, name="Power Word: Fortitude", kind="group", effects={})]
        pairs = [(dict(id=1, buffs=[2791, 1229741], start=201), {}),
                 (dict(id=2, buffs=[2791, 1229741, 25780], start=202), {}), (dict(id=3, buffs=[2791]), None)]
        r = fpl_sections.char_vs_pulls(dict(id=9), auras, pairs, CONSTS, {25780: dict(name="Righteous Fury")},
                                       self.SNAPS)
        self.assertEqual(r["pulls"], 2)
        self.assertIn("Warchief's Blessing (in 0 of 2 pulls)", r["text"])
        self.assertIn("the pulls had Camp Benefits (2 of 2)", r["text"])
        self.assertNotIn("Fortitude", r["text"])
        self.assertNotIn("Righteous Fury", r["text"])      # yours, no stat
        r = fpl_sections.char_vs_pulls(dict(id=9), auras, pairs, CONSTS, {}, self.SNAPS)
        self.assertIn("spell 25780 (1 of 2)", r["text"])   # a buff the export can't name is listed
        self.assertIn("--snapshot 2 exports the sheet used in most pulls", r["text"])

    def test_your_own_by_name_auras_on_the_snapshot_stay_quiet_without_buff_info(self):
        # Righteous Fury and Seal of Fury aren't in the buff table; buff_info is empty after /fpl reset pulls
        auras = [dict(spell_id=25780, name="Righteous Fury", kind="self", effects={}),
                 dict(spell_id=20421, name="Seal of Fury", kind="self", effects={})]
        pairs = [(dict(id=i, buffs=[2791], start=200 + i), {}) for i in (1, 2)]
        r = fpl_sections.char_vs_pulls(dict(id=2), auras, pairs, CONSTS, {}, self.SNAPS)
        self.assertEqual(r["snapshot_only"], [])
        self.assertNotIn("Righteous Fury", r["text"])

    def test_own_class_buffs_and_existing_majority_snapshot(self):
        auras = [dict(spell_id=20217, name="Blessing of Kings", kind="self", effects={"stat_mult": 1.1})]
        pairs = [(dict(id=i, buffs=[2791], start=start), {}) for i, start in enumerate([200, 210, 100], 1)]
        r = fpl_sections.char_vs_pulls(dict(id=2), auras, pairs, CONSTS, {}, self.SNAPS)
        self.assertEqual(r["snapshot_only"], [dict(name="Blessing of Kings", pulls=0)])
        self.assertEqual(r["snapshots_in_effect"], {1: 1, 2: 2})
        self.assertNotIn("--snapshot", r["text"])

    def test_unknown_buffs_do_not_count_as_absent_and_early_pulls_have_no_snapshot(self):
        auras = [dict(spell_id=2791, name="Power Word: Fortitude", kind="group")]
        pairs = [(dict(start=90, buffs=[2791, 1229741], buffs_source="live"), {}),
                 (dict(start=102, buffs=[], buffs_source="live"), {}),
                 (dict(start=103, buffs=[], buffs_source="cache"), {}),
                 (dict(start=104, buffs=[], buffs_source="unknown"), {})]
        r = fpl_sections.char_vs_pulls(dict(id=1), auras, pairs, CONSTS, {}, self.SNAPS)
        self.assertEqual(r["pulls_with_buff_data"], 2)
        self.assertEqual(r["pulls"], 4)
        self.assertEqual(r["snapshot_only"], [])
        self.assertIn("Camp Benefits (1 of 2)", r["text"])
        self.assertIn("2 pull(s) had no available starting buff list", r["text"])
        self.assertEqual(r["pulls_without_snapshot"], 1)
        self.assertEqual(r["snapshots_in_effect"], {1: 3})


# ---------------------------------------------------------------------------
SV = local_data.saved_variables(CONSTS)

@unittest.skipUnless(os.path.exists(SV), "the game's SavedVariables aren't on this machine")
class RealUnreadAuras(unittest.TestCase):
    """Snapshot #12 (9 Dec 11:01, talents) lists no aura and read no aura tooltip, but its stats equal #11's, which
    listed Arcane Intellect, your own Blessing of Kings and Warchief's Blessing. Forever client output."""

    def test_snapshot_12_stops(self):
        db = fpl_sv.load_sv(SV)
        snaps = fpl_sv.snapshots(db)
        snap = next((s for s in snaps if s["id"] == 12 and s.get("date") == "2026-12-09 11:01:21"), None)
        if snap is None or fpl_sv.helpful_auras(snap):
            self.skipTest("snapshot #12 of 9 Dec without auras isn't in these SavedVariables")
        # A slimmed #12 has lost its item tooltips, so the weapon speed evidence is gone and build() refuses it.
        lost = local_data.slimmed(db, [12])
        if lost:
            self.skipTest(local_data.skip_message(lost))
        weapon = fpl_items.main_hand(snap, CONSTS, fpl_items.ratings_table(snap, CONSTS)[0])
        why = fpl_char.unread_aura_evidence(snap, snaps, CONSTS, db.get("buff_info") or {}, weapon)
        self.assertEqual(len(why), 2)
        self.assertIn("1.652 s is faster than the main-hand weapon's 1.9 s", why[0])
        self.assertIn("snapshot #11's, which listed Arcane Intellect, Blessing of Kings, Warchief's Blessing", why[1])
        with self.assertRaisesRegex(fpl_common.Stop, "snapshot #12 lists no auras"):
            fpl_build.build(types.SimpleNamespace(sv=SV, snapshot=12, since=None, until=None, instance=None, logs=None,
                                           model=None, min_mobs=None, bootstrap=None, out=None), CONSTS,
                     out=io.StringIO())



def zulfarrak_saved_history(db):
    """Isolate the historical sheet and the inputs available when it was saved."""
    snaps = fpl_sv.snapshots(db)
    snap = next((s for s in snaps if s["id"] == 9 and s["date"] == "2026-12-09 02:49:21"), None)
    if snap is None:
        raise unittest.SkipTest("the recorded level-48 character snapshot is unavailable")
    # #9 is exported; #1 and #2 were in effect for the pulls, and only an exporter that restores slimmed snapshots
    # from the text archive reads them back.
    needed = [9] if hasattr(fpl_sv, "restore_slimmed") else [1, 2, 9]
    lost = local_data.slimmed(db, needed)
    if lost:
        raise unittest.SkipTest(local_data.skip_message(lost))
    historical = {**db, "snapshots": [s for s in snaps if s["id"] <= snap["id"]]}
    return snap, historical


@unittest.skipUnless(os.path.exists(SV), "the game's SavedVariables aren't on this machine")
class RealZulFarrak(unittest.TestCase):
    """The whole export on the Zul'Farrak run: pulls from 02:04 to 02:30 on 2026-12-09, snapshot #9."""

    @classmethod
    def setUpClass(cls):
        cls.live_db = fpl_sv.load_sv(SV)
        cls.historical_snap, historical = zulfarrak_saved_history(cls.live_db)
        cls.tmp = tempfile.TemporaryDirectory()
        out = os.path.join(cls.tmp.name, "x.json")
        buf = io.StringIO()
        old = sys.stdout
        sys.stdout = buf
        try:
            # build imports load_sv directly. Restrict it to the save as it stood at snapshot 9.
            with patch.object(fpl_build, "load_sv", return_value=historical):
                cls.code = fpl_export.main(["--snapshot", "9", "--since", "2026-12-09T02:04",
                                            "--until", "2026-12-09T02:30",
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
        self.assertEqual(len(self.d["per_pull"]), 19)
        last = next(p for p in self.d["per_pull"] if p["addon_ids"] == [19])
        self.assertIsNone(last["log"])
        self.assertIn("not in the logs", last["skip"])

    def test_buff_independent_takes_off_group_and_world_buffs(self):
        removed = {b["name"] for b in self.d["buffs"]["removed"]}
        self.assertEqual(removed, {"Power Word: Fortitude", "Divine Spirit", "Warchief's Blessing"})
        self.assertAlmostEqual(self.d["CHAR"]["buff_independent"]["SPEED"]["value"], 1.9, places=2)

    def test_attack_power_calibration(self):
        r = self.d["checks"]["log_attack_power_offset"]["WoWCombatLog-120826_223605.txt"]
        self.assertEqual(r["used"], 209)
        self.assertLess(abs(r["swings"]["offset"] - 209), 3 * r["swings"]["se"] + 2)

    def test_judgement_coefficient_from_the_log_and_the_tooltips(self):
        c = self.d["ASSUMPTIONS"]["C_JOF"]
        self.assertEqual(c["source"], "pulls:n=17+tooltip")         # log 0.41 +/- 0.05 and tooltips 0.375 agree
        self.assertLess(abs(c["value"] - 0.38), 0.01)
        self.assertIn("+3.00 for level 48", self.d["ASSUMPTIONS"]["JOF_BASE"]["note"])

    def test_retribution_coefficient_from_the_log(self):
        c = self.d["ASSUMPTIONS"]["C_RET"]                         # the tooltip reads 16 at 67 and at 83 spell power
        self.assertEqual(c["source"], "pulls:n=17")
        self.assertLess(abs(c["value"] - 0.058), 0.003)
        self.assertIn("doesn't move with spell power", c["note"])

    def test_stray_pull_is_skipped(self):
        (p18,) = [p for p in self.d["per_pull"] if p["addon_ids"] == [18]]
        self.assertIn("only 0.023 s of it", p18["skip"])
        self.assertEqual(self.d["ASSUMPTIONS"]["T_PULL"]["source"], "pulls:n=17")
        self.assertIn(18, [x["id"] for x in self.d["selection"]["not_in_logs"]])

    def test_stale_start_mana_is_replaced(self):
        (p14,) = [p for p in self.d["per_pull"] if p["addon_ids"] == [14]]
        self.assertAlmostEqual(p14["start_mana"], 449 / 1991, places=3)    # not 216 / 1991 from 20 s before
        self.assertIn("the first reading in the pull", p14["start_mana_from"])

    def test_judgement_rate_counts_swift_judgement(self):
        j = self.d["ASSUMPTIONS"]["JUDGE_CD"]
        self.assertEqual(j["n"], self.d["checks"]["abilities"]["Judgement of Fury"]["attempts"])
        self.assertGreater(j["n"], self.d["log_summary"]["casts"]["Judgement"]["n"])

    def test_sample_sizes_count_what_the_value_is_taken_over(self):
        f, a = self.d["FIGHT"], self.d["ASSUMPTIONS"]
        self.assertLess(f["MOB_LVL"]["n"], 100)                        # attackers with a level, not swings
        self.assertLess(f["MOB_RAW_HIT"]["n"], self.d["log_summary"]["incoming_swings"])
        self.assertLess(a["CONS_CRIT_MULT"]["n"], self.d["checks"]["abilities"]["Consecration"]["hits"])
        for name in ("Retribution Aura", "Holy Shield"):              # hostile targets only, like the attempts
            r = self.d["checks"]["abilities"][name]
            self.assertLessEqual(r["hits"], r["attempts"])

    def test_snapshot_and_pull_buffs_compared(self):
        check = self.d["checks"]["char_vs_pulls"]
        t = check["text"]
        self.assertIn("Warchief's Blessing (in 0 of 17 pulls)", t)
        if local_data.slimmed(self.live_db, [2]):
            self.assertIn("slimmed by the addon: the weapon and spell ranks come from the addon's text archive", t)
        else:
            self.assertIn("--snapshot 2", t)
        self.assertEqual(check["snapshots_in_effect"], {"1": 3, "2": 13})
        self.assertEqual(check["pulls_without_snapshot"], 1)

    def test_conversions_and_iron_creed(self):
        a = self.d["ASSUMPTIONS"]
        self.assertEqual(a["STR_PER_BV"]["source"], "constants.yaml")
        self.assertEqual(a["HP_PER_STA"]["source"], "snapshots:n=4")
        self.assertAlmostEqual(a["HP_PER_STA"]["value"], 15)
        self.assertAlmostEqual(self.d["TALENTS"]["HSTRIKE_THREAT"]["value"], 1.1)
        self.assertEqual(self.d["buff_independent_overrides"]["KINGS"]["value"], 1.1)

    def test_full_saved_history_keeps_agility_per_crit(self):
        # Forever client: Kings moved Agility 60 <-> 66 at level 48; a later crit step at Agility 66 stays out
        live = fpl_sv.snapshots(self.live_db)
        for snap in (self.historical_snap, fpl_sv.pick_snapshot(live)):
            with self.subTest(snapshot=snap["id"]):
                if fpl_sv.level_of(snap) != fpl_sv.level_of(self.historical_snap):
                    continue
                crit = fpl_fits.measure_conversions(live, snap, CONSTS, self.live_db["buff_info"])["AGI_PER_CRIT"]
                self.assertAlmostEqual(crit["value"], 15.823, places=3)

    def test_full_saved_history_preserves_hp_per_stamina(self):
        live = fpl_sv.snapshots(self.live_db)
        for snap in (self.historical_snap, fpl_sv.pick_snapshot(live)):
            with self.subTest(snapshot=snap["id"]):
                if fpl_sv.level_of(snap) != fpl_sv.level_of(self.historical_snap):
                    continue
                hp = fpl_fits.measure_conversions(live, snap, CONSTS, self.live_db["buff_info"])["HP_PER_STA"]
                self.assertAlmostEqual(hp["value"], 15, places=2)

    def test_block_value_formula(self):
        bv = self.d["checks"]["block_value"]
        self.assertLessEqual(abs(bv["difference"]), 1)

    def test_not_filled_lists_the_modelling_choices(self):
        for k in ("RF", "LAM", "MANA_LIMITED"):
            self.assertIn(k, self.d["not_filled"])

    def test_righteous_fury(self):
        a = self.d["ASSUMPTIONS"]
        self.assertEqual((a["RF_ALL"]["value"], a["RF_ALL"]["source"]), (0.8, "tooltip"))
        self.assertEqual(a["RF_HOLY"]["value"], 0.9)
        r = self.d["checks"]["imp_rf"]
        self.assertGreater(r["with_rf"]["n"], 100)
        self.assertTrue(0.10 < r["with_rf"]["reduction"] < 0.13, r)    # the tooltip's 12%
        self.assertGreater(r["without_rf"]["ratio"], 0.95)              # no reduction without the buff
        self.assertEqual(r["pulls_without_rf"], [11, 12, 13, 14, 15, 16, 17])
        self.assertIn("Righteous Fury was down at the start of 7 of 17 pulls (#11, #12", self.text)

    def test_no_patch_between_the_model_and_the_pulls(self):
        p = self.d["checks"]["patches"]
        self.assertEqual((p["model_predates"], p["spanned"]), ([], []))
        self.assertEqual(self.d["selection"]["patches_spanned"], [])
        self.assertNotIn("P = the model's value", self.text)


if __name__ == "__main__":
    unittest.main()


class UsableSheet(unittest.TestCase):
    def test_falls_back_to_the_newest_earlier_sheet_that_clears(self):
        snaps = [dict(id=1, time=10, complete=True, stats={"x": 1}, level=48),
                 dict(id=2, time=20, complete=True, stats={"x": 1}, slim=True),
                 dict(id=3, time=30, complete=True, stats={"x": 1}),
                 dict(id=4, time=40, complete=True, stats={"x": 1})]
        problems = {4: "unknown buff", 3: "no auras read"}
        with patch.object(fpl_build, "sheet_problem", lambda s, *_: problems.get(s["id"])):
            snap, note = fpl_build.usable_sheet(snaps, snaps[-1], CONSTS, {})
        self.assertEqual(snap["id"], 1)
        self.assertIn("snapshot #4 could not be used (unknown buff)", note)

    def test_keeps_a_sheet_that_clears(self):
        snaps = [dict(id=1, time=10, complete=True, stats={"x": 1})]
        with patch.object(fpl_build, "sheet_problem", lambda *_: None):
            self.assertEqual(fpl_build.usable_sheet(snaps, snaps[0], CONSTS, {}), (snaps[0], None))
