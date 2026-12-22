"""The planned character: the same whether or not the snapshot had Blessing of Kings, with Fortitude once, and never
in a recorded sheet or a replay."""
import copy
import math
import unittest

import checkout_paths  # noqa: F401

from model import encounter_scores, model_modes
from pipeline import fpl_build, fpl_char, fpl_common, planned_sheet, rotation_character, score_tables

CONSTS = fpl_common.load_constants()
STATS = ("str", "agi", "sta", "int", "spi")
POINTS = dict(str=165, agi=60, sta=233, int=71, spi=77)     # before multipliers
KINGS = dict(spell_id=20217, name="Blessing of Kings", rank="", kind="self", mine=True, source="player",
             effects=dict(stat_mult=1.1), notes=[], parts=[])
WISDOM = dict(KINGS, spell_id=19853, name="Blessing of Wisdom", effects=dict(mp5=30))
MIGHT = dict(KINGS, spell_id=19837, name="Blessing of Might", effects=dict(ap=83))
AURA = dict(KINGS, spell_id=1032, name="Devotion Aura", effects=dict(armor=505))
PRIEST = dict(KINGS, spell_id=10937, name="Power Word: Fortitude", kind="group", mine=False, effects=dict(sta=56),
              notes=["56 Stamina on 9 of the latest 9 pulls that had it"])
STONE = dict(PRIEST, spell_id=1229741, name="Camp Benefits", kind="camp", effects=dict(sta=9, str=20))
WARCHIEF = dict(PRIEST, spell_id=16609, name="Warchief's Blessing", kind="world", effects=dict(hp=300, mp5=10))
OGRE = dict(PRIEST, spell_id=1324308, name="Ogre Dominance", kind="proc", effects=dict(sta=17))
BOOK = dict(spells=[dict(name="Blessing of Kings", spell_id=20217, rank="", desc="Increases all stats by 10%.")])


def saved(*auras, book=BOOK):
    """(snapshot, recorded CHAR, items) of one character as the client shows it with these buffs."""
    def total(key):
        return sum(b["effects"].get(key, 0) for b in auras)

    mult = math.prod(b["effects"].get("stat_mult", 1) for b in auras)
    shown = {n: math.floor((POINTS[n] + total(n)) * mult + 1e-9) for n in STATS}
    conv = CONSTS["conversions"]
    ap = 142 + conv["AP_PER_STR"] * shown["str"] + total("ap")
    weapon = ap / conv["AP_PER_DPS"] * 2.2
    values = dict(LEVEL=54, HP=842 + 15 * shown["sta"] + total("hp"), STR=shown["str"], INT=shown["int"],
                  SPI=shown["spi"], MANA=1085 + 15 * shown["int"], AP=ap, SP=0, SPEED=2.2, DEF=295, PARRY=7., BLOCK=6.,
                  ARMOR=4780 + conv["ARMOR_PER_AGI"] * shown["agi"] + total("armor"), MP5=total("mp5"), HIT=4.5,
                  DODGE=2 + shown["agi"] / conv["AGI_PER_DODGE"], CRIT=5 + shown["agi"] / conv["AGI_PER_CRIT"],
                  HOLY_CRIT=4 + shown["int"] / conv["INT_PER_SPELL_CRIT"], W_MIN=40 + weapon, W_MAX=70 + weapon)
    return dict(id=1, time=100, spellbook=copy.deepcopy(book)), {k: dict(value=v) for k, v in values.items()}, \
        dict(unit_stat=shown, equipped=[], sets=[])


def sheets(*auras, fortitude=PRIEST, book=BOOK):
    snap, rec, items = saved(*auras, book=book)
    weapon = dict(min=40, max=70, speed=2.2)
    bi, removed, kept, *_ = fpl_char.buff_independent(rec, list(auras), CONSTS, {}, items, weapon)
    planned, buffs = planned_sheet.planned_character(snap, rec, list(auras), removed, kept, fortitude, CONSTS, {},
                                                     items, weapon)
    return rec, bi, planned, buffs


