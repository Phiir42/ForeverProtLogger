"""tools/usage_meter.py: meter parsing, points spent today across a weekly reset, and the period allowance."""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import usage_meter as um

EST = timezone(timedelta(hours=-5))
NOW = datetime(2026, 12, 19, 13, 0, tzinfo=EST)          # Saturday, in the 1 pm period
MIDNIGHT = datetime(2026, 12, 19, 0, 0, tzinfo=EST).timestamp()
WEEK_RESET = datetime(2026, 12, 25, 9, 0, tzinfo=EST).timestamp()

# The /usage text Claude Code printed on the PC on 19 December 2026 (local breakdown cut).
USAGE = ("Current session: 3% used · 38m of 5h · resets Dec 19, 12am (America/New_York)\n"
         "Current week (all models): 4% used · day 1 of 7 · resets Dec 25, 9am\n"
         "Current week (Fable): 4% used · resets Dec 25, 9am\n")


def row(hours_after_midnight: float, week: float, resets_at: float = WEEK_RESET, **extra) -> dict:
    return {"provider": "claude", "t": MIDNIGHT + hours_after_midnight * 3600, "week": week,
            "resets_at": resets_at, **extra}


class Parse(unittest.TestCase):
    def test_claude_usage_text(self):
        reading = um.parse_claude(USAGE, datetime(2026, 12, 18, 19, 40, tzinfo=EST))
        self.assertEqual(reading["week"], 4.0)
        self.assertEqual(reading["session"], 3.0)
        self.assertEqual(reading["resets_at"], WEEK_RESET)
        self.assertEqual(reading["session_resets_at"], MIDNIGHT)

    def test_claude_text_without_week_line_is_an_error(self):
        with self.assertRaises(ValueError):
            um.parse_claude("Current session: 3% used", NOW)

    def test_reset_with_time_only_is_the_next_one(self):
        self.assertEqual(um.reset_time("3:45pm", NOW), datetime(2026, 12, 19, 15, 45, tzinfo=EST).timestamp())
        self.assertEqual(um.reset_time("9am", NOW), datetime(2026, 12, 20, 9, 0, tzinfo=EST).timestamp())

    def test_reset_in_january_read_in_december(self):
        self.assertEqual(um.reset_time("Jan 1, 9am", NOW), datetime(2027, 1, 1, 9, 0, tzinfo=EST).timestamp())

    def test_codex_single_week_window(self):
        # The answer Codex gave on the PC on 19 December 2026 (Pro Lite: one 7-day window as primary).
        result = {"rateLimits": {"primary": {"usedPercent": 91, "windowDurationMins": 10080,
                                             "resetsAt": 1797719966}, "secondary": None,
                                 "planType": "prolite", "credits": {"hasCredits": False, "balance": "0"}}}
        reading = um.parse_codex(result)
        self.assertEqual(reading, {"week": 91.0, "resets_at": 1797719966})

    def test_codex_week_is_picked_by_length(self):
        result = {"rateLimits": {"primary": {"usedPercent": 40, "windowDurationMins": 300, "resetsAt": 1},
                                 "secondary": {"usedPercent": 12, "windowDurationMins": 10080, "resetsAt": 2}}}
        reading = um.parse_codex(result)
        self.assertEqual((reading["week"], reading["session"]), (12.0, 40.0))

    def test_codex_without_week_is_an_error(self):
        with self.assertRaises(ValueError):
            um.parse_codex({"rateLimits": {"primary": {"usedPercent": 1, "windowDurationMins": 300}}})


