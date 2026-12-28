"""Tests for pipeline/threat_join.py: the addon's threat samples (0.3.0) lined up with a combat log.

These check which log line lands in each interval, which mob a sample describes, the time shift, and
the Righteous Fury damage fit on synthetic data.
"""
import copy
import csv
import datetime as dt
import io
import os
import re
import tempfile
import unittest

import local_data


import checkout_paths  # noqa: F401  (the checkout root on the import path)
import log_clock
from pipeline import fpl_common
from pipeline import fpl_sv
from pipeline import threat_observations as tj

setUpModule = log_clock.read_as_local

ME = "Player-1-0000TEST"
MOB_A = "Creature-0-1-209-1-5650-00000000AA"
MOB_B = "Creature-0-1-209-1-5649-00000000BB"
T0 = dt.datetime(2026, 12, 12, 21, 0, 0)          # the pull's start, local time
ADV = ",".join([ME, "0000000000000000", "5000", "5000", "650", "83", "4700", "0", "0", "0", "0", "2000", "2441", "0",
                "-1.0", "-2.0", "1415", "1.0", "41"])


def stamp(sec):
    t = T0 + dt.timedelta(seconds=sec)
    return f"{t.month}/{t.day}/{t.year} {t:%H:%M:%S}.{t.microsecond // 1000:03d}-5"


def me_to(dst, name="Mob"):
    return f'{ME},"Tester",0x511,0x80000000,{dst},"{name}",0x10a48,0x80000000'


def swing(sec, dst, amount):
    return f"{stamp(sec)}  SWING_DAMAGE,{me_to(dst)},{ADV},{amount},{amount + 30},-1,1,0,0,0,nil,nil,nil"


def spell(sec, dst, spell_id, name, school, amount, event="SPELL_DAMAGE"):
    return (f'{stamp(sec)}  {event},{me_to(dst)},{spell_id},"{name}",0x{school:x},{ADV},'
            f"{amount},{amount},-1,{school},0,0,0,nil,nil,nil,ST")


def energize(sec, amount):
    return (f'{stamp(sec)}  SPELL_ENERGIZE,{ME},"Tester",0x511,0x80000000,{ME},"Tester",0x511,0x80000000,'
            f'1310925,"Shield Specialization",0x1,{ADV},{amount}.0000,0.0000,0,2441')


def cast_no_target(sec, spell_id, name):
    return (f'{stamp(sec)}  SPELL_CAST_SUCCESS,{ME},"Tester",0x511,0x80000000,0000000000000000,nil,0x80000000,'
            f'0x80000000,{spell_id},"{name}",0x2,{ADV}')


def died(sec, dst):
    return f'{stamp(sec)}  UNIT_DIED,0000000000000000,nil,0x80000000,0x80000000,{dst},"Mob",0x10a48,0x80000000,0'


def player_aura(sec, name, event):
    return f'{stamp(sec)}  {event},{me_to(ME, "Tester")},25780,"{name}",0x2,BUFF'


LOG = [
    f"{stamp(-5)}  COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,BUILD_VERSION,1.60.1,PROJECT_ID,18",
    swing(0.40, MOB_A, 60),                                  # interval 1 (0.0, 0.5]
    spell(0.45, MOB_A, 20425, "Seal of Fury", 2, 27),        # interval 1
    spell(0.90, MOB_B, 10300, "Retribution Aura", 2, 20, "DAMAGE_SHIELD"),   # another mob: never on A's rows
    spell(1.20, MOB_A, 20425, "Judgement of Fury", 2, 120),  # interval 2 (0.5, 1.3]
    energize(1.60, 85),                                      # interval 3 (1.3, 2.0]: other
    swing(1.80, MOB_A, 70),                                  # interval 3
    cast_no_target(2.10, 20922, "Consecration"),             # interval 4 (2.0, 3.0]: other
    swing(3.05, MOB_A, 50),                                  # interval 5 (3.0, 4.0]; with a +0.1 s shift: interval 4
    died(4.50, MOB_A),
]

# What 0.3.0 stores: serial 0 with a hidden GUID (the mob comes from the log), serial 1 set at 4.2 s.
THREAT = {
    "v": 1, "reads": 14, "stored": 8,
    "samples": ";".join([
        "0.000 1 3 100 255 0 0", "0.500 1 3 100 255 180 0", "1.300 1 3 100 255 504 0",
        "2.000 1 3 100 255 700 0", "3.000 1 3 100 255 700 0", "4.000 1 3 100 255 790 0",
        "4.200 - 1", "4.400 0 0 0 0 0 1"]),
    "targets": f"0 0.000 <secret> 45;1 4.200 {MOB_B} 45",
}


class ThreatJoinTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.log = os.path.join(cls.tmp.name, "WoWCombatLog-121226_205955.txt")
        with open(cls.log, "w", encoding="utf-8", newline="\r\n") as fh:
            fh.write("\n".join(LOG) + "\n")
        cls.consts = copy.deepcopy(fpl_common.load_constants())
        cls.consts["character"] = {"guid": ME}
        cls.pull = dict(id=7, date="2026-12-12 21:00:00", start=T0.timestamp(), duration=5.0, threat=dict(THREAT))
        cls.single = set(cls.consts["threat_join"]["single_target"])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def events(self):
        start = T0.timestamp()
        return tj.my_events([self.log], ME, start - 2, start + 6)

    def test_parse_threat(self):
        p = tj.parse_threat(THREAT)
        self.assertEqual(len(p["samples"]), 8)
        self.assertEqual(p["samples"][1], (0.5, dict(tanking=1.0, status=3.0, scaled=100.0, raw=255.0, value=180.0), 0))
        self.assertEqual(p["samples"][6], (4.2, None, 1))
        self.assertEqual(p["targets"], [(0, 0.0, None, 45.0), (1, 4.2, MOB_B, 45.0)])
        self.assertTrue(p["hidden_guid"])
        self.assertIsNone(tj.parse_threat(None))

    def test_events_are_mine_and_deaths(self):
        ev = self.events()
        kinds = [(e["kind"], e["ability"]) for e in ev]
        self.assertEqual(kinds, [("damage", "melee"), ("damage", "Seal of Fury"), ("damage", "Retribution Aura"),
                                 ("damage", "Judgement of Fury"), ("energize", "Shield Specialization"),
                                 ("damage", "melee"), ("cast", "Consecration"), ("damage", "melee"),
                                 ("died", "died")])
        self.assertEqual(ev[0]["amount"], 60)
        self.assertEqual(ev[0]["school"], 1)
        self.assertEqual(ev[3]["school"], 2)

    def test_intervals_put_each_line_in_its_interval(self):
        rows, spans = tj.intervals(self.pull, tj.parse_threat(THREAT), self.events(), 0.0, self.single)
        self.assertEqual(spans[0][:2], (MOB_A, "log"), "the hidden GUID comes from the mob you swung at")
        self.assertEqual(spans[1][:2], (MOB_B, "marker"))
        self.assertEqual([(r["t0"], r["t1"], r["delta"]) for r in rows],
                         [(0.0, 0.5, 180), (0.5, 1.3, 324), (1.3, 2.0, 196), (2.0, 3.0, 0), (3.0, 4.0, 90),
                          (0.0, 4.4, 0)])
        rows, (b_row,) = rows[:5], rows[5:]
        self.assertEqual({k: (a["n"], a["amount"]) for k, a in rows[0]["on_target"].items()},
                         {"melee": (1, 60), "Seal of Fury": (1, 27)})
        self.assertEqual(rows[1]["on_target"]["Judgement of Fury"]["amount"], 120)
        self.assertEqual(rows[2]["other"], {"Shield Specialization (energize)": 1})
        self.assertEqual(rows[3]["other"], {"Consecration (cast)": 1})
        self.assertEqual(rows[3]["on_target"], {})
        self.assertFalse(any("Retribution Aura" in r["on_target"] for r in rows), "another mob's hits stay out")
        # no interval across the change to another mob, nor from or to a sample without values
        self.assertTrue(all(r["serial"] == 0 and r["guid"] == MOB_A for r in rows))
        # MOB_B's first reading: a row from 0 at the pull's start, with its own hit in it
        self.assertEqual((b_row["serial"], b_row["guid"], b_row["first"]), (1, MOB_B, True))
        self.assertEqual(list(b_row["on_target"]), ["Retribution Aura"])
        self.assertFalse(tj.usable(b_row), "a first reading still at 0 after a hit means the game hadn't updated")

    def test_a_time_shift_moves_lines_between_intervals(self):
        rows, _ = tj.intervals(self.pull, tj.parse_threat(THREAT), self.events(), 0.1, self.single)
        by = {(r["t0"], r["t1"]): r for r in rows}
        self.assertIn("melee", by[(2.0, 3.0)]["on_target"], "3.05 s falls in (2.1, 3.1] with a 0.1 s shift")
        self.assertEqual(by[(3.0, 4.0)]["on_target"], {})

    def test_single_ability_ratios(self):
        rows, _ = tj.intervals(self.pull, tj.parse_threat(THREAT), self.events(), 0.0, self.single)
        r = tj.single_ability_ratios(rows)
        self.assertEqual(set(r), {"Judgement of Fury", "melee"})
        self.assertEqual(r["Judgement of Fury"]["n"], 1)
        self.assertAlmostEqual(r["Judgement of Fury"]["ratios"][0], 324 / 120)
        self.assertEqual(r["melee"]["n"], 1, "the melee interval with an energize in it is left out")
        self.assertAlmostEqual(r["melee"]["total_delta"] / r["melee"]["total_damage"], 90 / 50)

    def test_lag_scan_counts(self):
        data = [(self.pull, tj.parse_threat(THREAT), self.events())]
        (r,) = tj.lag_scan(data, [0.0], self.single)
        self.assertEqual((r["changes"], r["changes_with_events"], r["no_change"], r["no_change_without_events"]),
                         (4, 4, 1, 1))

    def test_unknown_target_when_two_mobs_have_the_same_number_of_hits(self):
        start = T0.timestamp()
        events = [dict(epoch=start + 1, kind="damage", ability="melee", dst=MOB_A),
                  dict(epoch=start + 2, kind="miss", ability="melee", dst=MOB_B)]
        self.assertIsNone(tj.infer_guid(events, start, start + 3, self.single))

    def test_rf_state_changes_use_log_aura_events_on_the_player(self):
        auras = ("Righteous Fury", "Blessing of Salvation", "Greater Blessing of Salvation")
        log = os.path.join(self.tmp.name, "buff-changes.txt")
        with open(log, "w", encoding="utf-8") as fh:
            fh.write("\n".join([LOG[0], player_aura(0.75, auras[0], "SPELL_AURA_REMOVED"),
                                player_aura(2.50, auras[1], "SPELL_AURA_APPLIED")]) + "\n")
        start = T0.timestamp()
        events = tj.my_events([log], ME, start, start + 5, auras)
        self.assertEqual([event["kind"] for event in events], ["player_aura", "player_aura"])
        pull = dict(self.pull, buffs=[25780], buffs_source="live")
        rows, _ = tj.intervals(pull, tj.parse_threat(THREAT), events, 0.0, self.single)
        tj.rf_state(pull, rows, events, 0.0, auras, {}, self.consts)
        self.assertEqual([row["rf_state"] for row in rows], ["up", "changed", "down", "changed", "salvation"])

    def test_missing_starting_buffs_do_not_count_as_righteous_fury_down(self):
        auras = ("Righteous Fury", "Blessing of Salvation")
        for source in ("cache", "unknown"):
            pull = dict(self.pull, buffs=[], buffs_source=source)
            rows, _ = tj.intervals(pull, tj.parse_threat(THREAT), [], 0.0, self.single)
            tj.rf_state(pull, rows, [], 0.0, auras, {}, self.consts)
            self.assertEqual({row["rf_state"] for row in rows}, {"unknown"})

        empty = dict(self.pull, buffs=[], buffs_source="cache", buffs_age_s=0.0)
        rows, _ = tj.intervals(empty, tj.parse_threat(THREAT), [], 0.0, self.single)
        tj.rf_state(empty, rows, [], 0.0, auras, {}, self.consts)
        self.assertEqual({row["rf_state"] for row in rows}, {"down"})

    def test_run_prints_and_writes_csv(self):
        out = io.StringIO()
        csv_path = os.path.join(self.tmp.name, "rows.csv")

        class Args:
            since = until = logs = lag = None
            pull = None
            lag_scan = True
            summary_only = False
            csv = csv_path

        db = dict(pulls=[dict(id=6, start=T0.timestamp() - 100, duration=3.0), self.pull])
        code = tj.run(db, self.consts, Args, out=out, log_paths=[self.log])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("pull #7", text)
        self.assertIn(MOB_A, text)
        self.assertIn("the log: the mob you hit most", text)
        self.assertIn("Judgement of Fury", text)
        self.assertIn("Time shift scan", text)
        with open(csv_path, encoding="utf-8") as fh:        # each mob's first reading adds a row: 5 + 2
            self.assertEqual(len(fh.read().strip().splitlines()), 1 + 7)

    def test_run_without_samples(self):
        out = io.StringIO()

        class Args:
            since = until = logs = lag = csv = None
            pull = None
            lag_scan = summary_only = False

        self.assertEqual(tj.run(dict(pulls=[dict(id=1, start=1.0)]), self.consts, Args, out=out, log_paths=[]), 1)
        self.assertIn("No pull with threat samples", out.getvalue())