def values(char):
    return {k: v["value"] for k, v in char.items()}


class PlannedCharacterTest(unittest.TestCase):
    def assertSheet(self, a, b):
        self.assertEqual(a.keys(), b.keys())
        for k in a:
            self.assertAlmostEqual(a[k], b[k], places=2, msg=k)

    def test_is_the_sheet_the_client_shows_with_kings_and_fortitude(self):
        want = values(saved(KINGS, AURA, PRIEST)[1])
        self.assertEqual(want["HP"], 842 + 15 * math.floor((233 + 56) * 1.1))
        for name, auras in (("neither", [AURA]), ("Kings", [KINGS, AURA]), ("Fortitude", [AURA, PRIEST]),
                            ("both", [KINGS, AURA, PRIEST]), ("other buffs", [AURA, STONE, WARCHIEF, OGRE]),
                            ("everything", [KINGS, AURA, PRIEST, STONE, WARCHIEF, OGRE]),
                            ("another paladin's Kings", [dict(KINGS, kind="group", mine=False), AURA]),
                            ("Wisdom", [WISDOM, AURA]), ("Might", [MIGHT, AURA, PRIEST])):
            with self.subTest(snapshot=name):
                _, _, planned, buffs = sheets(*auras)
                self.assertSheet(values(planned), want)
                self.assertEqual(sum(b["name"] == "Blessing of Kings" for b in buffs["kept"]), 1)

    def test_leaves_the_recorded_and_buff_independent_sheets_alone(self):
        rec, bi, _, _ = sheets(AURA)
        self.assertEqual((rec["HP"]["value"], bi["HP"]["value"]), (842 + 15 * 233,) * 2)

    def test_a_character_without_kings_gets_only_fortitude(self):
        _, _, planned, buffs = sheets(AURA, book=dict(spells=[]))
        self.assertEqual(planned["HP"]["value"], 842 + 15 * (233 + 56))
        self.assertEqual(planned["STR"]["value"], 165)
        self.assertIn("no Blessing of Kings", planned_sheet.note(buffs))

    def test_without_an_evidenced_rank_no_fortitude_is_invented(self):
        _, _, planned, buffs = sheets(KINGS, AURA, PRIEST, fortitude=None)
        self.assertEqual(planned["HP"]["value"], 842 + 15 * 256)
        self.assertIn("no Fortitude", planned_sheet.note(buffs))


class FortitudeRankTest(unittest.TestCase):
    def pulls(self, *ids):
        return dict(pulls=[dict(id=n, start=n, buffs=[20217, *([i] if i else [])], buffs_source="pull")
                           for n, i in enumerate(ids, start=1)])

    def stamina(self, db, snaps=(), until=1000):
        row = planned_sheet.group_fortitude(db, snaps, CONSTS, until)
        return row and row["effects"]["sta"]

    def test_most_common_rank_of_the_latest_pulls(self):
        self.assertEqual(self.stamina(self.pulls(*[2791] * 30, *[10937] * 15)), 56)
        self.assertEqual(self.stamina(self.pulls(*[10937] * 30, 1245, 0, 0)), 56)       # one low-level priest
        self.assertEqual(self.stamina(self.pulls(*[10937] * 9, *[21562] * 9)), 56)      # two spells, one value
        self.assertEqual(self.stamina(self.pulls(2791, 10937)), 56)                    # a tie goes to the newer

    def test_later_pulls_are_not_evidence(self):
        self.assertEqual(self.stamina(self.pulls(2791, 2791, *[10938] * 9), until=2), 42)

    def test_a_malformed_old_record_is_skipped(self):
        good = self.pulls(10937)
        for buffs in ([{}], [[10937]], {"x": 1}, ["hidden", None, True, {}, 2791]):
            with self.subTest(buffs=buffs):
                bad = dict(start=0.5, buffs=buffs, buffs_source="cache", buffs_age_s=1)
                self.assertEqual(self.stamina(dict(pulls=[bad, *good["pulls"]])), 56)
        old = [dict(time="hidden", auras=[dict(spell_id=10938)]), dict(auras=[dict(spell_id=10938)]),
               dict(time=4, auras=[dict(spell_id={}), "hidden", dict(spell_id=None)])]
        self.assertIsNone(self.stamina({}, old))
        self.assertEqual(self.stamina({}, [dict(time=3, auras=[dict(spell_id=10937)]), *old]), 56)

    def test_a_snapshot_is_the_fallback(self):
        snap = dict(time=5, auras=[dict(spell_id=10937, name="Power Word: Fortitude", filter="HELPFUL")])
        self.assertEqual(self.stamina(self.pulls(0, 0), [snap]), 56)
        self.assertIsNone(self.stamina(self.pulls(0, 0), [snap], until=4))


