"""Tests for pipeline/pull_alternatives.py on made-up pulls: which pulls carry mana, what a carried pull opens
with, and the report's two sections."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import checkout_paths  # noqa: F401
from pipeline import pull_alternatives as pa
from model import pull_sim as ps


def row(index, start, mana=500.0, log="a", died=False, skipped=False, casts=(), length=20.0):
    saved = dict(log=log, index=index, zone="Dungeon", start=f"2026-12-11T01:{start:02d}:00", length=length)
    out = dict(saved=saved, native=dict(health=dict(died=died)), trace=dict(length=length))
    if skipped:
        return dict(out, skipped="no starting mana or no enemies")
    spells = {ps.STRIKE: ps.Spell(cost=50.0, cooldown=10.0, gcd=1.5), "Trinket": ps.Spell(cost=0.0,
        cooldown=0.0, gcd=0.0)}
    setup = SimpleNamespace(char=dict(MANA=1000.0), spells=spells)
    return dict(out, setup=setup, encounter=index, start=ps.Start(mana=mana), casts=list(casts))


class FakePull:
    """Stands in for pull_sim.Pull: a policy spends `spend` mana and makes 2 threat per mana; recorded casts
    spend 100 for 100 threat. A start below `fatal` mana kills."""
    spend, fatal, calls = 300.0, -1.0, []

    def __init__(self, setup, encounter, start, policy, casts, seed):
        self.args = (encounter, start, policy, casts, seed)
        FakePull.calls.append(self.args)

    def run(self):
        _, start, policy, _, _ = self.args
        spent = min(start.mana, self.spend if policy else 100.0)
        return SimpleNamespace(threat=2 * spent if policy else 100.0, taken=dict(melee=10.0, other=0.0),
                               mana_end=start.mana - spent, died_at=1.0 if start.mana < self.fatal else None,
                               seconds=20.0, casts=[], lowest_share=None)


class OrderedTest(unittest.TestCase):
    def test_a_pull_carries_from_the_pull_before_it(self):
        rows = [row(2, 1), row(1, 0), row(3, 2)]
        self.assertEqual([(r["saved"]["index"], c) for r, c in pa.ordered(rows)], [(1, False), (2, True), (3, True)])

    def test_a_death_a_gap_in_the_indexes_another_log_or_a_skipped_pull_ends_the_stretch(self):
        cases = [[row(1, 0, died=True), row(2, 1)], [row(1, 0), row(3, 1)], [row(1, 0), row(2, 1, log="b")],
                 [row(1, 0), row(2, 1, skipped=True), row(3, 2)]]
        for rows in cases:
            with self.subTest(rows=[r["saved"]["index"] for r in rows]):
                self.assertEqual([c for _, c in pa.ordered(rows)], [False, False])


class PlayTest(unittest.TestCase):
    def setUp(self):
        FakePull.calls, FakePull.spend, FakePull.fatal = [], 300.0, -1.0
        patcher = patch.object(pa.ps, "Pull", FakePull)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sequence = pa.ordered([row(1, 0, mana=600.0, casts=[(0.0, ps.STRIKE), (1.0, "Trinket")]),
                                    row(2, 1, mana=700.0), row(3, 2, mana=450.0)])
        self.policies = {("a", i): object() for i in (1, 2, 3)}

    def test_recorded_casts_open_every_pull_at_its_recorded_mana(self):
        result = pa.play(self.sequence, runs=2, seed=5)
        self.assertEqual([r["ends"] for r in result], [[500.0, 600.0, 350.0]] * 2)
        self.assertEqual([c[1].mana for c in FakePull.calls[:3]], [600.0, 700.0, 450.0])
        self.assertEqual([c[4] for c in FakePull.calls], [5, 6, 7, 8, 9, 10])
        self.assertEqual(FakePull.calls[0][3], [(0.0, ps.STRIKE), (1.0, "Trinket")])

    def test_identical_casts_never_create_a_mana_difference_between_trials(self):
        class RandomRefund(FakePull):
            def run(self):
                result = super().run()
                result.mana_end += self.args[-1] % 2 * 200
                return result

        with patch.object(pa.ps, "Pull", RandomRefund):
            ways, _ = pa.alternatives(self.sequence, {}, runs=4, seed=17)
        baseline = ways[0][1]
        self.assertNotEqual(baseline[0]["ends"], baseline[1]["ends"])
        self.assertEqual(ways[1][1], baseline)
        self.assertEqual(ways[2][1], baseline)
        seeds = [c[4] for c in FakePull.calls]
        self.assertEqual(len(set(seeds[:12])), 12)
        self.assertEqual(seeds, seeds[:12] * 3)

    def test_partial_baselines_cannot_silently_shift_pull_pairs(self):
        with self.assertRaisesRegex(ValueError, "per trial and pull"):
            pa.play(self.sequence, recorded_ends=[[0, 0], [0, 0]], runs=2)
        with self.assertRaisesRegex(ValueError, "per trial and pull"):
            pa.play(self.sequence, recorded_ends=[[0, 0, 0]], runs=2)

    def test_recovery_scenario_uses_finite_rates_and_reserve_fractions(self):
        for reserve, rate in ((1.2, .05), (-.5, .05), (.2, 0), (.2, float("inf")), (float("nan"), .05)):
            with self.assertRaises(ValueError):
                pa.chain_trials([], 1, 0, reserve=reserve, rate=rate)

    def test_a_plan_carries_its_difference_from_the_recorded_casts(self):
        result = pa.play(self.sequence, self.policies, recorded_ends=[[500.0, 600.0, 350.0]], runs=1)[0]
        # Pull 2 opens 200 below its recorded 700 (the plan left 300 where your casts left 500); that is above
        # 40% of 1,000, so no drinking. Pull 3 would open at 450 + 200 - 600 = 50 and drinks up to 400.
        self.assertEqual([c[1].mana for c in FakePull.calls], [600.0, 500.0, 400.0])
        self.assertAlmostEqual(result["wait"], 350.0 / 50.0)
        self.assertEqual(result["mana"], 100.0)
        self.assertEqual(result["threat"], 1800.0)
        self.assertEqual(FakePull.calls[0][3], [(1.0, "Trinket")])

    def test_a_surplus_stops_at_the_mana_cap_and_a_low_recorded_start_is_not_topped_up(self):
        FakePull.spend = 0.0
        sequence = pa.ordered([row(1, 0, mana=900.0), row(2, 1, mana=950.0), row(3, 2, mana=100.0)])
        pa.play(sequence, self.policies, recorded_ends=[[800.0, 1000.0, 0.0]], runs=1)
        self.assertEqual([c[1].mana for c in FakePull.calls], [900.0, 1000.0, 100.0])

    def test_a_simulated_death_opens_the_next_pull_as_recorded(self):
        FakePull.fatal = 650.0
        result = pa.play(self.sequence, self.policies, recorded_ends=[[500.0, 600.0, 350.0]], runs=1)[0]
        # Pull 1 kills, so pull 2 opens at its recorded 700. Pull 3 carries from pull 2: 450 + 400 - 600 = 250,
        # topped up to 400.
        self.assertEqual([c[1].mana for c in FakePull.calls], [600.0, 700.0, 400.0])
        self.assertTrue(result["died"])

    def test_a_pull_without_a_policy_keeps_its_recorded_casts(self):
        pa.play(self.sequence, {("a", 2): object()}, recorded_ends=[[500.0, 600.0, 350.0]], runs=1)
        self.assertEqual([bool(c[2]) for c in FakePull.calls], [False, True, False])
        self.assertEqual(len(FakePull.calls[0][3]), 2)


class DescribeTest(unittest.TestCase):
    def describe(self, rows, profiles):
        pick = dict(order=(ps.STRIKE,), reserve=False)
        for p in profiles.values():
            p.update(best=pick, mana_matched=pick)
        with patch.object(pa.theory, "Character"), patch.object(pa.ps, "Pull", FakePull), \
                patch.object(pa.psr, "prepared_pulls", return_value=([], rows)), \
                patch.object(pa.psr, "group_advice", return_value=("Dungeon", profiles)), \
                patch.object(pa.psr, "profile_lines", side_effect=lambda name, p, heading: [f"{heading} {name}", ""]):
            return pa.describe({}, {}, {}, runs=4)

    def test_both_sections(self):
        FakePull.calls, FakePull.spend, FakePull.fatal = [], 300.0, -1.0
        rows = [row(1, 0, mana=600.0), row(2, 1, mana=700.0), row(3, 3, mana=450.0)]
        text = self.describe(rows, {"1 attacker": dict(floors={("a", 1): 0.0, ("a", 2): 150.0})})
        self.assertIn("## Encounter trials", text)
        self.assertIn("### 1 attacker", text)
        self.assertIn("3 pulls in 1 continuous stretch, each plan played 4 times", text)
        # 60 s of combat, 40 s and 100 s between pulls. Pull 3 has no group and keeps the recorded casts; it
        # would open at 50 mana and drinks 7 s up to 400.
        self.assertIn("| Your recorded casts | 5.0 | 1.5 | - | 0.5 | 0.0 | 0% | 350 |", text)
        self.assertIn("| Group picks | 21.7 | 6.3 | +4.8 ± 0.0 | 0.5 | 7.0 | 0% | 300 |", text)
        self.assertIn("| Mana-matched picks |", text)
        self.assertEqual(sum(1 for c in FakePull.calls if c[2] is not None and c[2].reserve.get(ps.STRIKE) == 150.0), 4)

    def test_no_run_table_without_groups(self):
        text = self.describe([row(1, 0)], {})
        self.assertIn("## Encounter trials", text)
        self.assertNotIn("## Dungeon alternatives", text)


if __name__ == "__main__":
    unittest.main()