class RighteousFuryFit(unittest.TestCase):
    CONSTS = fpl_common.load_constants()

    def rows(self, a, b, n=12):
        """Intervals with white swings and their seal procs, and with a Consecration tick alone: delta = a P + b H."""
        out = []
        for i in range(n):
            P, H = 100 + 7 * i, 20 + 3 * (i % 4)
            on = ({"melee": dict(n=1, amount=P, school=1), "Seal of Fury": dict(n=1, amount=H, school=2)} if i % 3
                  else {"Consecration": dict(n=1, amount=H, school=2)})
            p = sum(x["amount"] for k, x in on.items() if k == "melee")
            h = sum(x["amount"] for k, x in on.items() if k != "melee")
            out.append(dict(delta=a * p + b * h, died=False, other={}, on_target=on))
        out.append(dict(delta=999, died=False, other={}, on_target={"Holy Shield": dict(n=1, amount=94, school=2)}))
        out.append(dict(delta=999, died=False, other={"heal": 1}, on_target={"melee": dict(n=1, amount=90, school=1)}))
        out.append(dict(delta=None, died=False, other={}, on_target={"melee": dict(n=1, amount=90, school=1)}))
        return out

    def test_fit_recovers_both(self):
        f = tj.rf_fit(self.rows(1.8, 2.7), self.CONSTS)
        self.assertEqual(f["n"], 12)                     # Holy Shield, a heal and a missing reading are left out
        self.assertAlmostEqual(f["phys"], 1.8)
        self.assertAlmostEqual(f["holy"], 2.7)

    def test_threat_drops_are_not_used_for_the_damage_fit(self):
        rows = self.rows(1.8, 2.7)
        rows.append(dict(rows[0], delta=-10000))
        f = tj.rf_fit(rows, self.CONSTS)
        self.assertEqual(f["n"], 12)
        self.assertAlmostEqual(f["phys"], 1.8)
        self.assertAlmostEqual(f["holy"], 2.7)

    def test_lines_against_the_tooltip(self):
        text = " | ".join(tj.rf_lines(tj.rf_fit(self.rows(1.8, 2.7), self.CONSTS), (0.8, 0.9)))
        self.assertIn("a bonus to all threat of 80% (latest complete tooltip 80%)", text)
        self.assertIn("1.50 x physical: 1.50 if its Holy bonus adds", text)
        self.assertIn("1.90 if it multiplies", text)
        text = " | ".join(tj.rf_lines(tj.rf_fit(self.rows(133.0, 252.7), self.CONSTS), (0.8, 0.9)))
        self.assertIn("hundredths", text)
        self.assertIn("a bonus to all threat of 33%", text)
        self.assertIn("1.90 x physical", text)

    def test_too_few(self):
        self.assertIsNone(tj.rf_fit(self.rows(1.8, 2.7, n=5), self.CONSTS))
        self.assertIn("too few", tj.rf_lines(None, None)[0])

    def test_a_row_after_a_partly_counted_first_reading_stays_out(self):
        rows = burst_opener()
        f = tj.rf_fit(self.rows(1.8, 3.42) + [rows[1], rows[1]], self.CONSTS)
        self.assertEqual(f["n"], 12, "with two such rows the fit would read 2.18 and 1.98")
        self.assertAlmostEqual(f["phys"], 1.8)
        self.assertAlmostEqual(f["holy"], 3.42)