class Spent(unittest.TestCase):
    def test_rises_since_the_last_reading_before_midnight(self):
        rows = [row(-1, 10), row(-0.25, 11), row(3, 12), row(9, 15), row(12, 14.5)]
        self.assertEqual(um.spent_since(rows, MIDNIGHT), (4.0, True))

    def test_reset_does_not_erase_the_day(self):
        later = WEEK_RESET + 7 * 86400
        rows = [row(-0.5, 90), row(8, 95), row(10, 2, resets_at=later), row(12, 5, resets_at=later)]
        self.assertEqual(um.spent_since(rows, MIDNIGHT), (5 + 2 + 3, True))

    def test_no_reading_before_midnight_is_unknown(self):
        total, known = um.spent_since([row(9, 40), row(12, 42)], MIDNIGHT)
        self.assertFalse(known)

    def test_other_readings_leave_the_total_unchanged(self):
        rows = [row(-0.25, 11), row(3, 12), row(9, 15)]
        extra = rows + [row(5, 12), row(6, 12)]       # an extra wake of the service with no use in between
        self.assertEqual(um.spent_since(rows, MIDNIGHT), um.spent_since(extra, MIDNIGHT))


class Allowance(unittest.TestCase):
    def latest(self, week=20.0, **extra):
        return {"t": NOW.timestamp() - 60, "week": week, "resets_at": WEEK_RESET, **extra}

    def test_period_allows_at_most_three_points(self):
        self.assertEqual(um.allowance(self.latest(), 0, True, NOW, False)["allowed"], 3)

    def test_target_minus_spent(self):
        # 5 pm period: target 9, eight points used today leaves one (COORDINATOR.md's example).
        at5 = NOW.replace(hour=17)
        latest = {"t": at5.timestamp() - 60, "week": 10.0, "resets_at": WEEK_RESET}
        self.assertEqual(um.allowance(latest, 8, True, at5, False)["allowed"], 1)

    def test_nothing_before_the_first_checkpoint(self):
        early = NOW.replace(hour=7)
        latest = {"t": early.timestamp(), "week": 20.0, "resets_at": WEEK_RESET}
        self.assertEqual(um.allowance(latest, 0, True, early, False)["allowed"], 0)

    def test_pause_stale_and_unknown_stop_work(self):
        self.assertEqual(um.allowance(self.latest(), 0, True, NOW, True)["allowed"], 0)
        stale = {"t": NOW.timestamp() - um.STALE_S - 1, "week": 20.0, "resets_at": WEEK_RESET}
        self.assertEqual(um.allowance(stale, 0, True, NOW, False)["allowed"], 0)
        self.assertEqual(um.allowance(self.latest(), 0, False, NOW, False)["allowed"], 0)
        self.assertEqual(um.allowance(None, 0, True, NOW, False)["allowed"], 0)

    def test_full_five_hour_window_stops_work(self):
        result = um.allowance(self.latest(session=85.0), 0, True, NOW, False)
        self.assertEqual(result["allowed"], 0)
        self.assertIn("5-hour", result["why"])

    def test_short_week_spreads_what_is_left(self):
        # 6 days to the reset with 42 points left: 7 a day, so the 1 pm target of 6 becomes 3.
        latest = self.latest(week=58.0)
        self.assertEqual(um.allowance(latest, 2, True, NOW, False)["allowed"], 1)

    def test_never_past_the_weekly_allowance(self):
        reset_tonight = NOW.replace(hour=17, minute=39).timestamp()
        latest = {"t": NOW.timestamp() - 60, "week": 98.5, "resets_at": reset_tonight}
        self.assertEqual(um.allowance(latest, 0, True, NOW, False)["allowed"], 0.5)


class Summary(unittest.TestCase):
    def test_summary_per_provider(self):
        rows = [row(-0.25, 3), row(12.9, 5, session=10.0),
                {"provider": "codex", "t": NOW.timestamp() - 30, "error": "FileNotFoundError: codex"}]
        summary = um.summarize(rows, NOW, False)
        claude, codex = summary["providers"]["claude"], summary["providers"]["codex"]
        self.assertEqual((claude["spent_today"], claude["allowed"]), (2.0, 3))
        self.assertEqual(codex["allowed"], 0)
        self.assertEqual(codex["last_error"], "FileNotFoundError: codex")


if __name__ == "__main__":
    unittest.main()
