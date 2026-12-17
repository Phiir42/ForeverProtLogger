"""Tests of pipeline/advice_vs_play.py."""
import unittest

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import advice_trials as avp
from model import pull_sim as ps
from test_pull_sim import ALL, mobs, one, setup


def side(lowest=0.5, taken=1000.0, threat=5000.0, dealt=4000.0):
    return dict(lowest=lowest, taken=taken, threat=threat, dealt=dealt)


class Verdict(unittest.TestCase):
    def test_chain_without_baseline_threat_has_no_relative_gain(self):
        trial = dict(threat=0, seconds=10, wait=0, taken=20, deaths=0, lowest=1)
        empty = dict(zone="None", pulls=0, recorded=[], advice=[])
        row = dict(zone="Quiet", pulls=1, recorded=[trial], advice=[dict(trial, threat=20)])
        text = "\n".join(avp.chain_lines([empty, row]))
        self.assertIn("| Quiet | 1 | 0 | n/a |", text)
        self.assertNotIn("| None |", text)

    def test_objective_order_decides(self):
        row = dict(max_hp=3000, recorded=side(), advice=side(lowest=0.47, taken=800.0, threat=7000.0))
        self.assertEqual(avp.verdict(row), ("hurt", "lowest"))     # health first, past 2 points
        row["advice"]["lowest"] = 0.51
        self.assertEqual(avp.verdict(row), ("helped", "taken"))
        row["advice"]["taken"] = 1010.0
        self.assertEqual(avp.verdict(row), ("helped", "threat"))   # 1% more damage taken is within tolerance

    def test_small_damage_taken_differences_do_not_decide(self):
        # 3 -> 9 damage is +200% but under 1% of maximum health, so threat decides.
        row = dict(max_hp=3000, recorded=side(taken=3.0), advice=side(taken=9.0, threat=5500.0))
        self.assertEqual(avp.verdict(row), ("helped", "threat"))

    def test_same_within_every_tolerance(self):
        row = dict(max_hp=3000, recorded=side(), advice=side(threat=5050.0))
        self.assertEqual(avp.verdict(row), ("same", None))


class Reaction(unittest.TestCase):
    def test_median_wait_after_the_global_cooldown(self):
        s = setup(char=dict(SPEED=2.2/1.15, W_SPEED=2.2))
        gcd = 1.5
        casts = [(0.0, ps.STRIKE, None), (gcd + 0.2, ps.STRIKE, None), (2 * gcd + 0.6, ps.STRIKE, None),
                 (3 * gcd + 0.6 + 5.0, ps.STRIKE, None)]                 # a 5 s wait is not reaction
        self.assertAlmostEqual(avp.reaction(casts, s), 0.3)
        self.assertIsNone(avp.reaction([(0.0, ps.STRIKE, None)], s))


class Delayed(unittest.TestCase):
    def test_waits_after_the_global_cooldown_and_is_woken(self):
        enc = ps.Encounter(mobs=mobs(leave=20.0), max_seconds=20.0)
        prompt = one(setup(), enc, policy=ps.Priority(ALL))
        slow = one(setup(), enc, policy=avp.Delayed(ps.Priority(ALL), 0.5))
        self.assertGreater(len(slow.casts), 0)
        self.assertLess(len(slow.casts), len(prompt.casts))
        same = one(setup(), enc, policy=avp.Delayed(ps.Priority(ALL), 0.0))
        self.assertEqual(same.casts, prompt.casts)


def advice_row(i, band, grouped):
    """A replayed pull where the advice and your casts differ by pull."""
    def outcome(shift):
        return dict(lowest=0.5 + shift, taken=1000.0 - 400 * shift, threat=5000.0 + 900 * shift,
                    dealt=4000.0 + 300 * shift, died=0.0, mana_end=800 + 100 * shift, at_risk=1.0 - shift,
                    casts={"Holy Shield": 3 + (i % 3), "Consecration": 2})
    advice = outcome(0.01 * (i % 5) - 0.02)
    return dict(zone="Maraudon", start=f"2026-12-14 23:{i:02d}:00", band=band, grouped=grouped, level=50,
                enemy_level=48 + i % 4, max_hp=3000, reaction=0.3 + 0.05 * i, recorded=outcome(0.0), advice=advice,
                instant=dict(advice, lowest=advice["lowest"] + 0.01))


class Report(unittest.TestCase):
    def test_report_lists_every_section(self):
        rows = [advice_row(i, band, i % 2 == 0) for i, band in enumerate(avp.st.BANDS * 3)]
        text = "\n".join(avp.report(rows))
        for heading in ("## Outcome by group", "## Outcome with the advice pressed at once",
                        "## What decided each pull", "## Casts per pull, advice minus yours",
                        "## Pulls where the advice did worst on health"):
            self.assertIn(heading, text)
        self.assertIn(f"| All pulls | {len(rows)} |", text)


if __name__ == "__main__":
    unittest.main()