# Forever's UnitGUID and the log's GUID for one mob share only the unit type, map and NPC ID (fields 0, 3 and 5).
LOG_A = "Creature-0-6832-1-32142-3131-0000AAAA01"
LOG_B = "Creature-0-6832-1-32142-3131-0000BBBB02"
LOG_C = "Creature-0-6832-1-32142-3130-0000CCCC03"
MARK_A = "Creature-0-319-1-11903751-3131-5A44FE5D76"
MARK_A2 = "Creature-0-64721-1-9058001-3131-32DC067288"
MARK_C = "Creature-0-62815-1-5583137-3130-0221133167"
S = T0.timestamp()


def ev(sec, kind, ability, dst, amount=0, school=2, event=None):
    return dict(epoch=S + sec, ev=event or kind, kind=kind, ability=ability, dst=dst, amount=amount, school=school)


def threat(samples, targets):
    return tj.parse_threat(dict(samples=";".join(samples), targets=";".join(targets)))


def burst_opener():
    """9 Dec pull #102's opener with the mob kept alive: a white hit of 90 and its Seal of Fury and Retribution Aura
    procs just before the start, a first reading of 162 (the white hit alone at x1.8), then a white hit of 85 and a
    reading of 476. 314 = 85 x 1.8 + (27 + 20) x 3.42: the second change holds the procs the first reading missed."""
    events = [ev(-0.007, "damage", "melee", LOG_A, 90, 1), ev(-0.003, "damage", "Seal of Fury", LOG_A, 27),
              ev(-0.003, "damage", "Retribution Aura", LOG_A, 20), ev(0.5, "damage", "melee", LOG_A, 85, 1)]
    samples = ["0.103 1 3 100 255 162 0", "0.600 1 3 100 255 476 0"]
    rows, _ = tj.intervals(dict(id=1, start=S, duration=4.0), threat(samples, [f"0 0.000 {MARK_A} 10"]), events, 0.0,
                           set(fpl_common.load_constants()["threat_join"]["single_target"]), lead=1.0)
    return rows


