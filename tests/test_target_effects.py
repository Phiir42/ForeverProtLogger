"""Tests for effects on the target: fpl_export's aura tracking on mobs, the hits it leaves out of the damage
values (scan_logs, target_effects_check), and pipeline/target_effects.py's survey. Also scan_logs' mark on the
swings you take under Iron Creed.

The synthetic log follows the Forever client's advanced log lines (see test_threat_join.py). A last test reads the
6 December Krol'dok log when it is on this machine.
"""
import collections
import contextlib
import copy
import datetime as dt
import io
import os
import tempfile
import unittest
from unittest import mock


import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import fpl_common
from pipeline import fpl_logs
from pipeline import combatlog_lines
from pipeline import target_effects as te

ME = "Player-1-0000TEST"
OTHER = "Player-1-0000OTHR"
MOB_A = "Creature-0-1-1-1-258104-00000000AA"      # a Twilight Lieutenant
MOB_B = "Creature-0-1-1-1-5650-00000000BB"
MOB_C = "Creature-0-1-1-1-5651-00000000CC"
T0 = dt.datetime(2026, 12, 12, 21, 0, 0)
ADV = ",".join([ME, "0000000000000000", "5000", "5000", "650", "83", "4700", "0", "0", "0", "0", "2000", "2441", "0",
                "-1.0", "-2.0", "1415", "1.0", "48"])
HOSTILE = "0x10a48"


def stamp(sec):
    t = T0 + dt.timedelta(seconds=sec)
    return f"{t.month}/{t.day}/{t.year} {t:%H:%M:%S}.{t.microsecond // 1000:03d}-5"


def hit(sec, dst, spell_id, name, amount, base, resisted=0, crit="nil", event="SPELL_DAMAGE", school=2):
    return (f'{stamp(sec)}  '
            f'{event},{ME},"Tester",0x511,0x80000000,{dst},"Mob",{HOSTILE},0x80000000,{spell_id},"{name}",'
            f"0x{school:x},{ADV},{amount},{base},-1,{school},{resisted},0,0,{crit},nil,nil,ST")


def aura(sec, src, dst, spell_id, name, event="SPELL_AURA_APPLIED", kind="BUFF", dst_flags=HOSTILE):
    return (f'{stamp(sec)}  {event},{src},"Caster",0xa48,0x80000000,{dst},"Mob",{dst_flags},0x80000000,{spell_id},'
            f'"{name}",0x1,{kind}')


def died(sec, dst):
    return f'{stamp(sec)}  UNIT_DIED,0000000000000000,nil,0x80000000,0x80000000,{dst},"Mob",{HOSTILE},0x80000000,0'


def kill(sec, dst):
    return f'{stamp(sec)}  PARTY_KILL,{ME},"Tester",0x511,0x80000000,{dst},"Mob",{HOSTILE},0x80000000,0'


