"""pipeline/recovery.py on made-up combat logs and gap records: combat windows and the gaps between them, readings
at a gap's edges, the healer, logged gains, the mana parts adding up, drinking taken out of an opening once, the
addon's records parsed (older pulls without one stay missing), the cache, and the report on empty and full data."""
import math
import tempfile
import unittest
from pathlib import Path

from pipeline import recovery as rc

ME = "Player-1-0000000A"
PRIEST = "Player-1-0000000B"
MOB = "Creature-0-1-1-1-1001-000000000A"
ZONE = 'ZONE_CHANGE,1176,"Zul\'Farrak",1'


def adv(guid, mana, cap=2000, x=1.0, y=2.0, cost=0, hp=1000):
    return f"{guid},0000000000000000,{hp},{hp},10,0,100,0,0,0,0,{mana},{cap},{cost},{x},{y},1,0.5,50"


def line(sec, body):
    m, s = divmod(sec, 60)
    return f"12/13/2026 21:{int(m):02d}:{s:06.3f}-5  {body}\n"


def swing(sec, mana, x=1.0):
    return line(sec, f'SWING_DAMAGE,{MOB},"Mob",0xa48,0x0,{ME},"Me",0x511,0x0,{adv(ME, mana, x=x)},'
                     f"50,60,-1,1,0,0,0,nil,nil,nil")


def cast(sec, who, mana, name="Holy Light", cost=0, x=1.0, cap=2000):
    return line(sec, f'SPELL_CAST_SUCCESS,{who},"P",0x512,0x0,0000000000000000,nil,0x80000000,0x80000000,'
                     f'1,"{name}",0x2,{adv(who, mana, cap=cap, cost=cost, x=x)}')


def heal(sec, mana):
    return line(sec, f'SPELL_HEAL,{PRIEST},"Priest",0x512,0x0,{ME},"Me",0x511,0x0,2060,"Greater Heal",0x2,'
                     f"{adv(PRIEST, mana, cap=3000)},500,500,0,0,nil")


def energize(sec, amount, name="Cannibalize", dst=ME):
    return line(sec, f'SPELL_PERIODIC_ENERGIZE,{ME},"Me",0x511,0x0,{dst},"Me",0x511,0x0,20578,"{name}",0x1,'
                     f"{adv(ME, 500)},{amount},0,0,2000")


def log_text():
    """Two pulls in Zul'Farrak with a 60 s gap. You end the first pull at 400 mana and open the next at 1,900, with a
    Cannibalize gain of 200 and a cast in the gap; the priest heals you at the end (1,000) and at the start (2,800)."""
    return "".join([
        line(0, ZONE),
        swing(1, 1000), swing(3, 700), swing(5, 400), heal(5.5, 1000),
        energize(20, 200), cast(30, ME, 900, name="Blessing of Kings", cost=0, x=5.0),
        swing(66, 1900), heal(66.5, 2800), swing(68, 1800), swing(70, 1700),
    ])