class MatchingAndReadings(unittest.TestCase):
    SINGLE = set(fpl_common.load_constants()["threat_join"]["single_target"])
    PULL = dict(id=1, start=S, duration=4.0)

    def spans(self, events, targets, lead=0.0):
        return tj.target_spans(self.PULL, threat([], targets), events, self.SINGLE, 0.0, lead)

    def test_marker_matched_by_npc_id(self):
        events = [ev(0.4, "damage", "melee", LOG_A, 80, 1), ev(0.6, "damage", "Consecration", LOG_B, 9),
                  ev(1.4, "damage", "melee", LOG_A, 85, 1), ev(2.5, "damage", "melee", LOG_C, 90, 1)]
        spans = self.spans(events, [f"0 0.000 {MARK_A} 10", f"1 2.000 {MARK_C} 10"])
        self.assertEqual(spans[0][:2], (LOG_A, "npc"), "the NPC 3131 mob you swung at, not the one Consecration hit")
        self.assertEqual(spans[1][:2], (LOG_C, "npc"), "the only NPC 3130 mob you touched")

    def test_a_marker_in_the_log_is_used_as_it_is(self):
        events = [ev(0.4, "damage", "melee", LOG_A, 80, 1)]
        self.assertEqual(self.spans(events, [f"0 0.000 {LOG_A} 10"])[0][:2], (LOG_A, "marker"))

    def test_npc_match_tie_is_unknown(self):
        events = [ev(0.4, "damage", "melee", LOG_A, 80, 1), ev(1.4, "miss", "melee", LOG_B, 0, 1)]
        self.assertEqual(self.spans(events, [f"0 0.000 {MARK_A} 10"])[0][:2], (None, None))

    def test_two_markers_for_one_mob(self):
        events = [ev(0.4, "damage", "melee", LOG_A, 80, 1), ev(0.9, "damage", "Holy Strike", LOG_A, 84)]
        spans = self.spans(events, [f"0 0.000 {MARK_A} 10", f"1 2.000 {MARK_A2} 10"])
        self.assertEqual(spans[0][:2], (LOG_A, "npc"), "the marker you hit it under")
        self.assertEqual(spans[1][:2], (None, None), "the other marker of that NPC ID gets no mob")

    def test_opener_before_the_start_names_the_first_target(self):
        events = [ev(-0.005, "damage", "Holy Strike", LOG_A, 84), ev(0.3, "damage", "Consecration", LOG_B, 9)]
        targets = [f"0 0.000 {MARK_A} 10"]
        self.assertEqual(self.spans(events, targets)[0][:2], (None, None), "without the lead it's a tie at 0 hits")
        self.assertEqual(self.spans(events, targets, lead=1.0)[0][:2], (LOG_A, "npc"))
        rows, _ = tj.intervals(self.PULL, threat(["0.000 1 3 100 255 316 0"], targets), events, 0.0, self.SINGLE,
                               lead=1.0)
        (row,) = rows
        self.assertEqual((row["t0"], row["t1"], row["delta"], row["first"]), (-1.0, 0.0, 316, True))
        self.assertTrue(tj.usable(row), "one event before the first reading, and the reading moved")
        self.assertAlmostEqual(tj.single_ability_ratios(rows)["Holy Strike"]["ratios"][0], 316 / 84)

    def test_untargeted_casts_listed_add_no_threat(self):
        events = [ev(0.2, "cast", "Consecration", tj.NO_GUID), ev(0.3, "cast", "Holy Shield", tj.NO_GUID),
                  ev(0.4, "damage", "melee", LOG_A, 80, 1), ev(0.5, "cast", "Seal of Fury", tj.NO_GUID)]
        samples = ["0.100 1 3 100 255 50 0", "0.900 1 3 100 255 194 0"]
        rows, _ = tj.intervals(self.PULL, threat(samples, [f"0 0.000 {LOG_A} 10"]), events, 0.0, self.SINGLE,
                               no_threat_casts={"Consecration", "Holy Shield"})
        row = rows[-1]
        self.assertEqual(row["no_threat"], {"Consecration (cast)": 1, "Holy Shield (cast)": 1})
        self.assertEqual(row["other"], {"Seal of Fury (cast)": 1}, "a seal's cast isn't measured")
        rows, _ = tj.intervals(self.PULL, threat(samples, [f"0 0.000 {LOG_A} 10"]), events, 0.0, self.SINGLE)
        self.assertIn("Consecration (cast)", rows[-1]["other"], "unlisted, an untargeted cast still blocks the row")

    def test_lagging_reading_late_row_and_corpse(self):
        events = [ev(-0.001, "damage", "Judgement of Fury", LOG_A, 118), ev(1.5, "damage", "melee", LOG_A, 80, 1),
                  ev(2.2, "died", "died", LOG_A)]
        samples = ["0.100 1 3 100 255 0 0", "1.200 1 3 100 255 404 0", "1.800 1 3 100 255 548 0",
                   "2.500 1 3 100 255 0 0"]
        rows, _ = tj.intervals(self.PULL, threat(samples, [f"0 0.000 {LOG_A} 10"]), events, 0.0, self.SINGLE,
                               lead=1.0)
        first, late, ok, corpse = rows
        self.assertEqual((first["delta"], first["first"]), (0, True))
        self.assertFalse(tj.usable(first), "a 0 after Judgement: the game hadn't updated yet")
        self.assertTrue(late["late"])
        self.assertFalse(tj.usable(late), "+404 holds the Judgement from before it")
        self.assertTrue(tj.usable(ok))
        self.assertEqual(ok["delta"], 144)
        self.assertTrue(corpse["died"])
        rows, _ = tj.intervals(self.PULL, threat(samples + ["3.000 1 3 100 255 0 0"], [f"0 0.000 {LOG_A} 10"]),
                               events, 0.0, self.SINGLE, lead=1.0)
        self.assertTrue(rows[-1]["stale"])
        self.assertFalse(tj.usable(rows[-1]))

    def test_late_rows_are_marked_in_the_printout_and_the_csv(self):
        note = "late: the change may hold threat from before the last sample"
        events = [ev(-0.001, "damage", "Judgement of Fury", LOG_A, 118), ev(1.5, "damage", "melee", LOG_A, 80, 1),
                  ev(2.2, "died", "died", LOG_A)]
        parsed = threat(["0.100 1 3 100 255 0 0", "1.200 1 3 100 255 404 0", "1.800 1 3 100 255 548 0",
                         "2.500 1 3 100 255 0 0"], [f"0 0.000 {LOG_A} 10"])
        rows, spans = tj.intervals(self.PULL, parsed, events, 0.0, self.SINGLE, lead=1.0)
        out = io.StringIO()
        tj.print_pull(self.PULL, parsed, rows, spans, out)
        lines = {line.split()[0]: line for line in out.getvalue().splitlines() if re.match(r" +\d+\.\d\d ", line)}
        self.assertTrue(lines["1.20"].endswith("+404  -; " + note), "+404 with nothing of yours in its interval")
        self.assertEqual([t for t, line in lines.items() if note in line], ["1.20"])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "rows.csv")
            tj.write_csv(path, rows)
            with open(path, encoding="utf-8", newline="") as fh:
                got = [(r["t1"], r["change"], r["late"]) for r in csv.DictReader(fh)]
        self.assertEqual(got, [("0.100", "0.0", "False"), ("1.200", "404.0", "True"), ("1.800", "144.0", "False"),
                               ("2.500", "-548.0", "False")])
        # a late row in which the target died carries both notes
        events = [ev(-0.001, "damage", "Judgement of Fury", LOG_A, 117), ev(0.5, "damage", "melee", LOG_A, 81, 1),
                  ev(0.6, "died", "died", LOG_A)]
        parsed = threat(["0.000 1 3 100 255 0 0", "0.780 1 3 100 255 400 0"], [f"0 0.000 {LOG_A} 10"])
        rows, spans = tj.intervals(self.PULL, parsed, events, 0.0, self.SINGLE, lead=1.0)
        out = io.StringIO()
        tj.print_pull(self.PULL, parsed, rows, spans, out)
        self.assertIn("+400  melee 81 [1]; " + note + "; the target died\n", out.getvalue())

    def test_a_first_reading_after_several_events_makes_the_next_row_late(self):
        first, after = burst_opener()
        self.assertEqual((first["delta"], first["first"]), (162, True))
        self.assertFalse(tj.usable(first), "three events before the first reading: which it counted is ambiguous")
        self.assertEqual((after["t0"], after["t1"], after["delta"]), (0.103, 0.6, 314))
        self.assertTrue(after["late"], "+314 holds the procs from before it")
        self.assertFalse(tj.usable(after))
        self.assertNotIn("melee", tj.single_ability_ratios([first, after]), "314 / 85 = x3.69 for a white hit")
        # one Holy Strike before the first reading: the reading counts it, and the next interval stays usable
        events = [ev(-0.005, "damage", "Holy Strike", LOG_A, 84), ev(0.5, "damage", "melee", LOG_A, 85, 1)]
        samples = ["0.000 1 3 100 255 316 0", "0.600 1 3 100 255 469 0"]
        rows, _ = tj.intervals(self.PULL, threat(samples, [f"0 0.000 {MARK_A} 10"]), events, 0.0, self.SINGLE,
                               lead=1.0)
        first, after = rows
        self.assertTrue(tj.usable(first))
        self.assertEqual((after["delta"], after["late"]), (153, False))
        self.assertTrue(tj.usable(after))
        self.assertAlmostEqual(tj.single_ability_ratios(rows)["melee"]["ratios"][0], 1.8)

    def test_readings_pair_across_a_target_change_on_the_same_mob(self):
        events = [ev(-0.001, "damage", "Judgement of Fury", LOG_A, 117), ev(0.5, "damage", "melee", LOG_A, 80, 1)]
        samples = ["0.100 1 3 100 255 400 0", "0.410 - 1", "0.780 1 3 100 255 544 2"]
        targets = [f"0 0.000 {MARK_A} 10", "1 0.410 - 10", f"2 0.780 {MARK_A} 10"]
        rows, _ = tj.intervals(self.PULL, threat(samples, targets), events, 0.0, self.SINGLE, lead=1.0)
        self.assertEqual([(r["serial"], r["t0"], r["t1"], r["delta"]) for r in rows],
                         [(0, -1.0, 0.1, 400), (2, 0.1, 0.78, 144)])
        self.assertEqual(rows[1]["on_target"]["melee"]["amount"], 80)