SOF = (20424, "Seal of Fury")
CONS = (20922, "Consecration")
LOG = [
    f"{stamp(-5)}  COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,BUILD_VERSION,1.60.1,PROJECT_ID,18",
    hit(0.1, MOB_A, *SOF, 28, 28),                                    # kept
    hit(0.2, MOB_A, *CONS, 21, 20),                                   # kept: rounding puts damage 0-2 above the base
    aura(1.0, MOB_A, MOB_A, 1277424, "Shield Wall"),                  # the mob's own Shield Wall
    hit(1.1, MOB_A, *SOF, 7, 28),                                     # listed: Shield Wall, away from the base
    hit(1.2, MOB_A, *CONS, 5, 20),                                    # listed: Shield Wall
    hit(1.3, MOB_A, *SOF, 50, 28, crit="1"),                          # a crit: never counted
    aura(2.0, MOB_A, MOB_A, 1277424, "Shield Wall", "SPELL_AURA_REMOVED"),
    hit(2.1, MOB_A, *SOF, 26, 28, resisted=3),                        # kept: 26 + 3 resisted is within rounding of 28
    aura(3.0, OTHER, MOB_B, 20303, "Judgement of the Crusader", kind="DEBUFF"),   # another paladin's, another rank
    hit(3.1, MOB_B, *SOF, 39, 28),                                    # listed: Crusader from anyone
    aura(4.0, OTHER, MOB_B, 20303, "Judgement of the Crusader", "SPELL_AURA_REMOVED", kind="DEBUFF"),
    aura(4.1, OTHER, MOB_B, 99999, "Odd Hex", kind="DEBUFF"),          # unlisted
    hit(4.2, MOB_B, *SOF, 40, 28),                                    # changed: unlisted, away from the base
    hit(4.3, MOB_B, *SOF, 28, "nil"),                                 # no base: kept, counted
    died(5.0, MOB_B),
    hit(5.1, MOB_B, *SOF, 28, 28),                                    # after death: the hex is gone, kept
    aura(6.0, ME, MOB_C, 20302, "Judgement of the Crusader", kind="DEBUFF"),
    # a killing blow: the log removes the mob's auras, then PARTY_KILL, then the blow (dealt under Crusader)
    aura(7.0, ME, MOB_C, 20302, "Judgement of the Crusader", "SPELL_AURA_REMOVED", kind="DEBUFF"),
    kill(7.0, MOB_C),
    hit(7.0, MOB_C, *SOF, 39, 28),                                    # listed: Crusader
    died(7.0, MOB_C),
]


