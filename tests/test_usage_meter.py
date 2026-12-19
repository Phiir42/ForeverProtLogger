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


class SilentCodex(unittest.TestCase):
    def test_a_silent_app_server_is_ended_by_the_timeout(self):
        import subprocess
        import tempfile
        import time
        from unittest import mock
        real = subprocess.Popen
        sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(um, "DIR", Path(folder)), \
                mock.patch.object(um, "find", return_value=sys.executable), \
                mock.patch.object(um, "TIMEOUT_S", 1), \
                mock.patch.object(um.subprocess, "Popen", lambda args, **kw: real(sleeper, **kw)):
            start = time.monotonic()
            with self.assertRaises(ValueError):
                um.read_codex(NOW)
            self.assertLess(time.monotonic() - start, 10)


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


def reading(week: float, days_to_reset: float, **extra) -> dict:
    return {"t": NOW.timestamp() - 60, "week": week, "resets_at": NOW.timestamp() + days_to_reset * 86400, **extra}


class Pace(unittest.TestCase):
    def test_expected_pace_is_fourteen_points_a_day(self):
        week = um.pace(reading(20.0, 5), NOW)                  # two days into the week
        self.assertEqual((week["expected"], week["ahead"], week["mode"]), (28.0, -8.0, "flexible"))

    def test_bands(self):
        # Two days in: the pace is 28 points.
        for used, mode in ((10, "surplus"), (20, "flexible"), (28, "normal"), (33, "normal"), (36, "reduced"),
                           (39, "suspended")):
            self.assertEqual(um.pace(reading(used, 5), NOW)["mode"], mode, used)

    def test_reserve_is_released_towards_the_reset(self):
        self.assertEqual(um.pace(reading(0, 7), NOW)["reserve"], 30.0)
        self.assertEqual(um.pace(reading(0, 3.5), NOW)["reserve"], 15.0)
        self.assertEqual(um.pace(reading(0, 0.1), NOW)["reserve"], 5.3)  # the last half of the contingency stays

    def test_no_reset_time_no_pace(self):
        self.assertIsNone(um.pace({"t": 0, "week": 5.0}, NOW))


class Allowance(unittest.TestCase):
    def test_normal_period_ceiling(self):
        self.assertEqual(um.allowance(reading(28.0, 5), NOW, False)["allowed"], 2.5)

    def test_surplus_allows_more(self):
        self.assertEqual(um.allowance(reading(10.0, 5), NOW, False)["allowed"], 4)

    def test_heavy_use_elsewhere_suspends_autonomous_work(self):
        # Chris used 40 points on another project in the first two days: 12 ahead of the pace.
        result = um.allowance(reading(40.0, 5), NOW, False)
        self.assertEqual(result["allowed"], 0)
        self.assertIn("ahead of the weekly pace", result["why"])

    def test_reserve_is_never_spent(self):
        # Half a day left at 93%: 7 points remain and the reserve is 20 x 0.5/7 + 5 = 6.4, so 0.6 may be started.
        self.assertEqual(um.allowance(reading(93.0, 0.5), NOW, False)["allowed"], 0.6)
        result = um.allowance(reading(96.0, 0.5), NOW, False)
        self.assertEqual(result["allowed"], 0)
        self.assertIn("reserve", result["why"])

    def test_pause_stale_and_missing_stop_work(self):
        self.assertEqual(um.allowance(reading(10.0, 5), NOW, True)["allowed"], 0)
        stale = reading(10.0, 5)
        stale["t"] = NOW.timestamp() - um.STALE_S - 1
        self.assertEqual(um.allowance(stale, NOW, False)["allowed"], 0)
        self.assertEqual(um.allowance(None, NOW, False)["allowed"], 0)

    def test_full_five_hour_window_stops_work(self):
        result = um.allowance(reading(10.0, 5, session=85.0), NOW, False)
        self.assertEqual(result["allowed"], 0)
        self.assertIn("5-hour", result["why"])


class Periods(unittest.TestCase):
    def test_planned_and_measured_per_period(self):
        start = {"claude": {"week": 20.0, "resets_at": WEEK_RESET}, "codex": {"week": 50.0, "resets_at": 1}}
        end = {"claude": {"week": 22.5, "resets_at": WEEK_RESET}, "codex": {"week": 51.0, "resets_at": 1}}
        rows = [{"t": MIDNIGHT + 13 * 3600, "event": "start", "text": "fix healer refit", "plan": {"claude": 2},
                 "readings": start},
                {"t": MIDNIGHT + 14 * 3600, "event": "end", "text": "PR merged", "readings": end},
                {"t": MIDNIGHT - 3600, "event": "start", "text": "yesterday", "readings": start}]
        today = um.periods_today(rows, NOW.replace(hour=22))
        self.assertEqual(len(today), 1)
        self.assertEqual(today[0]["planned"], {"claude": 2})
        self.assertEqual(today[0]["measured"], {"claude": 2.5, "codex": 1.0})

    def test_report_names_the_upper_bound(self):
        start = {"claude": {"week": 20.0, "resets_at": WEEK_RESET}}
        end = {"claude": {"week": 22.5, "resets_at": WEEK_RESET}}
        rows = [{"t": MIDNIGHT + 13 * 3600, "event": "start", "text": "task", "readings": start},
                {"t": MIDNIGHT + 14 * 3600, "event": "end", "text": "done", "readings": end}]
        now = NOW.replace(hour=22)
        summary = um.summarize([dict(row(-0.25, 20.0)), dict(row(21.9, 22.5))], now, False)
        text = um.report(summary, um.periods_today(rows, now), rows, now)
        self.assertIn("1 periods this week measured 2.5 points, an upper bound", text)
        self.assertIn(" task: planned -, measured {'claude': 2.5}; done.", text)   # the hour is the PC's local time

    def test_plan_arguments(self):
        self.assertEqual(um.parse_plan(["claude=2", "codex=1.5"]), {"claude": 2.0, "codex": 1.5})
        with self.assertRaises(SystemExit):
            um.parse_plan(["gemini=1"])


class Summary(unittest.TestCase):
    def test_summary_per_provider(self):
        rows = [row(-0.25, 3), row(12.9, 5, session=10.0),
                {"provider": "codex", "t": NOW.timestamp() - 30, "error": "FileNotFoundError: codex"}]
        summary = um.summarize(rows, NOW, False)
        claude, codex = summary["providers"]["claude"], summary["providers"]["codex"]
        self.assertEqual(claude["spent_today"], 2.0)
        self.assertEqual(claude["pace"]["mode"], "surplus")       # 5% used a day and a half into the week
        self.assertEqual(claude["allowed"], 4)
        self.assertEqual(codex["allowed"], 0)
        self.assertEqual(codex["last_error"], "FileNotFoundError: codex")


if __name__ == "__main__":
    unittest.main()