class RighteousFuryState(unittest.TestCase):
    CONSTS = fpl_common.load_constants()
    AURAS = (CONSTS["names"]["righteous_fury"], "Blessing of Salvation", "Greater Blessing of Salvation")
    ROWS = [(0.0, 1.0), (1.0, 2.0), (2.0, 3.0)]

    def states(self, pull, events):
        rows = [dict(t0=a, t1=b) for a, b in self.ROWS]
        tj.rf_state(dict(dict(start=S), **pull), rows, events, 0.0, self.AURAS, {}, self.CONSTS)
        return [r["rf_state"] for r in rows]

    def aura(self, sec, event, name=None):
        return dict(epoch=S + sec, ev=event, kind="player_aura", ability=name or self.AURAS[0])

    def test_refresh_of_an_aura_that_is_up_changes_nothing(self):
        live = dict(buffs=[25780], buffs_source="live")
        self.assertEqual(self.states(live, [self.aura(1.5, "SPELL_AURA_REFRESH")]), ["up", "up", "up"])
        self.assertEqual(self.states(live, [self.aura(1.5, "SPELL_AURA_REMOVED")]), ["up", "changed", "down"])

    def test_a_cached_read_is_replayed_from_when_it_was_made(self):
        cached = dict(buffs=[25780], buffs_source="cache", buffs_age_s=60.0)
        self.assertEqual(self.states(cached, [self.aura(-30, "SPELL_AURA_REMOVED")]), ["down"] * 3)
        self.assertEqual(self.states(cached, [self.aura(-90, "SPELL_AURA_REMOVED")]), ["up"] * 3,
                         "a removal before the read is already in it")
        self.assertEqual(self.states(dict(cached, buffs_age_s=None), []), ["unknown"] * 3,
                         "a cached read without its age can't be dated")

    def test_a_log_restart_after_the_read_leaves_it_unknown(self):
        restart = dict(epoch=S - 10, ev="COMBAT_LOG_VERSION", kind="header", ability="log restart")
        cached = dict(buffs=[25780], buffs_source="cache", buffs_age_s=60.0)
        self.assertEqual(self.states(cached, [restart]), ["unknown"] * 3)
        self.assertEqual(self.states(dict(buffs=[25780], buffs_source="live"), [restart]), ["up"] * 3,
                         "a restart before a live read at the start doesn't matter")