class Tracking(unittest.TestCase):
    def evs(self, lines):
        """The events of these log lines, timed from the first."""
        stats = dict(bad_lines=0, events=collections.Counter(), unexpected_layout=collections.Counter())
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        try:
            return list(combatlog_lines.iter_events(fh.name, stats))
        finally:
            os.unlink(fh.name)

    def ev(self, line):
        return self.evs([line])[0]

    def test_killing_blow_keeps_the_auras_removed_just_before(self):
        tgt = fpl_logs.TargetAuras()
        for e in self.evs([
                aura(0.0, OTHER, MOB_A, 20303, "Judgement of the Crusader", kind="DEBUFF"),
                aura(0.0, OTHER, MOB_B, 20303, "Judgement of the Crusader", kind="DEBUFF"),
                aura(1.0, MOB_A, MOB_A, 9128, "Battle Shout"),
                aura(1.5, MOB_A, MOB_A, 9128, "Battle Shout", "SPELL_AURA_REMOVED"),      # ran out earlier
                aura(9.9, OTHER, MOB_B, 20303, "Judgement of the Crusader", "SPELL_AURA_REMOVED", kind="DEBUFF"),
                aura(9.997, OTHER, MOB_A, 20303, "Judgement of the Crusader", "SPELL_AURA_REMOVED", kind="DEBUFF"),
                kill(10.0, MOB_A),
                kill(10.0, MOB_B)]):
            tgt.update(e)
        self.assertEqual(tgt.names(MOB_A), {"Judgement of the Crusader"}, "the killing blow is dealt under Crusader")
        self.assertEqual(tgt.names(MOB_B), set(), "a removal 0.1 s before the kill is a real one")
        tgt.update(self.ev(died(10.01, MOB_A)))
        self.assertEqual(tgt.names(MOB_A), set())
        self.assertFalse(tgt.update(self.ev(hit(11, MOB_B, *SOF, 28, 28))), "a hit isn't an event the tracker reads")

    def test_apply_remove_by_caster_and_id(self):
        tgt = fpl_logs.TargetAuras()
        tgt.update(self.ev(aura(0, OTHER, MOB_A, 7386, "Sunder Armor", kind="DEBUFF")))
        tgt.update(self.ev(aura(0, ME, MOB_A, 7386, "Sunder Armor", kind="DEBUFF")))
        self.assertEqual(tgt.ids(MOB_A), {7386})
        tgt.update(self.ev(aura(1, OTHER, MOB_A, 7386, "Sunder Armor", "SPELL_AURA_REMOVED", kind="DEBUFF")))
        self.assertEqual(tgt.names(MOB_A), {"Sunder Armor"}, "the other caster's copy stays")
        tgt.update(self.ev(aura(2, "0000000000000000", MOB_A, 7386, "Sunder Armor", "SPELL_AURA_REMOVED",
                                kind="DEBUFF")))
        self.assertEqual(tgt.ids(MOB_A), set(), "a removal from no known caster takes every copy")

    def test_death_restart_and_friendly_units(self):
        tgt = fpl_logs.TargetAuras()
        tgt.update(self.ev(aura(0, MOB_A, MOB_A, 1277424, "Shield Wall")))
        tgt.update(self.ev(died(1, MOB_A)))
        self.assertEqual(tgt.ids(MOB_A), set())
        tgt.update(self.ev(aura(2, MOB_B, MOB_B, 1277424, "Shield Wall")))
        tgt.update(self.ev(f"{stamp(3)}  "
                           f"COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,BUILD_VERSION,1.60.1,PROJECT_ID,18"))
        self.assertEqual(tgt.ids(MOB_B), set())
        tgt.update(self.ev(aura(4, OTHER, ME, 20217, "Blessing of Kings", dst_flags="0x511")))
        self.assertEqual(dict(tgt.on), {}, "auras on players aren't tracked")
        tgt.update(self.ev(aura(5, MOB_A, MOB_A, 9128, "Battle Shout", dst_flags="0xa28")))
        self.assertEqual(tgt.ids(MOB_A), {9128}, "an aura on a mob that isn't hostile yet is tracked")

    def test_changed_on_target(self):
        cfg = fpl_logs.target_effects_config(fpl_common.load_constants())
        d = lambda amount, base, resisted=0: dict(amount=amount, base=base, resisted=resisted, blocked=0, absorbed=0)
        self.assertFalse(fpl_logs.changed_on_target(d(21, 20), cfg))
        self.assertTrue(fpl_logs.changed_on_target(d(5, 20), cfg))
        self.assertFalse(fpl_logs.changed_on_target(d(20, 28, resisted=7), cfg), "partial resists are added back")
        self.assertIsNone(fpl_logs.changed_on_target(d(28, None), cfg))
        self.assertFalse(fpl_logs.changed_on_target(d(126, 120), cfg), "5% of a large base is rounding's share too")
        self.assertTrue(fpl_logs.changed_on_target(d(132, 120), cfg))


def swing(sec, amount, base, event="SWING_DAMAGE"):
    """A mob's whole swing on the tester: SWING_DAMAGE carries the mob's block (level 45), SWING_DAMAGE_LANDED the
    tester's (armor 4700)."""
    block = ADV if event == "SWING_DAMAGE_LANDED" else ",".join(
        [MOB_A, "0000000000000000", "1700", "1745", "142", "0", "1387", "0", "0", "0", "1", "0", "0", "0", "-1.0",
         "-2.0", "1415", "1.0", "45"])
    return (f'{stamp(sec)}  {event},{MOB_A},"Mob",{HOSTILE},0x80000000,{ME},"Tester",0x511,0x80000000,{block},'
            f"{amount},{base},-1,1,0,0,0,nil,nil,nil")


