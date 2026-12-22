"""Check the cooldown choices that use only earlier visits."""

import math
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import checkout_paths  # noqa: F401
from pipeline import cooldown_runs as cr
from pipeline.pull_bands import LEVEL_SCALE
from pipeline.rotation_cumulative import LEVEL_GAP
from tests import test_cooldown_runs as logs
from tools import cooldown_timing as ct


def point(t, score, estimate=280, boss=False):
    # A defensive use with its full score in the healer part alone.
    return ct.Point(t, 0, boss, estimate, 0, score, score, 1, (score, 0, 0))


def visit(day, points, level=40):
    start = datetime(2026, 12, day)
    return ct.Visit(start, start + timedelta(seconds=points[-1].t), level, 1, points)


class Timing(unittest.TestCase):
    def setUp(self):
        self.train = visit(1, [point(0, 1), point(4, 10, 1400), point(12, 1), point(14, 0, 0)])
        self.trial = visit(2, [point(0, 7), point(4, 5, 1400), point(10, 2), point(14, 3)])

    def test_cost_accounts_for_the_next_use_and_exact_ready_time(self):
        # Waiting at 0 earns 10 at 4. Spending now still leaves 1 at 12, so costs 9.
        future = ct.Future(self.train, 10)
        self.assertEqual(future.cost(0), 9)
        self.assertEqual(future.cost(2), 9)
        self.assertEqual(future.cost(2.001), 10)
        self.assertEqual(future.cost(4), 1)
        self.assertEqual(future.cost(14), 0)
        self.assertIsNone(future.cost(15))

    def test_cost_is_the_difference_between_two_legal_future_plans(self):
        points = [point(t, v) for t, v in enumerate([4, 5, 1, 0, 5, 12, 2, 5, 8])]
        for cooldown in (1, 2, 5, 10):
            future = ct.Future(visit(1, points), cooldown)
            for t in range(9):
                def best(after):
                    return sum(map(cr.score_full, cr.hindsight(after, cooldown, cr.score_full)))
                self.assertEqual(future.cost(t), best(points[t + 1:]) - best(points[t + cooldown:]))

    def test_hindsight_keeps_both_uses_on_an_exact_fractional_recharge(self):
        # With binary floats 10.2 minus 10 falls just below 0.2.
        trial = visit(2, [point(0.2, 1, boss=True), point(10.2, 2, boss=True)])
        result, = ct.evaluate([self.train, trial], 10)
        self.assertEqual([p.t for p in result.plans["boss"]], [0.2, 10.2])
        self.assertEqual(result.plans["hindsight"], result.plans["boss"])
        self.assertEqual(ct.Future(trial, 10).cost(0.2), 0)

    def test_wait_spend_recharge_and_missed_opportunities(self):
        result, = ct.evaluate([self.trial, self.train], 10)
        self.assertEqual(result.prior, 1)
        self.assertEqual([p.t for p in result.plans["timing"]], [4, 14])
        self.assertEqual([p.t for p in result.plans["hindsight"]], [0, 14])
        self.assertEqual((result.held, result.blocked), (1, 0))
        self.assertEqual(result.forecasts, {0: (1, 9), 4: (10, 1), 14: (1, 0)})
        other = visit(2, [point(0, 0), point(4, 1, 1400), point(10, 12), point(14, 0)])
        changed, = ct.evaluate([self.train, other], 10)
        self.assertEqual((changed.held, changed.blocked), (0, 1))

    def test_unknown_duration_or_estimate_uses_the_prior_threshold(self):
        trial = visit(2, [point(0, 8, 140), point(15, 9, 1400), point(40, 1, 0)])
        result, = ct.evaluate([self.train, trial], 10)
        self.assertEqual(result.plans["timing"], result.plans["threshold"])
        self.assertEqual(result.fallback, 2)
        self.assertEqual([p.t for p in result.plans["timing"]], [15])

    def test_only_completed_history_and_visible_inputs_can_affect_choices(self):
        later = visit(3, [point(0, 1000), point(3, 1, 1400)])
        altered = visit(2, [point(0, 900), point(4, 0, 1400), point(6, 800, boss=True)], level=60)
        overlap = visit(1, [point(0, 900), point(86400, 1)])
        first, = ct.evaluate([self.train, self.trial], 10)
        other = next(r for r in ct.evaluate([later, altered, overlap, self.train], 10)
                     if r.visit.start == self.trial.start)
        self.assertEqual(other.prior, 1)
        self.assertEqual(first.thresholds, other.thresholds)
        self.assertEqual([p.t for p in other.plans["timing"]], [4])
        self.assertEqual([p.t for p in other.plans["boss"]], [6])

    def test_previous_levels_weight_both_payoff_and_cost(self):
        nearer = visit(2, [point(0, 5), point(4, 2, 1400), point(12, 0, 0)], 40 + LEVEL_SCALE)
        forecast = ct.Forecast([self.train, nearer], 10)
        now, cost = forecast.values(0, False, 280)
        # Two earlier steps matched the estimate at the lower level. Cost has one observation per visit.
        self.assertAlmostEqual(now, (2 + math.e * 5) / (2 + math.e))
        self.assertAlmostEqual(cost, (9 + math.e * 2) / (1 + math.e))
        self.assertIsNone(forecast.values(0, True, 280))

    def test_later_low_visits_still_get_scored_but_do_not_train_past_the_level_gap(self):
        at_limit = visit(2, [point(0, 7)], 40 - LEVEL_GAP)
        below = visit(3, [point(0, 400)], 40 - LEVEL_GAP - 1)
        later = visit(4, [point(0, 1)])
        results = list(ct.evaluate([self.train, at_limit, below, later], 10))
        self.assertEqual([r.prior for r in results], [1, 2, 2])
        self.assertEqual(results[-1].forecasts[0][0], (1 + 1 + 7) / 3)

    def test_report_pairs_the_same_visits_and_distinguishes_unknown_error(self):
        self.assertIn("No visit", ct.report([self.train], cr.CLOUD))
        text = ct.report([self.train, self.trial], cr.Shape("test", "defensive", 10, 1))
        self.assertIn("1 evaluated visit", text)
        self.assertIn("| timing | 2 | 0 |", text)
        self.assertIn("+8.000", text)
        self.assertIn("2.000", text)
        self.assertNotIn("± 0.000", text)
        self.assertIn("4s (10.000 vs 1.000)", text)
        later = visit(3, self.trial.points)
        self.assertIn("±", ct.report([later, self.train, self.trial], cr.CLOUD))