class SheetsStayApartTest(unittest.TestCase):
    """The export's three sheets, as the model and the replays read them."""

    def setUp(self):
        self.model = fpl_build.load_model()
        rec, bi, planned, buffs = sheets(AURA)
        self.buffs = buffs
        self.data = dict(CHAR=dict(recorded=rec, buff_independent=bi, planned=planned), FIGHT={}, TALENTS={},
                         ASSUMPTIONS=dict(KINGS=dict(value=1.0)),
                         buff_independent_overrides=dict(KINGS=dict(value=1.0)),
                         planned_overrides=dict(KINGS=dict(value=1.1)))

    def read(self, data, which):
        got = model_modes.merged(self.model, data, which)[0]
        return got["CHAR"]["HP"], got["ASSUMPTIONS"]["KINGS"]

    def test_each_sheet_has_its_own_health_and_multiplier(self):
        self.assertEqual(self.read(self.data, "planned"), (842 + 15 * 317, 1.1))
        for which in ("recorded", "buff_independent"):
            self.assertEqual(self.read(self.data, which), (842 + 15 * 233, 1.0))

    def test_scores_read_the_planned_sheet(self):
        self.assertEqual(encounter_scores.sheet_value(self.data, "HP"), 842 + 15 * 317)
        self.assertEqual(encounter_scores.encounter_inputs(self.model, self.data, {})["CHAR"]["HP"], 842 + 15 * 317)

    def test_historical_data_has_no_planned_buffs(self):
        self.assertEqual(self.read(model_modes.historical(self.data), "planned"), (842 + 15 * 233, 1.0))

    def test_a_replay_character_hides_the_planned_sheet_from_every_reader(self):
        for which, want in (("recorded", (842 + 15 * 233, 1.0)), ("buff_independent", (842 + 15 * 233, 1.0)),
                            ("planned", (842 + 15 * 317, 1.1))):
            with self.subTest(which=which):
                ch = rotation_character.Character.__new__(rotation_character.Character)
                ch.which = which
                ch.data = self.data if which == "planned" else model_modes.historical(self.data)
                ch.char = values(self.data["CHAR"][which])
                self.assertEqual(self.read(ch.log_data(), "planned"), want)

    def test_blessings_are_compared_from_the_planned_buffs(self):
        snap, _, items = saved(AURA)
        snap["stats"] = dict(UnitStat=[[items["unit_stat"][n]] * 2 for n in STATS])
        data = dict(buffs=dict(removed=[], kept=[AURA], summary=dict(stat_mult_now=1.0), planned=self.buffs))
        swaps = score_tables.blessing_swaps(snap, data)
        self.assertAlmostEqual(swaps["off"][1]["Stamina"], -(233 + 56) * 0.1)       # Kings multiplies Fortitude
        self.assertAlmostEqual(swaps["Blessing of Kings"][1]["Stamina"], 0)


if __name__ == "__main__":
    unittest.main()