class CachedBuffRead(unittest.TestCase):
    """A buff read cached 60 s before the pull reaches back for the Righteous Fury state only. Target matching, the
    intervals, the time-shift scan and the logging check use the pull's own log lines, as with a live read."""
    HEADER = f"{stamp(-100)}  COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,BUILD_VERSION,1.60.1,PROJECT_ID,18"
    EARLIER = [swing(-30, LOG_B, 80), died(-29, LOG_B)]      # a mob of the same NPC ID, from an earlier pull
    OWN = [spell(0.4, LOG_A, 20922, "Consecration", 2, 20), spell(1.4, LOG_A, 20922, "Consecration", 2, 20)]
    LIVE = dict(buffs_source="live")
    CACHED = dict(buffs_source="cache", buffs_age_s=60.0)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.consts = copy.deepcopy(fpl_common.load_constants())
        self.consts["character"] = {"guid": ME}

    def run_pull(self, lines, **buffs):
        """tj.run's output and CSV rows for one pull, Righteous Fury up in its buff read, readings 68 and 136."""
        log = os.path.join(self.tmp.name, "WoWCombatLog-121226_205820.txt")
        with open(log, "w", encoding="utf-8", newline="\r\n") as fh:
            fh.write("\n".join([self.HEADER] + lines) + "\n")
        csv_path = os.path.join(self.tmp.name, "rows.csv")

        class Args:
            since = until = logs = lag = pull = None
            lag_scan, summary_only, csv = True, False, csv_path

        record = dict(samples="0.500 1 3 100 255 68 0;1.500 1 3 100 255 136 0", targets=f"0 0.000 {MARK_A} 10")
        pull = dict(id=7, date="2026-12-12 21:00:00", start=S, duration=2.0, threat=record, buffs=[25780], **buffs)
        out = io.StringIO()
        self.assertEqual(tj.run(dict(pulls=[pull]), self.consts, Args, out=out, log_paths=[log]), 0)
        with open(csv_path, encoding="utf-8", newline="") as fh:
            return out.getvalue(), list(csv.DictReader(fh))

    def test_mobs_of_earlier_pulls_are_not_candidates(self):
        live, live_rows = self.run_pull(self.EARLIER + self.OWN, **self.LIVE)
        self.assertIn(f"target 0 from 0.00 s: {LOG_A} (the log: the mob of the marker's NPC ID)", live)
        self.assertRegex(live, r"0\.50 +68 +\+68  Consecration 20 \[2\]; from 0 at the pull's start\n")
        self.assertRegex(live, r"1\.50 +136 +\+68  Consecration 20 \[2\]\n")
        cached, cached_rows = self.run_pull(self.EARLIER + self.OWN, **self.CACHED)
        self.assertEqual(cached, live, "the same match, rows, summary and time-shift scan")
        self.assertEqual(cached_rows, live_rows)

    def test_a_pull_without_log_lines_of_its_own_is_logging_off(self):
        for buffs in (self.LIVE, self.CACHED):
            text, rows = self.run_pull(self.EARLIER, **buffs)
            self.assertIn("pull #7 2026-12-12 21:00:00: nothing of yours in the combat logs (logging off?)", text)
            self.assertIn("\n0 pull(s) with samples and log lines", text)
            self.assertNotIn(LOG_B, text, "not the mob that died 30 s before the pull")
            self.assertEqual(rows, [])

    def test_the_cached_read_is_still_replayed(self):
        removed = player_aura(-20, self.consts["names"]["righteous_fury"], "SPELL_AURA_REMOVED")
        lines = self.EARLIER[:1] + [removed] + self.EARLIER[1:] + self.OWN
        _, live_rows = self.run_pull(lines, **self.LIVE)
        _, cached_rows = self.run_pull(lines, **self.CACHED)
        self.assertEqual([r["rf_state"] for r in live_rows], ["up", "up"], "a removal before a live read is in it")
        self.assertEqual([r["rf_state"] for r in cached_rows], ["down", "down"], "removed 40 s after the cached read")
        self.assertEqual([dict(r, rf_state=None) for r in cached_rows], [dict(r, rf_state=None) for r in live_rows])