class Scan(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "WoWCombatLog-121326_210000.txt"
        self.path.write_text(log_text(), encoding="utf-8")

    def tearDown(self):
        self.dir.cleanup()

    def test_one_gap_with_edges_gains_casts_and_healer(self):
        [g] = rc.scan(self.path, ME)
        self.assertEqual((g.zone, g.instance, g.healer, g.hostile), ("Zul'Farrak", True, PRIEST, 0))
        self.assertAlmostEqual(g.seconds, 61.0)
        a, b = rc.edges(g.you, g.end, g.start)
        self.assertEqual((a.mana, b.mana), (400, 1900))
        self.assertEqual(g.gains, {"Cannibalize": 200})
        self.assertEqual([c[1] for c in g.casts], ["Blessing of Kings"])
        rate, net, seconds, capped = rc.healer_rate(g)
        self.assertEqual(net, 1800)
        self.assertFalse(capped)

    def test_parts_add_up_to_the_change(self):
        [g] = rc.scan(self.path, ME)
        for episodes in (None, [], [rc.Episode(0, 1135, "drink", g.end + 10, 30.0, g.end + 40, "finished")]):
            parts = rc.gap_parts(g, (20.0, 2.0), episodes)
            total = (parts["logged"] - parts["costs"] + parts["regeneration"] + (parts["drinking"] or 0)
                     + parts["other"])
            self.assertAlmostEqual(total, parts["net"])
        self.assertIsNone(rc.gap_parts(g, (20.0, 2.0), None)["drinking"])
        self.assertEqual(rc.gap_parts(g, (20.0, 2.0), [])["drinking"], 0.0)
        drank = rc.gap_parts(g, (20.0, 2.0), [rc.Episode(0, 1135, "drink", g.end + 10, 30.0, g.end + 40, "finished")])
        self.assertGreater(drank["drinking"], 0)
        self.assertEqual(drank["other"], 0)

    def test_casts_in_the_gap_are_paid_for(self):
        # A 100-mana blessing in the gap and a 150-mana seal just before the first hostile exchange: both are costs
        # in the gap, and each restarts the five-second rule.
        text = log_text().replace(cast(30, ME, 900, name="Blessing of Kings", cost=0, x=5.0),
                                  cast(30, ME, 900, name="Blessing of Kings", cost=100, x=5.0))
        text = text.replace(swing(66, 1900), cast(65.5, ME, 1900, name="Seal of Fury", cost=150) + swing(66, 1900))
        self.path.write_text(text, encoding="utf-8")
        [g] = rc.scan(self.path, ME)
        parts = rc.gap_parts(g, (20.0, 2.0), [])
        self.assertEqual((parts["costs"], parts["net"]), (250, 1500))
        self.assertLess(parts["regeneration"], rc.regeneration(20.0, 2.0, g.end, g.start, None))
        total = parts["logged"] - parts["costs"] + parts["regeneration"] + parts["drinking"] + parts["other"]
        self.assertAlmostEqual(total, parts["net"])

    def test_an_opening_read_from_your_own_cast_counts_its_cost_back(self):
        at_end = rc.Reading(10.0, 400, 2000, 1, 1, 0.0, 0.0)
        opener = rc.Reading(20.0, 1750, 2000, 1, 1, 0.0, 0.0, cost=150)
        g = rc.Gap(log="x", zone="z", instance=True, end=10.0, start=20.0, pull_before=5.0, you=[at_end, opener])
        self.assertEqual(rc.gap_parts(g, (20.0, 2.0), [])["net"], 1500)
        self.assertEqual(rc.gap_parts(g, (20.0, 2.0), [])["open_share"], 0.95)

    def test_a_drink_is_taken_out_of_an_opening_once(self):
        [g] = rc.scan(self.path, ME)
        drank = rc.gap_parts(g, (20.0, 2.0), [rc.Episode(0, 1135, "drink", g.end + 10, 30.0, g.end + 40, "finished")])
        opening = 1900
        once = rc.without_drinks(opening, drank)
        self.assertAlmostEqual(once, opening - drank["drinking"])
        self.assertEqual(rc.without_drinks(opening, rc.gap_parts(g, (20.0, 2.0), [])), opening)
        self.assertEqual(rc.without_drinks(opening, None), opening)

    def test_a_short_fight_inside_a_gap_is_marked(self):
        extra = swing(40, 900)
        text = log_text().replace(cast(30, ME, 900, name="Blessing of Kings", cost=0, x=5.0), extra)
        self.path.write_text(text, encoding="utf-8")
        [g] = rc.scan(self.path, ME)
        self.assertEqual(g.hostile, 1)
        self.assertEqual(rc.analyse([g], [], [])["rows"], [])

    def test_the_cache_reads_a_log_once(self):
        root = Path(self.dir.name)
        first = rc.scan_logs([self.path], ME, root)
        real = rc.scan
        rc.scan = lambda *a: self.fail("read again")
        try:
            again = rc.scan_logs([self.path], ME, root)
        finally:
            rc.scan = real
        self.assertEqual(len(first[self.path.name]), len(again[self.path.name]))
        self.assertEqual(again[self.path.name][0].gains, {"Cannibalize": 200})


class Regeneration(unittest.TestCase):
    def test_spirit_waits_for_the_five_second_rule(self):
        self.assertAlmostEqual(rc.regeneration(20.0, 2.0, 0.0, 10.0, None), 200.0)
        self.assertAlmostEqual(rc.regeneration(20.0, 2.0, 0.0, 10.0, 0.0), 2.0 * 10 + 18.0 * (10 - 4.6))
        self.assertEqual(rc.regeneration(20.0, 2.0, 5.0, 5.0, None), 0.0)


class AddonRecords(unittest.TestCase):
    def db(self):
        rec = {"v": 1, "why": "pull", "ended": 40, "moving_s": 10, "still_s": 30, "moves": "0 1;10 0",
               "auras": "0 1135 drink 12 30 40 combat 83;1 1135 drink 5 30 35 finished ?;0 1127 food 12 30 40 combat ?",
               "ticks": "13 14 15", "ladder": "35 60 110", "mana": "0 1;20 2;30 3",
               "party": "Player-1-0000000B HEALER PRIEST 3000", "reads": {"aura_plain": 4}}
        return {"pulls": [{"id": 1, "start": 900.0, "stop": 1000.0},
                          {"id": 2, "start": 1040.0, "stop": 1060.0, "recovery": rec}]}

    def test_older_pulls_have_no_record_and_newer_ones_parse(self):
        [a] = rc.addon_gaps(self.db())
        self.assertEqual((a.pull_id, a.why, a.ended), (2, "pull", 1100.0))
        self.assertEqual([(e.member, e.kind, e.how) for e in a.episodes],
                         [(0, "drink", "combat"), (1, "drink", "finished"), (0, "food", "combat")])
        self.assertEqual(a.steps[-1], (1090.0, 3))
        self.assertEqual(a.ticks, [1073.0, 1074.0, 1075.0])
        self.assertEqual(rc.drink_seconds(a.episodes, 0), 28.0)
        self.assertEqual(rc.drink_seconds(a.episodes, 1), 30.0)
        self.assertEqual(rc._together([e for e in a.episodes if e.member == 0]), 1)
        self.assertEqual(rc._first_ticks([a]), [1.0])

    def test_you_and_the_healer_drinking_at_once_and_the_wait_to_the_pull(self):
        [a] = rc.addon_gaps(self.db())
        healer = rc.healer_member(a, PRIEST)
        self.assertEqual(healer, 1)
        self.assertIsNone(rc.healer_member(a, "Player-1-00000099"))
        # You drank 1072 to 1100 (cut by combat), the healer 1065 to 1095.
        self.assertEqual(rc.overlap(a.episodes, 0, healer), 23.0)
        self.assertEqual(rc.drink_to_pull(a.episodes, healer, 1100.0), 5.0)
        self.assertEqual(rc.drink_to_pull(a.episodes, 0, 1100.0), 0.0)
        self.assertIsNone(rc.drink_to_pull(a.episodes, 3, 1100.0))

    def test_overlapping_drinks_count_once(self):
        eps = [rc.Episode(0, 1, "drink", 0, 30, 20, "stopped"), rc.Episode(0, 2, "both", 10, 30, 25, "stopped")]
        self.assertEqual(rc.drink_seconds(eps), 25)
        self.assertEqual(rc.drink_seconds(eps, since=5, until=15), 10)


class Report(unittest.TestCase):
    def test_empty_and_full(self):
        text = rc.report({"rows": [], "addon": []})
        self.assertIn("No record yet", text)
        self.assertIn("no data", text)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "WoWCombatLog-121326_210000.txt"
            path.write_text(log_text(), encoding="utf-8")
            gaps = rc.scan(path, ME)
        db = AddonRecords().db()
        db["pulls"][1]["stop"] = gaps[0].end
        result = rc.analyse(gaps, rc.addon_gaps(db), [])
        self.assertEqual(result["rows"][0]["addon"], 2)
        text = rc.report(result)
        self.assertIn("Your episodes: 2", text)
        self.assertNotIn("nan", text)
        self.assertFalse(math.isnan(result["rows"][0]["seconds"]))


if __name__ == "__main__":
    unittest.main()