class Read(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, name, lines):
        path = self.root / name
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_new_boss_does_not_change_what_was_visible_before_contact(self):
        first = [logs.zone(0), logs.hit_me(1, logs.ADD, 1), logs.i_hit(1.1, logs.ADD),
                 logs.hit_me(3, logs.ADD, 1)]
        late = [logs.hit_me(4, logs.BOSS, 1), logs.hit_me(5, logs.ADD, 1)]
        a, = ct.read(self.write("a", first), "Phiir", {5710}, cr.CLOUD, 1)
        b, = ct.read(self.write("b", first + late), "Phiir", {5710}, cr.CLOUD, 1)
        self.assertEqual(a.start, datetime(2026, 12, 19, 0, 0, 1))
        self.assertEqual([p.boss for p in b.points], [False, False, True])
        self.assertEqual([p.estimate for p in a.points], [p.estimate for p in b.points[:2]])
        self.assertGreater(a.points[-1].estimate, 0)

    def test_defensive_starts_after_the_damage_that_prompted_it(self):
        lines = [logs.zone(0), logs.hit_me(1, logs.BOSS, 1, 100), logs.i_hit(1.1, logs.BOSS)]
        later = [logs.hit_me(2, logs.BOSS, 1, 40), logs.hit_me(21, logs.BOSS, 1, 10),
                 logs.hit_me(21.001, logs.BOSS, 1, 90)]
        shape = cr.SHAPES["defensive"]
        early, = ct.read(self.write("early", lines), "Phiir", {5710}, shape, 1)
        full, = ct.read(self.write("both", lines + later), "Phiir", {5710}, shape, 1)
        self.assertGreater(early.points[0].estimate, 0)
        self.assertEqual(early.points[0].estimate, full.points[0].estimate)
        self.assertEqual((early.points[0].survival, early.points[0].full), (0, 0))
        self.assertEqual(full.points[0].survival, (40 + 10) * shape.amount)

    def test_target_stays_on_the_last_enemy_hit_even_if_another_lives_longer(self):
        lines = [logs.zone(0), logs.hit_me(1, logs.ADD, 1), logs.i_hit(1.1, logs.ADD),
                 logs.hit_me(2, logs.BOSS, 1), logs.i_hit(3, logs.BOSS)]
        shape = cr.SHAPES["target"]
        for later, ticks in [([], 0), ([logs.hit_me(5, logs.BOSS, 1)], 1)]:
            after = [*later, logs.hit_me(5, logs.ADD, 1), logs.hit_me(7, logs.ADD, 1)]
            visit, = ct.read(self.write("targets", lines + after), "Phiir", {5710}, shape, 1)
            at_three = visit.points[1]
            self.assertGreater(at_three.estimate, 0)
            self.assertEqual(at_three.damage, ticks * shape.amount)
            if not ticks:
                self.assertEqual((at_three.survival, at_three.full), (0, 0))

    def test_cloud_stays_at_the_position_observed_at_the_time_of_use(self):
        lines = [logs.zone(0), logs.hit_me(1, logs.ADD, 1), logs.i_hit(1.1, logs.ADD), logs.hit_me(3, logs.ADD, 1)]
        for x in (0, 30):
            later = [logs.i_hit(3.1, logs.ADD, me_x=x), logs.hit_me(5, logs.ADD, 1)]
            visit, = ct.read(self.write("cloud", lines + later), "Phiir", set(), cr.CLOUD, 1)
            self.assertGreater(visit.points[1].estimate, 0)
            self.assertEqual(visit.points[1].damage, cr.CLOUD.amount)

    def test_damage_cannot_save_health_already_lost(self):
        lines = [logs.zone(0), logs.hit_me(1, logs.ADD, 1), logs.i_hit(1.1, logs.ADD),
                 logs.hit_me(3, logs.ADD, 1), logs.i_hit(5, logs.ADD)]
        for name in ("cloud", "target"):
            visit, = ct.read(self.write(name, lines), "Phiir", set(), cr.SHAPES[name], 1)
            at_three = visit.points[1]
            self.assertGreater(at_three.damage, 0)
            self.assertEqual((at_three.survival, at_three.full), (0, 0))

    def test_missing_health_cannot_borrow_from_a_later_visit(self):
        lines = [logs.zone(0), logs.hit_me(1, logs.ADD, 1), logs.hit_me(20, logs.OTHER_VISIT, 1),
                 logs.i_hit(21, logs.OTHER_VISIT)]
        visits = list(ct.read(self.write("a", lines), "Phiir", {5710}, cr.CLOUD, 1))
        self.assertEqual([v.start.second for v in visits], [20])

    def test_late_health_and_future_damage_do_not_enter_previous_defensive_outcomes(self):
        first = [logs.zone(0), logs.hit_me(1, logs.ADD, 1), logs.i_hit(1.1, logs.ADD)]
        next_visit = [logs.hit_me(10, logs.OTHER_VISIT, 1), logs.i_hit(11, logs.OTHER_VISIT)]
        shape = cr.SHAPES["defensive"]
        early, = ct.read(self.write("early", first), "Phiir", set(), shape, 1)
        both = list(ct.read(self.write("both", first + next_visit), "Phiir", set(), shape, 1))
        self.assertEqual(len(both), 2)
        self.assertEqual(both[0], early)

    def test_missing_enemy_levels_can_be_scored_but_do_not_train(self):
        first = visit(1, [point(0, 15)])
        missing = visit(2, [point(0, 1)], level=None)
        last = visit(3, [point(0, 4)])
        trials = list(ct.evaluate([missing, first, last], 10))
        self.assertEqual([r.prior for r in trials], [1, 1])

    def test_cli_uses_log_time_deduplicates_paths_and_hides_names(self):
        lines = logs.fight_lines()
        a = self.write("private_a.txt", lines)
        self.write("private_z.txt", [line.replace("12/19/", "12/18/") for line in lines])
        report = self.root / "report.md"
        ct.main([str(a), str(self.root / "*.txt"), "--min-pulls", "1", "--shape", "defensive",
                 "--out", str(report)])
        text = report.read_text(encoding="utf-8")
        self.assertIn("1 evaluated visit", text)
        self.assertIn("2 pulls", text)
        self.assertIn("20% less damage", text)
        self.assertNotIn("private", text)
        self.assertNotIn("Phiir", text)
        self.assertNotIn(logs.ME, text)
