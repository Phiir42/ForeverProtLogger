"""pipeline/recovery.py on made-up combat logs and gap records: combat windows and the gaps between them, readings
at a gap's edges, the healer, logged gains, the mana parts adding up, drinking taken out of an opening once, the
addon's records parsed (older pulls without one stay missing), the cache, and the report on empty and full data."""
import json
import math
import tempfile
import unittest
from pathlib import Path

from pipeline import recovery as rc
from pipeline import recovery_drinks as rc_drinks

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


def record(episodes=(), ladder=(), steps=(), ticks=(), reads=None, level=55, ended=4.0e9):
    """An addon record with readable auras unless reads says otherwise, kept until ended (epoch; default after every
    gap here)."""
    return rc.AddonGap(2, 0.0, "pull", ended, None, None, [], list(episodes), list(ticks), list(ladder), list(steps),
                       [], {"aura_plain": 2, "aura_hidden": 0} if reads is None else reads, level)


def measured_drink(g, start=20.0, rise_at=(27.0, 47.0)):
    """A Drink 1135 from g.end + start for 30 s with power updates every 2 s and ladder crossings of 400 and 1000 at
    g.end + rise_at: 600 mana in 20 s, 30 a second in all."""
    t0 = g.end + start
    ep = rc.Episode(0, 1135, "drink", t0, 30.0, t0 + 30, "finished")
    ticks = [t0 + 2 * i for i in range(16)]
    steps = [(t0, 1), (g.end + rise_at[0], 2), (g.end + rise_at[1], 4)]
    return ep, record([ep], [100, 400, 700, 1000, 1300], steps, ticks)


