"""Mana and elapsed time across synthetic schedules with known costs."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
from pipeline import performance_report as report
from pipeline import pull_chain as chain
from model.cast_replay import Action, RotationRules, replay


def pull(actions=None, casts=(), *, mana=100, duration=2, passive=0, spirit=0, **fight):
    rules = RotationRules(100, actions or {}, base_mana_per_second=passive, spirit_mana_per_second=spirit)
    actual = replay(rules, duration, mana, casts, **fight)
    return SimpleNamespace(rules=rules, actual=actual, mana=mana, duration=duration, fight=fight)


def row(index, seconds, p, died=False):
    saved = dict(index=index, log="run", zone="Dungeon", start=f"2026-12-12T12:00:{seconds:06.3f}",
                 length=p.duration)
    return dict(saved=saved, pull=p, died=died, alt=p.actual, reserve=p.actual)


def next_pull(path, p, gap=0, drink=.05):
    return chain.transition(path, p, gap, "Recorded", p.actual.casts, False, drink)


class Recovery(unittest.TestCase):
    def test_gap_funds_cast_without_drinking(self):
        p = pull({"Hit": Action(36)}, [(0, "Hit")], passive=2, spirit=10)
        # Six passive mana over three seconds and ten spirit mana in the last second.
        after = next_pull(chain.Path(20, spirit_delay=2), p, gap=3, drink=0)
        self.assertIsNotNone(after)
        self.assertEqual((after.steps[-1][2], after.mana, after.wait), (36, 4, 0))

    def test_passive_and_spirit_recover_while_drinking(self):
        p = pull({"Hit": Action(50)}, [(0, "Hit")], passive=2, spirit=10)
        # One second of rest plus four drinking gives 10 passive, 10 spirit and 20 drink.
        after = next_pull(chain.Path(10, spirit_delay=4), p, gap=1)
        self.assertAlmostEqual(after.wait, 4, places=5)
        self.assertAlmostEqual(after.steps[-1][2], 50, places=5)
        self.assertAlmostEqual(after.mana, 4, places=5)

    def test_earlier_spirit_in_combat_shortens_drink(self):
        p = pull({"Hit": Action(40)}, [(3, "Hit")], duration=4, spirit=10)
        # Two seconds drinking allows one second of spirit recovery before the cast.
        after = next_pull(chain.Path(20, spirit_delay=4), p)
        self.assertAlmostEqual(after.wait, 2, places=5)
        self.assertAlmostEqual(after.steps[-1][2], 30, places=5)
        self.assertAlmostEqual(after.mana, 0, places=5)
        self.assertEqual(after.spirit_delay, 4)

    def test_cast_time_and_multiple_shortages_use_unrounded_balances(self):
        p = pull({"Cast": Action(20, cast_time=1), "Hit": Action(10)},
                 [(0, "Cast"), (2, "Hit")], passive=4)
        # Starting at 22 pays 20 at completion and 10 at 2s. Only 15.98 is missing.
        after = next_pull(chain.Path(6.02), p)
        self.assertAlmostEqual(after.wait, 15.98 / 9, places=5)
        self.assertAlmostEqual(after.steps[-1][2], 22, places=5)
        self.assertAlmostEqual(after.mana, 0, places=5)

    def test_opening_cap_limits_carry_and_determines_drink_rate(self):
        p = pull({"Hit": Action(80)}, [(0, "Hit")], mana_caps=[(0, 80), (1, 120)])
        full = next_pull(chain.Path(100), p, gap=5, drink=0)
        self.assertEqual((full.steps[-1][2], full.mana), (80, 0))
        after = next_pull(chain.Path(60), p)
        self.assertAlmostEqual(after.wait, 5, places=5)
        self.assertAlmostEqual(after.mana, 0, places=5)

    def test_wait_at_full_mana_can_restore_spirit_before_a_cap_increase(self):
        p = pull({"Hit": Action(110)}, [(2, "Hit")], spirit=10, mana_caps=[(1, 120)])
        # Recovery before the pool grows is lost. Spirit needs a full second after it grows.
        path = chain.Path(100, spirit_delay=4)
        self.assertIsNone(next_pull(path, p, drink=0))
        after = next_pull(path, p)
        self.assertAlmostEqual(after.wait, 3, places=5)
        self.assertEqual(after.steps[-1][2], 100)
        self.assertAlmostEqual(after.mana, 0, places=5)

    def test_first_pull_cannot_drink_to_fund_an_alternative(self):
        p = pull({"Hit": Action(50)}, mana=20)
        result = chain.transition(chain.Path(p.mana), p, 0, "Threat", [(0, "Hit")], True, .05)
        self.assertIsNone(result)

    def test_drinking_cannot_fix_a_cooldown_or_a_later_mana_cap(self):
        for fight in (dict(initial_cooldowns={"Hit": 2}), dict(mana_caps=[(.5, 40)])):
            with self.subTest(fight=fight):
                p = pull({"Hit": Action(50)}, [(1, "Hit")], **fight)
                self.assertIsNone(next_pull(chain.Path(0), p))

    def test_report_counts_gap_and_drink_once(self):
        first = pull({"Hit": Action(90, threat=60)}, [(0, "Hit")], duration=1)
        second = pull({"Hit": Action(50, threat=80)}, [(0, "Hit")], duration=1, passive=2, spirit=10)
        report = "\n".join(chain.describe([row(1, 0, first), row(2, 2, second)]))
        self.assertIn("20.0 TPS with 4.0s extra drinking", report)
        self.assertIn("Without extra drinking, no feasible sequence", report)
        self.assertIn("| 2 | Recorded | 1.0 | 4.0 | 50 | 2 | 80 |", report)


class Reset(unittest.TestCase):
    def test_gap_payment_with_expired_spirit_delay_breaks_the_chain(self):
        rows = [row(1, 0, pull()), row(2, 10, pull(mana=20, initial_seal="Seal of Fury")), row(3, 12, pull())]
        # The seal was paid for six seconds before the pull, two seconds into the gap.
        rows[1]["last_spend"] = -6
        segment, = chain.segments(rows)
        self.assertEqual([i for i, _, _ in segment], [2, 3])
        self.assertEqual(chain.optimize(segment, drink=0).mana, 20)
        for last in (-8, -8.001):
            rows[1]["last_spend"] = last
            segment, = chain.segments(rows)
            self.assertEqual(len(segment), 3)

    def test_performance_report_keeps_pre_pull_payment_time(self):
        saved = row(1, 0, pull())["saved"]
        native = dict(health=dict(died=False), casts={})
        trace = dict(incoming_damage=[], carry_in=dict(last_spend=-6))
        with patch.object(report.recordings, "match_recordings", return_value=[(saved, native)]), \
             patch.object(report.recordings, "saved_character"), \
             patch.object(report.recordings, "encounter_groups", return_value=("Dungeon", [])), \
             patch.object(report.rr, "replay_groups", return_value=[]), \
             patch.object(report.rr.observations, "extract_timelines", return_value={("run", 1): trace}), \
             patch.object(report, "describe", return_value="") as describe:
            report.build({}, {}, {})
        self.assertEqual(describe.call_args.args[2][0].get("last_spend"), -6)

    def test_last_payment_in_gap_restarts_chain_but_payment_at_combat_end_does_not(self):
        # Pull 1 ends at 2s. Pull 2's two seconds of delay place its last payment at 2s.
        # Pull 3 starts four seconds after pull 2 ends, so the same delay implies a payment in the gap.
        rows = [row(1, 0, pull({"Hit": Action(10)}, [(2, "Hit")])),
                row(2, 5, pull(mana=90, initial_spirit_delay=2)),
                row(3, 11, pull(mana=15, spirit=10, initial_spirit_delay=2)),
                row(4, 13, pull())]
        segments = list(chain.segments(rows))
        self.assertEqual([[i for i, _, _ in segment] for segment in segments], [[1, 2], [3, 4]])
        self.assertEqual(chain.optimize(segments[1], drink=0).mana, 15)

    def test_death_ends_chain_and_next_pull_uses_recorded_mana_and_timer(self):
        first = pull({"Hit": Action(90)}, [(0, "Hit")])
        restart = pull(mana=35, spirit=10, initial_spirit_delay=1)
        rows = [row(1, 0, first), row(2, 2, pull(), died=True), row(3, 12, restart), row(4, 14, pull())]
        segments = list(chain.segments(rows))
        self.assertEqual([[i for i, _, _ in segment] for segment in segments], [[1, 2], [3, 4]])
        after = chain.optimize(segments[1], drink=0)
        self.assertEqual(after.steps[0][1:5], (0, 35, 45, 0))
        self.assertEqual(after.mana, 45)

    def test_native_millisecond_boundaries_distinguish_adjacent_and_overlapping_pulls(self):
        first = row(1, 0, pull(duration=.1))
        segment, = chain.segments([first, row(2, .1, pull())])
        self.assertEqual(segment[1][2], 0)
        self.assertFalse(list(chain.segments([first, row(2, .099, pull())])))

    def test_zone_change_restarts_at_recorded_balance(self):
        rows = [row(1, 0, pull()), row(2, 3, pull(mana=15)), row(3, 5, pull())]
        rows[0]["saved"]["zone"] = "Outdoors"
        segment, = chain.segments(rows)
        self.assertEqual([i for i, _, _ in segment], [2, 3])
        self.assertEqual(chain.optimize(segment, drink=0).mana, 15)


class ScheduleTiming(unittest.TestCase):
    def hammer(self):
        casts = [(0, "Hammer of Wrath")]
        p = pull({"Hammer of Wrath": Action(40, cast_time=.87, threat=1200)}, casts,
                 mana_events=[(1, 20, None)])
        p.observed_durations = {(0, "Hammer of Wrath"): 1.279}
        p.actual = replay(p.rules, p.duration, p.mana, casts, observed_durations=p.observed_durations, **p.fight)
        return p

    def test_recorded_payment_occurs_after_a_capped_return(self):
        p = self.hammer()
        first = row(1, 0, p)
        first["alt"] = first["reserve"] = replay(p.rules, p.duration, p.mana, [], **p.fight)
        second = row(2, 2, pull({"Hit": Action(80, threat=1000)}, [(0, "Hit")]))
        segment, = chain.segments([first, second])
        best = chain.optimize(segment)
        self.assertEqual(p.actual.mana_remaining, 60)
        self.assertEqual(best.steps[0][3], 60)
        self.assertEqual(best.wait, 4)
        self.assertEqual(chain.optimize(segment, drink=0).threat, 1000)

    def test_same_cast_starts_with_different_completion_times_are_distinct(self):
        p = self.hammer()
        first = row(1, 0, p)
        first["alt"] = first["reserve"] = replay(p.rules, p.duration, p.mana, p.actual.casts, **p.fight)
        second = row(2, 2, pull({"Hit": Action(80)}, [(0, "Hit")]))
        segment, = chain.segments([first, second])
        best = chain.optimize(segment, drink=0)
        self.assertIsNotNone(best)
        self.assertEqual(best.steps[0][0], "Threat")
        self.assertEqual(best.steps[0][3], 80)

    def test_more_mana_before_a_cast_can_require_more_drinking_later(self):
        first = pull({"Cheap": Action(70, threat=100), "Costly": Action(80, threat=100)},
                     [(0, "Cheap")], duration=1)
        start = row(1, 0, first)
        start["alt"] = replay(first.rules, 1, 100, [(0, "Costly")])
        middle = pull({"Cast": Action(40, cast_time=1.5, threat=100)}, [(0, "Cast")], duration=1.5, spirit=10)
        final = pull({"Hit": Action(15, threat=154)}, [(0, "Hit")], duration=4.3)
        segment, = chain.segments([start, row(2, 1, middle), row(3, 2.5, final)])
        # Four seconds drinking before Cast restore spirit for its entire duration.
        # The cheaper opener needs two seconds before Cast and three more before Hit.
        best = chain.optimize(segment)
        self.assertEqual(best.steps[0][0], "Threat")
        self.assertEqual([step[4] for step in best.steps], [0, 4, 0])
        self.assertAlmostEqual(best.threat / (6.8 + best.wait), 32.78, places=2)
