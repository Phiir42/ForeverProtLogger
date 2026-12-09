"""Tests for scripts/threat_join.py: the addon's threat samples (0.3.0) lined up with a combat log.

These check which log line lands in each interval, which mob a sample describes, the time shift, and
the Righteous Fury damage fit on synthetic data.
"""
import copy
import datetime as dt
import io
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import fpl_export as fe  # noqa: E402
import threat_join as tj  # noqa: E402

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
        cls.consts = copy.deepcopy(fe.load_constants())
        cls.consts["character"]["guid"] = ME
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
                         [(0.0, 0.5, 180), (0.5, 1.3, 324), (1.3, 2.0, 196), (2.0, 3.0, 0), (3.0, 4.0, 90)])
        self.assertEqual({k: (a["n"], a["amount"]) for k, a in rows[0]["on_target"].items()},
                         {"melee": (1, 60), "Seal of Fury": (1, 27)})
        self.assertEqual(rows[1]["on_target"]["Judgement of Fury"]["amount"], 120)
        self.assertEqual(rows[2]["other"], {"Shield Specialization (energize)": 1})
        self.assertEqual(rows[3]["other"], {"Consecration (cast)": 1})
        self.assertEqual(rows[3]["on_target"], {})
        self.assertFalse(any("Retribution Aura" in r["on_target"] for r in rows), "another mob's hits stay out")
        # no interval across the target change, nor from or to a sample without values
        self.assertTrue(all(r["serial"] == 0 for r in rows))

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
        with open(csv_path, encoding="utf-8") as fh:
            self.assertEqual(len(fh.read().strip().splitlines()), 1 + 5)

    def test_run_without_samples(self):
        out = io.StringIO()

        class Args:
            since = until = logs = lag = csv = None
            pull = None
            lag_scan = summary_only = False

        self.assertEqual(tj.run(dict(pulls=[dict(id=1, start=1.0)]), self.consts, Args, out=out, log_paths=[]), 1)
        self.assertIn("No pull with threat samples", out.getvalue())


class RighteousFuryFit(unittest.TestCase):
    CONSTS = fe.load_constants()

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


if __name__ == "__main__":
    unittest.main()