class SimpleGap:
    end = 0.0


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
        unmeasured = record([rc.Episode(0, 1135, "drink", g.end + 10, 30.0, g.end + 40, "finished")])
        for addon in (None, record(), unmeasured, measured_drink(g)[1]):
            parts = rc.gap_parts(g, (2.0, 0.0), addon)
            total = (parts["logged"] - parts["costs"] + parts["regeneration"] + (parts["drinking"] or 0)
                     + parts["other"])
            self.assertAlmostEqual(total, parts["net"])
        none = rc.gap_parts(g, (2.0, 0.0), None)
        self.assertEqual((none["drinking"], none["drink_evidence"]), (None, "no record"))
        self.assertEqual(rc.gap_parts(g, (2.0, 0.0), record())["drinking"], 0.0)
        # A drink the ladder couldn't measure leaves its mana in `other` instead of taking the whole rest.
        seen = rc.gap_parts(g, (2.0, 0.0), unmeasured)
        self.assertEqual((seen["drinking"], seen["drink_evidence"], seen["drink_seconds"]), (None, "unmeasured", 30))
        self.assertGreater(seen["other"], 0)

    def test_a_drink_with_unrelated_gains_elsewhere_in_the_gap(self):
        # Cannibalize gives 200 at 20 s, before the drink; the drink's ladder rises 600 in 20 s with 2 a second of
        # regeneration, so the drink's own rate is 28 a second over its 30 s: 840, not the gap's whole rest.
        [g] = rc.scan(self.path, ME)
        ep, rec = measured_drink(g)
        parts = rc.gap_parts(g, (2.0, 0.0), rec)
        self.assertEqual(parts["drink_evidence"], "measured")
        self.assertAlmostEqual(parts["drinking"], 840)
        self.assertLessEqual(parts["drinking_low"], 840)
        self.assertGreaterEqual(parts["drinking_high"], 840)
        rest = parts["net"] - parts["logged"] + parts["costs"] - parts["regeneration"]
        self.assertAlmostEqual(parts["other"], rest - 840)
        self.assertEqual(parts["logged"], 200)
        r = rc_drinks.episode_rate(rec, ep, lambda t0, t1: 2.0 * (t1 - t0), g.gain_times)
        self.assertEqual((r.total, r.drink, r.crossings), (30.0, 28.0, 2))
        self.assertLess(r.low, r.drink)
        self.assertGreater(r.high, r.drink)
        # Without the snapshot's regeneration the drink's own share is unknown, not the whole rise.
        self.assertEqual(rc.gap_parts(g, None, rec)["drink_evidence"], "unmeasured")

    def test_unbounded_drinks_keep_the_median_bound_open(self):
        rates = [dict(spell=1135, level=55, drink=30.0, low=25.0, high=h, total=32.0) for h in (None, None, 40.0)]
        text = rc.report({"rows": [], "addon": [rc.asdict(measured_drink(SimpleGap)[1])], "drink_rates": rates})
        self.assertIn("25.0 or more", text)

    def test_hidden_auras_are_missing_not_zero(self):
        [g] = rc.scan(self.path, ME)
        hidden = rc.gap_parts(g, (2.0, 0.0), record(reads={"aura_plain": 0, "aura_hidden": 3}))
        self.assertEqual((hidden["drinking"], hidden["drink_evidence"], hidden["drink_seconds"]),
                         (None, "hidden", None))
        self.assertIsNone(rc.without_drinks(1900, hidden))
        self.assertEqual(rc.gap_parts(g, (2.0, 0.0), record(reads={}))["drink_evidence"], "hidden")

    def test_several_and_interrupted_drinks(self):
        # A drink of 1135 cut short by moving with no crossing, then a measured one of the same spell: alone it is
        # unmeasured; with the pooled rate of its spell and level it borrows 28 a second.
        [g] = rc.scan(self.path, ME)
        ep, rec = measured_drink(g)
        cut = rc.Episode(0, 1135, "drink", g.end + 8, 30.0, g.end + 13, "moved")
        rec.episodes.append(cut)
        alone = rc.gap_parts(g, (2.0, 0.0), rec)
        self.assertEqual((alone["drink_evidence"], alone["drinking"], alone["drink_seconds"]), ("unmeasured", None, 35))
        pooled = rc.gap_parts(g, (2.0, 0.0), rec, {(1135, 55): 28.0})
        self.assertEqual(pooled["drink_evidence"], "pooled")
        self.assertAlmostEqual(pooled["drinking"], 28.0 * 35)

    def test_drinking_never_exceeds_what_the_gap_gained(self):
        # Full mana: the reading at the next pull is at maximum, so the drink's estimate is cut to the room left.
        [g] = rc.scan(self.path, ME)
        g.you = [r if r.t < g.start else rc.Reading(r.t, 2000, 2000, r.hp, r.hp_max, r.x, r.y) for r in g.you]
        parts = rc.gap_parts(g, (2.0, 0.0), measured_drink(g)[1])
        room = parts["net"] - parts["logged"] + parts["costs"]
        self.assertTrue(parts["capped"])
        self.assertLessEqual(parts["drinking"], room)
        self.assertLessEqual(parts["drinking_high"], room)

    def test_casts_in_the_gap_are_paid_for(self):
        # A 100-mana blessing in the gap and a 150-mana seal just before the first hostile exchange: both are costs
        # in the gap, and each restarts the five-second rule.
        text = log_text().replace(cast(30, ME, 900, name="Blessing of Kings", cost=0, x=5.0),
                                  cast(30, ME, 900, name="Blessing of Kings", cost=100, x=5.0))
        text = text.replace(swing(66, 1900), cast(65.5, ME, 1900, name="Seal of Fury", cost=150) + swing(66, 1900))
        self.path.write_text(text, encoding="utf-8")
        [g] = rc.scan(self.path, ME)
        parts = rc.gap_parts(g, (20.0, 2.0), record())
        self.assertEqual((parts["costs"], parts["net"]), (250, 1500))
        self.assertLess(parts["regeneration"], rc.regeneration(20.0, 2.0, g.end, g.start, None))
        total = parts["logged"] - parts["costs"] + parts["regeneration"] + parts["drinking"] + parts["other"]
        self.assertAlmostEqual(total, parts["net"])

    def test_a_cast_is_read_before_it_is_paid(self):
        # The pull ends on a 100-mana cast at 500 mana, and the next opens on a 150-mana cast at 1,900.
        at_end = rc.Reading(10.0, 500, 2000, 1, 1, 0.0, 0.0, cost=100)
        opener = rc.Reading(20.0, 1900, 2000, 1, 1, 0.0, 0.0, cost=150)
        g = rc.Gap(log="x", zone="z", instance=True, end=10.0, start=20.0, pull_before=5.0, you=[at_end, opener])
        self.assertEqual(rc.gap_parts(g, (20.0, 2.0), record())["net"], 1500)
        self.assertEqual(rc.gap_parts(g, (20.0, 2.0), record())["open_share"], 0.95)
        self.assertEqual(rc.gap_parts(g, (20.0, 2.0), record())["end_share"], 0.2)

    def test_a_drink_is_taken_out_of_an_opening_once(self):
        [g] = rc.scan(self.path, ME)
        drank = rc.gap_parts(g, (2.0, 0.0), measured_drink(g)[1])
        opening = 1900
        self.assertAlmostEqual(rc.without_drinks(opening, drank), opening - 840)
        self.assertEqual(rc.without_drinks(opening, rc.gap_parts(g, (2.0, 0.0), record())), opening)
        self.assertEqual(rc.without_drinks(opening, None), opening)
        unmeasured = record([rc.Episode(0, 1135, "drink", g.end + 10, 30.0, g.end + 40, "finished")])
        self.assertIsNone(rc.without_drinks(opening, rc.gap_parts(g, (2.0, 0.0), unmeasured)))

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


    def test_a_damaged_cache_is_rescanned(self):
        root = Path(self.dir.name)
        for bad in ("null", "[]", '{"version": %d, "logs": null}' % rc.SCAN_VERSION,
                    '{"version": %d, "guid": "%s", "logs": {"%s": {"fingerprint": 1, "gaps": [{}]}}}'
                    % (rc.SCAN_VERSION, ME, self.path.name),
                    '{"version": %d, "guid": "%s", "logs": {"gone.txt": {"gaps": [{"x": 1}]}, "w": 3}}'
                    % (rc.SCAN_VERSION, ME)):
            (root / rc.CACHE).write_text(bad, encoding="utf8")
            out = rc.scan_logs([self.path], ME, root)
            self.assertEqual(list(out), [self.path.name], bad)
            self.assertEqual(len(out[self.path.name]), 1, bad)

    def test_a_failed_report_never_stops_the_refresh(self):
        from pipeline import fpl_logs
        root = Path(self.dir.name)
        (root / rc.CACHE).write_text('{"version": %d, "logs": {"a": {"gaps": [{}]}}}' % rc.SCAN_VERSION,
                                     encoding="utf8")
        real_find, real_refresh = fpl_logs.find_logs, rc.refresh
        fpl_logs.find_logs = lambda *a: [self.path]
        try:
            line = rc.refresh_line({"character": {"guid": ME}}, {"pulls": []}, root, [])
            self.assertTrue(line.startswith("Updated recovery.md"), line)

            def broken(*a):
                raise TypeError("damaged")
            rc.refresh = broken
            self.assertTrue(rc.refresh_line({}, {}, root, []).startswith("Could not update"))
        finally:
            fpl_logs.find_logs, rc.refresh = real_find, real_refresh

    def test_a_log_moved_to_its_archive_name_counts_once(self):
        root = Path(self.dir.name)
        rc.scan_logs([self.path], ME, root)
        moved = self.path.with_name("Archive-" + self.path.name)
        self.path.rename(moved)
        out = rc.scan_logs([moved], ME, root)
        self.assertEqual(sum(len(v) for v in out.values()), 1)

    def test_another_characters_cache_is_dropped(self):
        root = Path(self.dir.name)
        rc.scan_logs([self.path], ME, root)
        self.assertEqual(rc.scan_logs([], PRIEST, root), {})

    def test_the_healers_costs_count_only_between_its_readings(self):
        # The priest's last reading of the pull is its own 400-mana heal just after the fight, cast at 1,000 mana. The
        # next reading is 1,000 mana again, so the healer gained the 400.
        text = log_text().replace(heal(5.5, 1000), cast(5.5, PRIEST, 1000, name="Greater Heal", cost=400, cap=3000))
        text = text.replace(heal(66.5, 2800), heal(66.5, 1000))
        self.path.write_text(text, encoding="utf-8")
        [g] = rc.scan(self.path, ME)
        self.assertEqual(rc.healer_rate(g)[1], 400)

    def test_an_opening_full_before_its_cast_is_capped(self):
        at_end = rc.Reading(10.0, 400, 2000, 1, 1, 0.0, 0.0)
        opener = rc.Reading(20.0, 2000, 2000, 1, 1, 0.0, 0.0, cost=300)
        g = rc.Gap(log="x", zone="z", instance=True, end=10.0, start=20.0, pull_before=5.0, you=[at_end, opener],
                   healer="h", healer_readings=[at_end, opener])
        self.assertTrue(rc.gap_parts(g, (20.0, 2.0), record())["capped"])
        self.assertTrue(rc.healer_rate(g)[3])

    def test_the_healers_gain_before_its_first_reading_of_the_pull_counts(self):
        # Mana Spring gives the priest 200 just after the next pull's first exchange and before its first reading.
        spring = line(66.2, f'SPELL_PERIODIC_ENERGIZE,{ME},"Me",0x511,0x0,{PRIEST},"Priest",0x512,0x0,10491,'
                            f'"Mana Spring",0x8,{adv(ME, 1900)},200,0,0,3000')
        self.path.write_text(log_text().replace(heal(66.5, 2800), spring + heal(66.5, 2800)), encoding="utf-8")
        [g] = rc.scan(self.path, ME)
        self.assertEqual(rc.healer_rate(g)[1], 1600)

    def test_a_cached_gap_with_a_wrong_field_type_is_rescanned(self):
        root = Path(self.dir.name)
        rc.scan_logs([self.path], ME, root)
        data = json.loads((root / rc.CACHE).read_text(encoding="utf8"))
        data["logs"][self.path.name]["gaps"][0]["start"] = None
        data["logs"]["gone.txt"] = {"fingerprint": [1, 2, ME], "gaps": [{**data["logs"][self.path.name]["gaps"][0],
                                                                         "you": [{"t": "x"}]}]}
        (root / rc.CACHE).write_text(json.dumps(data), encoding="utf8")
        out = rc.scan_logs([self.path], ME, root)
        self.assertEqual(list(out), [self.path.name])
        self.assertIsInstance(out[self.path.name][0].start, float)

    def test_cached_collections_of_the_wrong_shape_are_rescanned(self):
        root = Path(self.dir.name)
        rc.scan_logs([self.path], ME, root)
        good = json.loads((root / rc.CACHE).read_text(encoding="utf8"))["logs"][self.path.name]
        for field, bad in (("gains", None), ("gains", {"x": "y"}), ("casts", [[1]]), ("casts", None),
                           ("healer_gains", [["a", 1]]), ("healer_costs", 5), ("zone", 3), ("hostile", "1")):
            entry = json.loads(json.dumps(good))
            entry["gaps"][0][field] = bad
            data = {"version": rc.SCAN_VERSION, "guid": ME, "logs": {self.path.name: entry}}
            (root / rc.CACHE).write_text(json.dumps(data), encoding="utf8")
            out = rc.scan_logs([self.path], ME, root)
            self.assertEqual(out[self.path.name][0].gains, {"Cannibalize": 200}, field)
            rc.gap_parts(out[self.path.name][0], (20.0, 2.0), record())

    def test_a_cache_written_in_another_time_zone_is_rescanned(self):
        root = Path(self.dir.name)
        rc.scan_logs([self.path], ME, root)
        real_clock, real_scan, calls = rc._clock, rc.scan, []
        rc._clock = lambda: [real_clock()[0] + 3600, real_clock()[1] + 3600, ["X", "Y"]]
        rc.scan = lambda *a: calls.append(a) or real_scan(*a)
        try:
            rc.scan_logs([self.path], ME, root)
        finally:
            rc._clock, rc.scan = real_clock, real_scan
        self.assertEqual(len(calls), 1)

    def test_a_drink_near_full_mana_is_never_negative(self):
        at_end = rc.Reading(10.0, 1900, 2000, 1, 1, 0.0, 0.0)
        full = rc.Reading(20.0, 2000, 2000, 1, 1, 0.0, 0.0)
        g = rc.Gap(log="x", zone="z", instance=True, end=10.0, start=20.0, pull_before=5.0, you=[at_end, full])
        ep = rc.Episode(0, 1135, "drink", 11.0, 30.0, 20.0, "combat")
        rec = record([ep], [100, 1900, 1950], [(11.0, 1), (12.0, 2), (19.0, 3)], [11.0 + i for i in range(9)])
        parts = rc.gap_parts(g, (40.0, 2.0), rec)
        self.assertGreaterEqual(parts["drinking"], 0)
        self.assertLessEqual(rc.without_drinks(2000, parts), 2000)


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
        self.assertEqual(rc._together([e for e in a.episodes if e.member == 0]), True)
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

    def test_the_addons_standing_share_uses_its_own_time(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "WoWCombatLog-121326_210000.txt"
            path.write_text(log_text(), encoding="utf-8")
            gaps = rc.scan(path, ME)
        db = self.db()
        db["pulls"][1]["stop"] = gaps[0].end
        [row] = rc.analyse(gaps, rc.addon_gaps(db), [])["rows"]
        self.assertEqual(row["still_addon"], 0.75)

    def test_damaged_reads_and_unfinished_records(self):
        db = self.db()
        db["pulls"][1]["recovery"]["reads"] = [123]
        [a] = rc.addon_gaps(db)
        self.assertEqual(a.reads, {})
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "WoWCombatLog-121326_210000.txt"
            path.write_text(log_text(), encoding="utf-8")
            gaps = rc.scan(path, ME)
        db["pulls"][1]["stop"] = gaps[0].end
        db["pulls"][1]["recovery"] = {"v": 1, "why": "open"}
        [row] = rc.analyse(gaps, rc.addon_gaps(db), [])["rows"]
        self.assertIsNone(row["parts"]["drinking"])
        self.assertIsNone(row["drink_s"])

    def test_eating_and_drinking_together_counts_gaps(self):
        eps = [rc.Episode(0, 1, "both", 0, 30, 20, "stopped"), rc.Episode(0, 2, "both", 25, 30, 40, "stopped")]
        gap = rc.AddonGap(1, 0.0, "pull", 50.0, None, None, [], eps, [], [], [], [], {})
        self.assertIn("Eating and drinking at once: 1 gaps", rc.report({"rows": [], "addon": [rc.asdict(gap)]}))

    def test_records_outside_dungeon_gaps_are_counted_apart(self):
        result = rc.analyse([], rc.addon_gaps(self.db()), [])
        self.assertEqual((result["addon"], result["addon_other"]), ([], 1))
        self.assertIn("1 record outside", rc.report(result))

    def test_overlapping_drinks_count_once(self):
        eps = [rc.Episode(0, 1, "drink", 0, 30, 20, "stopped"), rc.Episode(0, 2, "both", 10, 30, 25, "stopped")]
        healer = [rc.Episode(1, 1, "drink", 0, 30, 25, "stopped")]
        self.assertEqual(rc.overlap(eps + healer, 0, 1), 25)
        self.assertEqual(rc.drink_seconds(eps), 25)
        self.assertEqual(rc.drink_seconds(eps, since=5, until=15), 10)


class DrinkBounds(unittest.TestCase):
    def test_a_spend_before_the_window_keeps_the_five_second_rule(self):
        # Spent at 8: full regeneration only from 12.6 (8 + 5 - 0.4), not from 10.
        self.assertAlmostEqual(rc.regeneration(20.0, 2.0, 10.0, 20.0, None, [8.0]), 2.0 * 10 + 18.0 * (20 - 12.6))

    def test_bounds_take_out_regeneration_over_their_own_intervals(self):
        from types import SimpleNamespace
        from pipeline import recovery_drinks as rd
        gap = SimpleNamespace(ladder=[100, 400, 700, 1000], ticks=[1, 3, 5, 7, 9, 11],
                              steps=[(0, 1), (3, 2), (9, 3)], level=50)
        r = rd.episode_rate(gap, rc.Episode(0, 1135, "drink", 0, 30, 12, "finished"), lambda a, b: 10.0 * (b - a))
        # Mana was under 400 at 1 and under 700 at 7: at least 300 rose over 1..9, at most 300 over 3..7.
        self.assertAlmostEqual(r.low, (300 - 80) / 8)
        self.assertAlmostEqual(r.high, (300 - 40) / 4)
        # A hidden or out-of-order ladder answer makes an update an unknown reading, so no crossing is trusted.
        for bad in ({"ladder_hidden": 1}, {"ladder_bad": 1}, {"steps_capped": True}, {"ticks_capped": True}):
            gap.reads = bad
            self.assertIsNone(rd.episode_rate(gap, rc.Episode(0, 1135, "drink", 0, 30, 12, "finished"),
                                              lambda a, b: 10.0 * (b - a)))

    def test_overlapping_drinks_count_each_second_once(self):
        from pipeline import recovery_drinks as rd
        eps = [rc.Episode(0, 1135, "drink", 0, 30, 10, "stopped"), rc.Episode(0, 1135, "drink", 5, 30, 15, "stopped")]
        got = rd.attribute(record(eps), 0, 20, lambda a, b: 0.0, pool={(1135, 55): 50.0})
        self.assertEqual((got["seconds"], got["mana"]), (15, 750))
        self.assertEqual(got["seconds"], rc.drink_seconds(eps))

    def test_a_record_that_missed_part_of_the_gap_is_incomplete_not_zero(self):
        from pipeline import recovery_drinks as rd
        for rec in (record(reads={"aura_plain": 2, "aura_hidden": 0, "episodes_capped": True}), record(ended=10.0)):
            got = rd.attribute(rec, 0, 20, lambda a, b: 0.0)
            self.assertEqual((got["evidence"], got["mana"]), ("incomplete", None))
        self.assertEqual(rd.attribute(record(ended=18.0), 0, 20, lambda a, b: 0.0)["evidence"], "none")
        self.assertIsNone(rc.without_drinks(1900, dict(drink_evidence="incomplete", drinking=None)))
        # Judged at the next pull's start when given, not at a mana reading 4 s later.
        self.assertEqual(rd.attribute(record(ended=20.0), 0, 24, lambda a, b: 0.0, ends=20)["evidence"], "none")
        row = dict(addon=2, parts=dict(drink_evidence="incomplete"))
        self.assertIn("incomplete 1", "\n".join(rc.drinking_lines({}, [record(ended=10.0)], [row])))


class Report(unittest.TestCase):
    def test_empty_and_full(self):
        text = rc.report({"rows": [], "addon": []})
        self.assertIn("No record in a dungeon gap yet", text)
        self.assertIn("no data", text)
        hidden = rc.asdict(record(reads={"aura_plain": 0, "aura_hidden": 3}))
        text = rc.report({"rows": [], "addon": [hidden]})
        self.assertNotIn("No record in a dungeon gap yet", text)
        self.assertIn("hidden 1", text)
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