class RighteousFuryTooltip(unittest.TestCase):
    def test_latest_complete_snapshot(self):
        def snap(i, complete, all_threat, holy):
            text = (f"Increases all threat generated by {all_threat}%, and all threat generated by your Holy attacks "
                    f"by an additional {holy}%.")
            return dict(id=i, complete=complete, spellbook=dict(spells=[dict(name="Righteous Fury", desc=text)]))

        consts = fpl_common.load_constants()
        db = dict(snapshots=[snap(1, True, 33, 90), snap(2, True, 80, 90), snap(3, False, 50, 50)])
        self.assertEqual(tj.rf_tooltip(db, consts), (0.8, 0.9))
        self.assertIsNone(tj.rf_tooltip(dict(snapshots=[snap(3, False, 50, 50)]), consts))


SV = local_data.saved_variables(fpl_common.load_constants())


@unittest.skipUnless(os.path.exists(SV), "the game's SavedVariables aren't on this machine")
class RealDurotar(unittest.TestCase):
    """Forever client output: pulls #101 and #105 of 9 Dec (Durotar, 0.4.0) and their native log. Each opens with one
    Holy Strike of 84 logged 5 ms before the start, and the first reading is 316."""

    def test_markers_match_by_npc_id(self):
        db = fpl_sv.load_sv(SV)
        pulls = {p.get("id"): p for p in fpl_sv.as_list(db.get("pulls")) if isinstance(p, dict)}
        if not all(str((pulls.get(i) or {}).get("date", "")).startswith("2026-12-09 13:42")
                   and isinstance(pulls[i].get("threat"), dict) for i in (101, 105)):
            self.skipTest("pulls #101 and #105 of 9 Dec aren't in these SavedVariables")

        class Args:
            since = until = logs = lag = csv = None
            pull = [101, 105]
            lag_scan = summary_only = False

        out = io.StringIO()
        code = tj.run(db, fpl_common.load_constants(), Args, out=out)
        if code == 1 and "No combat log covers" in out.getvalue():
            self.skipTest("the 9 Dec Durotar log isn't on this machine")
        text = out.getvalue()
        self.assertEqual(code, 0)
        starts = re.findall(r"target 0 from 0\.00 s: (\S+) \((.+?)\)", text)
        self.assertEqual([how for _, how in starts], ["the log: the mob of the marker's NPC ID"] * 2)
        self.assertTrue(all(g.startswith("Creature-") and g.split("-")[5] == "3131" for g, _ in starts))
        self.assertRegex(text, r"Holy Strike\s+2\s+3\.762", "316 / 84 twice: x3.42 with Iron Creed's 10%")


if __name__ == "__main__":
    unittest.main()
