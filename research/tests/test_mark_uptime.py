"""research.mark_uptime: the outdoor filter, the equipment history, the rule on given swings and the two formulas."""
from dataclasses import replace
import datetime as dt
from pathlib import Path
import random
import tempfile
from unittest import mock
import unittest

import checkout_paths  # noqa: F401
import test_solo_play
from research import mark_uptime as mu, solo_play as solo, trinket_kits as tk, trinket_routes as tr


def fight(a, b, where="outdoors", others=0):
    return mu.Fight(a, b, where, others, 1, False)


class MarkUptime(unittest.TestCase):
    def test_only_the_outdoor_lines_of_the_day_are_copied(self):
        text = ('12/24/2026 23:00:00.000-5  COMBAT_LOG_VERSION,22\n12/24/2026 23:00:01.000-5  ZONE_CHANGE,109,"Temple",1\n'
                '12/25/2026 00:05:00.000-5  CLOSED\n12/25/2026 00:11:00.000-5  ZONE_CHANGE,0,"Blasted Lands",0\n'
                '12/25/2026 00:12:00.000-5  OPEN\n12/25/2026 01:00:00.000-5  ZONE_CHANGE,109,"Temple",1\n'
                '12/25/2026 01:01:00.000-5  CLOSED\n')
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "WoWCombatLog-122426_230000.txt"
            log.write_text(text, encoding="utf-8")
            made = mu.outdoor_copy(log, dt.date(2026, 12, 25), Path(folder))
            self.assertEqual(len(made), 1)
            copied = made[0].read_text(encoding="utf-8")
        self.assertIn("OPEN", copied)
        self.assertNotIn("CLOSED", copied)

    def test_the_mark_is_worn_from_one_snapshot_to_the_next_without_it(self):
        def snap(n, item):
            return dict(id=n, time=n * 100, equipped=[dict(slot=13, item_id=item)])
        spans, _ = mu.worn_spans([snap(1, 5), snap(2, mu.MARK), snap(3, mu.MARK), snap(4, 5), snap(5, mu.MARK)])
        self.assertEqual(spans, [(200, 400), (500, float("inf"))])

    def test_the_rule_waits_two_minutes_and_a_certain_proc_comes_at_once(self):
        got = mu.rolled([float(t) for t in range(400)], random.Random(1), chance=1 - 1e-12)
        self.assertEqual(got, [0., 120., 240., 360.])

    def test_buff_time_between_fights_does_not_count(self):
        s = mu.Session("log", 0., 200., [fight(0, 30), fight(50, 100)], [(20., "swing")], [[20., 80.]], [20.])
        row = mu.finish(mu.measure(list(mu.parts([s], [(0, float("inf"))])), lambda f: f.group, 50))["outdoors alone"]
        self.assertAlmostEqual(row["logged"], 40 / 80)

    def test_the_formula_with_pauses_matches_the_rule_on_pulls_of_uneven_length(self):
        swings, fights, t, rng = [], [], 0., random.Random(3)
        for _ in range(400):
            length = rng.expovariate(1 / 31) + 1
            fights.append(fight(t, t + length))
            swings += [(t + i, "swing") for i in range(int(length))]
            t += length + rng.expovariate(1 / 35)
        s = mu.Session("log", 0., t, fights, swings)
        found = list(mu.parts([s], [(0, float("inf"))]))
        row = mu.finish(mu.measure(found, lambda f: f.group, 100))["outdoors alone"]
        self.assertAlmostEqual(row["rule"], row["paced"], delta=.02)
        self.assertGreater(row["steady"], row["rule"] + .02)
        for logged, counted in mu.pace(found)["outdoors alone"].values():
            self.assertAlmostEqual(logged / counted, 1, delta=.07)
        self.assertAlmostEqual(mu.paced(.01, 90., 90.), mu.steady(.01), delta=1e-9)

    def test_a_simulated_route_reports_the_buffs_share_of_its_fights(self):
        class Fixture(test_solo_play.Played):
            pass
        Fixture.setUpClass()
        self.addCleanup(Fixture.doClassCleanups)
        kit = replace(Fixture.kit, uses=(), size=1)
        play = solo.Play(test_solo_play.BASE, solo.RETRIBUTION)
        scene, dress = tr.Scene("one", kit, solo.Plan(play, play)), tr.Dresser(kit, tr._steps(Fixture.ch.model))
        sure = replace(tk.TRINKETS[tk.MARK], chance=1.)
        with mock.patch.dict(tk.TRINKETS, {tk.MARK: sure}):
            rows = mu.simulated(lambda: tr.route(dress, scene, tk.Plan((tk.M, tk.J)), 3), mu.band_of)
        self.assertGreater(rows["1"]["procs"], 1)
        self.assertGreater(rows["1"]["uptime"], .2)         # a proc on the first hit, then 60 s of every 120 s
        self.assertLess(rows["1"]["uptime"], .8)
        with mock.patch.dict(tk.TRINKETS, {tk.MARK: replace(sure, chance=1e-12)}):
            rows = mu.simulated(lambda: tr.route(dress, scene, tk.Plan((tk.M, tk.J)), 3), mu.band_of)
        self.assertEqual(rows["1"]["uptime"], 0)


if __name__ == "__main__":
    unittest.main()