class IronCreedScan(unittest.TestCase):
    """scan_logs marks the swings taken while Iron Creed's aura is up (6 s after a Holy Strike)."""

    def taken(self, lines):
        consts = copy.deepcopy(fpl_common.load_constants())
        consts["character"] = {"guid": ME}
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "WoWCombatLog-121226_205955.txt")
            with open(log, "w", encoding="utf-8", newline="\r\n") as fh:
                fh.write("\n".join([LOG[0], *lines]) + "\n")
            matched = [dict(log=os.path.basename(log), t_start=0.0, t_end=100.0)]
            fpl_logs.scan_logs([log], matched, consts, [])
        return [(row[0], row[-1]) for row in matched[0]["_taken"]]

    def pair(self, sec, amount):
        return [swing(sec, amount, 200), swing(sec, amount, 200, "SWING_DAMAGE_LANDED")]

    def test_up_from_apply_or_refresh_until_removed(self):
        creed = lambda sec, event: aura(sec, ME, ME, 1311033, "Iron Creed", event, dst_flags="0x511")
        lines = [*self.pair(1, 80), creed(2, "SPELL_AURA_APPLIED"), *self.pair(3, 78),
                 creed(7, "SPELL_AURA_REFRESH"), *self.pair(12, 78), creed(13, "SPELL_AURA_REMOVED"),
                 *self.pair(14, 80)]
        self.assertEqual(self.taken(lines), [(80, False), (78, True), (78, True), (80, False)])

    def test_a_missing_removal_ends_with_the_auras_duration(self):
        creed = aura(2, ME, ME, 1311033, "Iron Creed", dst_flags="0x511")
        self.assertEqual(self.taken([creed, *self.pair(7, 78), *self.pair(9, 80)]), [(78, True), (80, False)])


