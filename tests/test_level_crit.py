"""Tests of pipeline/level_crit.py's fits on hand-made rows (log, epoch, enemy level, your level, crit, sheet %)."""
import random
import unittest

from pipeline import level_crit


def rows(per_point, n=20000, seed=1):
    rng = random.Random(seed)
    out = []
    for k in range(n):
        log, mine = ("a", 48) if k % 2 else ("b", 40)
        mob = rng.randint(mine - 30, mine)
        sheet = 10.0 + 5 * (k % 3)
        chance = sheet / 100 + per_point / 100 * 5 * (mine - mob)
        out.append((log, float(k), mob, mine, int(rng.random() < chance), sheet))
    return out


class LevelCrit(unittest.TestCase):
    def test_within_logs_recovers_the_slope(self):
        k, se = level_crit.within_logs(rows(0.04))
        self.assertAlmostEqual(k, 0.04, delta=4 * se)
        self.assertLess(se, 0.02)

    def test_report_fits_against_the_sheet(self):
        text = level_crit.report(rows(0.04), 0.04)
        line = next(x for x in text.splitlines() if x.startswith("Against the sheet"))
        fit = float(line.split(": ")[1].split(" ")[0])
        self.assertAlmostEqual(fit, 0.04, delta=0.01)
        self.assertIn("| 21+ |", text)

    def test_no_slope_without_a_level_gap(self):
        flat = [r[:2] + (r[3],) + r[3:] for r in rows(0.0, n=200)]
        self.assertEqual(level_crit.within_logs(flat), (None, None))


if __name__ == "__main__":
    unittest.main()
