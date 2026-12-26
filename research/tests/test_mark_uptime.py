"""research.mark_uptime: the outdoor filter, the equipment history, the rule on given swings and the two formulas."""
import datetime as dt
from pathlib import Path
import random
import tempfile
import unittest

from research import mark_uptime as mu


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

    def test_the_formula_with_pauses_matches_the_rule_on_even_pulls(self):
        swings, fights = [], []
        for k in range(400):
            fights.append(fight(90. * k, 90. * k + 30))
            swings += [(90. * k + 1.5 * i, "swing") for i in range(20)]
        s = mu.Session("log", 0., 36000., fights, swings)
        row = mu.finish(mu.measure(list(mu.parts([s], [(0, float("inf"))])), lambda f: f.group, 200))["outdoors alone"]
        self.assertAlmostEqual(row["rule"], row["paced"], delta=.02)
        self.assertGreater(row["steady"], 1.4 * row["rule"])
        self.assertAlmostEqual(mu.paced(.01, 90., 90.), mu.steady(.01), delta=1e-9)


if __name__ == "__main__":
    unittest.main()