class ScanAndSurvey(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.log = os.path.join(cls.tmp.name, "WoWCombatLog-121226_205955.txt")
        with open(cls.log, "w", encoding="utf-8", newline="\r\n") as fh:
            fh.write("\n".join(LOG) + "\n")
        cls.consts = copy.deepcopy(fpl_common.load_constants())
        cls.consts["character"] = {"guid": ME}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def scan(self):
        matched = [dict(log=os.path.basename(self.log), t_start=0.0, t_end=100.0)]
        fpl_logs.scan_logs([self.log], matched, self.consts, [])
        return matched

    def test_scan_leaves_out_hits_changed_on_the_target(self):
        lp = self.scan()[0]
        kept = {k: sorted(h[2] for h in v) for k, v in lp["_hits"].items()}
        self.assertEqual(kept, {"Seal of Fury": [26, 28, 28, 28], "Consecration": [21]})
        effects = lp["_target_effects"]
        self.assertEqual(sorted(effects["listed"]), [("Consecration", ("Shield Wall",), True),
                                                     ("Seal of Fury", ("Judgement of the Crusader",), True),
                                                     ("Seal of Fury", ("Judgement of the Crusader",), True),
                                                     ("Seal of Fury", ("Shield Wall",), True)])
        self.assertEqual(effects["changed"], [("Seal of Fury", 40, 28, ("Odd Hex",))])
        self.assertEqual(effects["no_base"], 1)

    def test_check_and_note(self):
        chk = fpl_logs.target_effects_check(self.scan())
        self.assertEqual(chk["listed"]["Shield Wall"], dict(hits=2, differ_from_base=2,
                                                            abilities={"Seal of Fury": 1, "Consecration": 1}))
        self.assertEqual(chk["listed"]["Judgement of the Crusader"]["hits"], 2)
        self.assertEqual(chk["changed"], dict(hits=1, abilities={"Seal of Fury": 1},
                                              auras_on_those_mobs={"Odd Hex": 1}))
        self.assertEqual(chk["no_base"], 1)
        self.assertIn("2 on mobs under Shield Wall (2 of them away from the log's base)", chk["note"])
        self.assertIn("1 whose damage was away from the log's base on mobs without a listed aura (auras on those "
                      "mobs: Odd Hex 1)", chk["note"])
        self.assertIsNone(fpl_logs.target_effects_check([dict(_target_effects=dict(listed=[],
            changed=[], no_base=0))])["note"])

    def test_survey(self):
        hits = te.collect([self.log], ME, 0, 4.0e9)
        self.assertEqual(len(hits), 9, "crits and hits without a base are left out")
        rows = te.survey(hits, te.listed_lookup(self.consts, False), min_hits=1)
        by = {r["name"]: r for r in rows}
        self.assertTrue(by["Shield Wall"]["listed"])
        self.assertEqual(by["Shield Wall"]["listed_multiplier"], 0.25)
        # Seal of Fury at base 28 without Shield Wall: 28, 29 (26 + 3 resisted), 40 (the unlisted hex stays) and 28;
        # the Crusader hit is left out of both sides. Consecration has one hit without it, too few to compare.
        self.assertAlmostEqual(by["Shield Wall"]["ratio"], 7 / 31.25, places=6)
        self.assertEqual(set(by["Shield Wall"]["abilities"]), {"Seal of Fury"})
        self.assertAlmostEqual(by["Judgement of the Crusader"]["ratio"], 39 / 31.25, places=6)
        self.assertAlmostEqual(by["Odd Hex"]["ratio"], 40 / (85 / 3), places=6)
        self.assertFalse(by["Odd Hex"]["listed"])
        self.assertEqual(rows[0]["name"], "Shield Wall", "listed auras come first")

    def test_survey_by_name_and_main(self):
        hits = te.collect([self.log], ME, 0, 4.0e9, by_name=True)
        self.assertIn(("Judgement of the Crusader", "Judgement of the Crusader"), {k for *_, ks in hits for k in ks})
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(fpl_common, "load_constants", return_value=self.consts):
            code = te.main(["--logs", self.log, "--min-hits", "1"])
        self.assertEqual(code, 0)
        self.assertIn("Shield Wall (1277424)", out.getvalue())
        self.assertIn("listed x0.25", out.getvalue())


KROLDOK = os.path.join(fpl_common.load_constants()["paths"]["combat_logs_dir"], "WoWCombatLog-120626_202402.txt")


@unittest.skipUnless(os.path.isfile(KROLDOK), "the 6 December Krol'dok log isn't on this machine")
class RealKroldok(unittest.TestCase):
    def test_shield_wall_hits_left_out(self):
        matched = [dict(log=os.path.basename(KROLDOK), t_start=0.0, t_end=1e9)]
        fpl_logs.scan_logs([KROLDOK], matched, fpl_common.load_constants(), [])
        chk = fpl_logs.target_effects_check(matched)
        sw = chk["listed"]["Shield Wall"]
        self.assertGreater(sw["hits"], 200)
        self.assertEqual(sw["differ_from_base"], sw["hits"], "every hit under Shield Wall is a quarter of its base")
        self.assertEqual(chk["changed"]["hits"], 0, "every hit away from its base is under a listed aura "
                                                    "(killing blows included)")

    def test_survey_measures_a_quarter(self):
        consts = fpl_common.load_constants()
        hits = te.collect([KROLDOK], consts["character"]["guid"], 0, 4.0e9)
        row = {r["name"]: r for r in te.survey(hits, te.listed_lookup(consts, False), 20)}["Shield Wall"]
        self.assertAlmostEqual(row["ratio"], 0.25, delta=0.02)


STANCES = os.path.join(fpl_common.load_constants()["paths"].get("combat_log_archive") or "",
                       "Archive-WoWCombatLog-111826_203503.txt")


@unittest.skipUnless(os.path.isfile(STANCES), "the 18 November archive log isn't on this machine")
class RealStances(unittest.TestCase):
    def test_stance_hits_left_out(self):
        matched = [dict(log=os.path.basename(STANCES), t_start=0.0, t_end=1e9)]
        fpl_logs.scan_logs([STANCES], matched, fpl_common.load_constants(), [])
        chk = fpl_logs.target_effects_check(matched)
        self.assertGreater(chk["listed"]["Defensive Stance"]["hits"], 1000, "warrior mobs in Defensive Stance")
        self.assertGreater(chk["listed"]["Berserker Stance"]["hits"], 300, "Caverndeep Reavers in Berserker Stance")
        self.assertEqual(chk["changed"]["hits"], 0)


if __name__ == "__main__":
    unittest.main()
