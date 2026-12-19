"""tools/usage_meter.py: meter parsing, points spent today across a weekly reset, and the period allowance."""
import json
import sys
import tempfile
from unittest.mock import patch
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
        self.assertEqual(reading, {"week": 91.0, "resets_at": 1797719966, "session_window": False})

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
    base = {"t": NOW.timestamp() - 60, "week": week, "resets_at": NOW.timestamp() + days_to_reset * 86400,
            "session_window": False}
    return {**base, **extra}


class Pace(unittest.TestCase):
    def test_expected_pace_is_fourteen_points_a_day(self):
        week = um.pace(reading(20.0, 5), NOW)                  # two days into the week
        self.assertEqual((week["expected"], week["ahead"], week["mode"]), (28.0, -8.0, "flexible"))

    def test_bands(self):
        # Two days in: the pace is 28 points.
        for used, mode in ((10, "surplus"), (20, "flexible"), (28, "normal"), (33, "normal"), (36, "reduced"),
                           (39, "suspended")):
            self.assertEqual(um.pace(reading(used, 5), NOW)["mode"], mode, used)

    def test_ceiling_keeps_personal_capacity_until_the_last_two_days(self):
        # Nobody else used anything: the ceiling follows the 70% share and releases the unused personal 20 points
        # only over the last 48 hours. The contingency's 10 points are never released.
        self.assertAlmostEqual(um.pace(reading(0, 5), NOW)["ceiling"], 20.0, places=1)       # two days in
        self.assertAlmostEqual(um.pace(reading(0, 2), NOW)["ceiling"], 50.0, places=1)       # 48 h left
        self.assertAlmostEqual(um.pace(reading(0, 1), NOW)["ceiling"], 70.0, places=1)       # 24 h left
        self.assertLessEqual(um.pace(reading(0, 0.01), NOW)["ceiling"], 90.0)

    def test_personal_use_counts_up_to_its_share(self):
        # Two days in at 20%, 5 of them from logged periods: 15 points of other use, of which the 20% share by now
        # (5.7) raises the ceiling. Use beyond the share does not.
        week = um.pace(reading(20.0, 5), NOW, autonomous=5.0)
        self.assertEqual((week["personal_seen"], week["ceiling"]), (15.0, 25.7))

    def test_no_reset_time_no_pace(self):
        self.assertIsNone(um.pace({"t": 0, "week": 5.0}, NOW))


class Allowance(unittest.TestCase):
    def test_normal_period_is_capped_by_the_ceiling(self):
        # Two days in at 24% (normal band), 20 points of it from Chris: the ceiling of 25.7 leaves 1.7.
        self.assertEqual(um.allowance(reading(24.0, 5), NOW, False, autonomous=4.0)["allowed"], 1.7)

    def test_surplus_allows_more(self):
        self.assertEqual(um.allowance(reading(30.0, 1), NOW, False)["allowed"], 4)

    def test_heavy_use_elsewhere_suspends_autonomous_work(self):
        # Chris used 40 points on another project in the first two days: 12 ahead of the pace.
        result = um.allowance(reading(40.0, 5), NOW, False)
        self.assertEqual(result["allowed"], 0)
        self.assertIn("ahead of the weekly pace", result["why"])

    def test_ceiling_is_never_passed_but_closing_work_may_continue(self):
        # Half a day left at 88%: the ceiling is 70 x 6.5/7 + 0.75 x 20 = 80, so no new work. Closing work already
        # started may still use a point, but never the 10-point contingency (Chris, 19 December 2026).
        result = um.allowance(reading(88.0, 0.5), NOW, False)
        self.assertEqual(result["allowed"], 0)
        self.assertIn("ceiling", result["why"])
        self.assertEqual(result["closing"], 1.0)
        self.assertEqual(um.allowance(reading(99.5, 0.5), NOW, False)["closing"], 0.5)
        self.assertEqual(um.allowance(reading(100.0, 0.5), NOW, False)["closing"], 0)

    def test_pause_stale_and_missing_stop_work(self):
        self.assertEqual(um.allowance(reading(10.0, 5), NOW, True)["allowed"], 0)
        stale = reading(10.0, 5)
        stale["t"] = NOW.timestamp() - um.STALE_S - 1
        self.assertEqual(um.allowance(stale, NOW, False)["allowed"], 0)
        self.assertEqual(um.allowance(None, NOW, False)["allowed"], 0)

    def test_full_five_hour_window_stops_work(self):
        result = um.allowance(reading(10.0, 5, session=100.0), NOW, False)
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
        self.assertNotIn("ceiling", text.lower())
        self.assertIn("1 periods this week measured 2.5 points (each ±1), an upper bound", text)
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
        self.assertEqual(claude["schedule"]["pace"]["mode"], "surplus")   # 5% a day and a half into the week
        self.assertEqual(claude["schedule"]["allowed"], 4)
        self.assertEqual(codex["schedule"]["allowed"], 0)
        self.assertEqual(codex["last_error"], "FileNotFoundError: codex")
        self.assertEqual((claude["available"], claude["why"]), (True, ""))
        self.assertEqual((codex["available"], codex["why"]), (False, "latest reading failed"))

    def test_the_old_ceiling_does_not_make_a_provider_unavailable(self):
        # The PC's summary on 19 December 2026: 21% used with the ceiling at 17 said "reached this point's
        # ceiling", which read as no work may start. Assigned work has no budget (Chris, 19 December 2026).
        rows = [row(-0.25, 8.0, session=1.0, session_window=True), row(12.9, 21.0, session=18.0, session_window=True)]
        claude = um.summarize(rows, NOW, False)["providers"]["claude"]
        self.assertEqual((claude["available"], claude["why"]), (True, ""))
        self.assertEqual(claude["schedule"]["allowed"], 0)
        self.assertNotIn("pace", claude)
        self.assertNotIn("allowed", claude)
        text = um.report({"providers": {"claude": claude}}, [])
        self.assertIn("a reviewer may start", text)
        self.assertNotIn("ceiling", text)
        claude = um.summarize(rows, NOW, True)["providers"]["claude"]
        self.assertFalse(claude["available"])
        self.assertIn("no reviewer may start (paused", um.report({"providers": {"claude": claude}}, []))

    def test_summary_breaks_timestamp_ties_like_the_launch_check(self):
        # Codex's review of PR 450: with a good and a failed reading at the same time, the summary took the first
        # and called the provider available while coordinator.provider_capacity took the last and refused it.
        good = row(12.9, 5, session=1.0, session_window=True)
        failed = {"provider": "claude", "t": good["t"], "error": "TimeoutExpired: claude"}
        self.assertFalse(um.summarize([good, failed], NOW, False)["providers"]["claude"]["available"])
        self.assertTrue(um.summarize([failed, good], NOW, False)["providers"]["claude"]["available"])

    def test_report_does_not_round_a_nearly_full_week_up_to_100(self):
        # Codex's review of PR 450: 99.8% printed as "100% of the week used" beside "a reviewer may start".
        rows = [row(-0.25, 90.0, session=1.0, session_window=True), row(12.9, 99.8, session=1.0, session_window=True)]
        text = um.report(um.summarize(rows, NOW, False), [])
        self.assertIn("99.8% of the week used", text)
        self.assertIn("a reviewer may start", text)


if __name__ == "__main__":
    unittest.main()


class ReviewDefects(unittest.TestCase):
    """Defects found by Codex's review of PRs 419 and 420 (19 December 2026)."""

    def test_expired_weekly_reset_allows_nothing(self):
        # A fresh reading whose reset time has passed describes a window that no longer exists.
        result = um.allowance(reading(5.0, -0.5, session=1.0, session_window=True), NOW, False)
        self.assertEqual(result["allowed"], 0)
        self.assertIn("reset", result["why"])

    def test_missing_claude_five_hour_reading_allows_nothing(self):
        result = um.allowance(reading(5.0, 5, session_window=True), NOW, False)
        self.assertEqual(result["allowed"], 0)
        self.assertIn("5-hour", result["why"])
        reading_text = um.parse_claude("Current week (all models): 4% used · resets Dec 25, 9am\n", NOW)
        self.assertTrue(reading_text["session_window"])
        self.assertNotIn("session", reading_text)

    def test_codex_without_a_short_window_says_so(self):
        week_only = um.parse_codex({"rateLimits": {"primary": {"usedPercent": 9, "windowDurationMins": 10080,
                                                               "resetsAt": 2}, "secondary": None}})
        self.assertFalse(week_only["session_window"])
        self.assertGreater(um.allowance(reading(5.0, 5, session_window=False), NOW, False)["allowed"], 0)

    def test_failed_closing_reading_is_reported_as_unknown(self):
        start = {"claude": {"week": 20.0, "resets_at": WEEK_RESET}, "codex": {"week": 50.0, "resets_at": 1}}
        end = {"claude": {"error": "TimeoutExpired: claude"}, "codex": {"week": 51.0, "resets_at": 1}}
        rows = [{"t": MIDNIGHT + 13 * 3600, "event": "start", "text": "task", "plan": {"claude": 2},
                 "readings": start},
                {"t": MIDNIGHT + 14 * 3600, "event": "end", "text": "done", "readings": end}]
        period = um.periods_today(rows, NOW.replace(hour=22))[0]
        self.assertIsNone(period["measured"]["claude"])
        self.assertEqual(period["measured"]["codex"], 1.0)
        now = NOW.replace(hour=22)
        summary = um.summarize([row(-0.25, 20.0, session=1.0, session_window=True),
                                row(21.9, 22.0, session=1.0, session_window=True)], now, False)
        text = um.report(summary, um.periods_today(rows, now), rows, now)
        self.assertIn("1 incomplete", text)


class IncompleteAttribution(unittest.TestCase):
    """Codex's review of PR 422 (19 December 2026): use that the period log cannot attribute must count as
    autonomous, so a failed reading, an open period or unrecorded autonomous work never raises `allowed`."""

    # Monday 9 am, four days before Friday's reset: 70 times the share gone is 30 points.
    now = datetime(2026, 12, 21, 9, 0, tzinfo=EST)
    week_start = WEEK_RESET - um.WEEK_S

    def at(self, day: int, hour: float) -> float:
        return datetime(2026, 12, day, tzinfo=EST).timestamp() + hour * 3600

    def sample(self, t: float, week: float) -> dict:
        return {"t": t, "week": week, "resets_at": WEEK_RESET, "session_window": False}

    def log(self, t: float, event: str, week: float | None, text: str = "") -> dict:
        got = self.sample(t - 30, week) if week is not None else {"t": t - 30, "error": "TimeoutExpired: claude"}
        return {"t": t, "event": event, "text": text, "readings": {"claude": got}}

    def claude(self, readings: list[dict], periods: list[dict]) -> dict:
        rows = [{"provider": "claude", **r} for r in readings]
        return um.summarize(rows, self.now, False, periods)["providers"]["claude"]["schedule"]

    def test_codex_case_failed_closing_reading(self):
        # 30% used: 27 measured over complete periods, then a 3-point assignment whose closing reading failed.
        # Counting the unknown period as zero called 3 points personal and allowed 3 more.
        readings = [self.sample(self.at(18, 10), 0.0), self.sample(self.at(20, 16), 30.0),
                    self.sample(self.now.timestamp() - 60, 30.0)]
        periods = [self.log(self.at(19, 10), "start", 0.0), self.log(self.at(19, 12), "end", 27.0),
                   self.log(self.at(20, 14), "start", 27.0), self.log(self.at(20, 15), "end", None)]
        info = self.claude(readings, periods)
        self.assertEqual(info["pace"]["personal_seen"], 0.0)
        self.assertEqual(info["allowed"], 0)

    def scenario(self) -> tuple[list[dict], list[dict]]:
        """Two complete periods on Sunday (10 and 6 points) and 10 points of personal use outside every scheduled
        window. Readings stay flat across each scheduled slot unless a test says otherwise."""
        readings = [self.sample(self.at(18, 10), 0.0), self.sample(self.at(20, 10), 0.0),
                    self.sample(self.at(20, 11), 4.0), self.sample(self.at(20, 16), 14.0),
                    self.sample(self.at(20, 16.75), 20.0), self.sample(self.at(20, 17.5), 20.0),
                    self.sample(self.at(20, 20), 26.0), self.sample(self.now.timestamp() - 60, 26.0)]
        periods = [self.log(self.at(20, 13), "start", 4.0), self.log(self.at(20, 15), "end", 14.0),
                   self.log(self.at(20, 18), "start", 20.0), self.log(self.at(20, 19), "end", 26.0)]
        return readings, periods

    def test_complete_log_credits_personal_use(self):
        info = self.claude(*self.scenario())
        self.assertEqual(info["pace"]["personal_seen"], 10.0)

    def test_no_failed_reading_raises_the_allowance(self):
        readings, periods = self.scenario()
        base = self.claude(readings, periods)
        for i in range(len(periods)):
            broken = [dict(p) for p in periods]
            broken[i] = self.log(periods[i]["t"], periods[i]["event"], None)
            info = self.claude(readings, broken)
            self.assertLessEqual(info["pace"]["personal_seen"], base["pace"]["personal_seen"], i)
            self.assertLessEqual(info["pace"]["ceiling"], base["pace"]["ceiling"], i)
            self.assertLessEqual(info["allowed"], base["allowed"], i)

    def test_missing_period_end_counts_as_autonomous(self):
        readings, periods = self.scenario()
        info = self.claude(readings, periods[:1] + periods[2:])     # the first period never logged its end
        self.assertEqual(info["pace"]["personal_seen"], 4.0)        # all use until the next start is autonomous
        info = self.claude(readings, periods[:3])                   # the second is still open
        self.assertEqual(info["pace"]["personal_seen"], 10.0)

    def test_stale_closing_reading_counts_as_failed(self):
        readings, periods = self.scenario()
        stale = dict(periods[3], readings={"claude": self.sample(self.at(20, 18.5), 22.0)})
        info = self.claude(readings, periods[:3] + [stale])
        self.assertEqual(info["pace"]["personal_seen"], 10.0)       # the 8 pm reading closes it, not 22 at 6:30

    def test_use_in_a_scheduled_slot_without_a_record_counts_as_autonomous(self):
        # An idle checkpoint (another period working, a pause) takes no reading. When the 6 points between the
        # periods fall in the 4:52 pm slot they count as autonomous.
        readings, periods = self.scenario()
        readings[3:5] = [self.sample(self.at(20, 16.8), 14.0), self.sample(self.at(20, 17.2), 20.0)]
        info = self.claude(readings, periods)
        self.assertEqual(info["pace"]["personal_seen"], 4.0)

    def test_checkpoint_overhead_and_work_left_count_as_autonomous(self):
        # The run opens its checkpoint 20 minutes after the slot starts (thread start, Remote Control) and closes
        # it with a PR watcher still running; use until the next checkpoint opens counts as autonomous.
        readings = [self.sample(self.at(18, 10), 0.0), self.sample(self.at(19, 10), 0.0),
                    self.sample(self.at(19, 11), 4.0),                      # personal
                    self.sample(self.at(19, 13), 6.0),                      # 2 points of overhead before the open
                    self.sample(self.at(19, 16.5), 12.0),                   # late review after the close
                    self.sample(self.now.timestamp() - 60, 12.0)]
        open_t = self.at(19, 13.2)
        periods = [self.log(open_t, "open", 6.0), self.log(self.at(19, 15), "close", 10.0, "work-left")]
        self.assertEqual(self.claude(readings, periods)["pace"]["personal_seen"], 4.0)
        closed = periods[:1] + [self.log(self.at(19, 15), "close", 10.0)]
        self.assertEqual(self.claude(readings, closed)["pace"]["personal_seen"], 6.0)


class Capacity(unittest.TestCase):
    def test_monitor_and_review_use_separate_summary_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            other = root / "today.tmp"
            other.write_text("another writer")
            with patch.object(um, "DIR", root), patch.object(um, "SUMMARY", root / "today.json"):
                um.write_summary({"reading": 42})
                self.assertEqual(json.loads(um.SUMMARY.read_text()), {"reading": 42})
                self.assertEqual(other.read_text(), "another writer")

    def test_all_remaining_subscription_capacity_is_available(self):
        for used in (80, 90, 97, 99.9):
            self.assertEqual(um.capacity(reading(used, 1, session=used, session_window=True), NOW, False), "")

    def test_exhaustion_and_unknown_readings(self):
        stale = reading(10, 5)
        stale["t"] = NOW.timestamp() - um.STALE_S - 1
        for latest in (None, stale, reading(10, -1), reading(100, 1), reading(2, 1, session_window=True),
                       reading(2, 1, session=100), reading(float("nan"), 1), reading(2, 1, session=-1)):
            with self.subTest(latest=latest):
                self.assertTrue(um.capacity(latest, NOW, False))
        self.assertIn("paused", um.capacity(reading(1, 2), NOW, True))

    def test_allowance_keeps_its_answers_after_the_split(self):
        # Refactor check: the shared checks give the same reasons as before.
        self.assertIn("paused", um.allowance(reading(10.0, 5), NOW, True)["why"])
        self.assertEqual(um.allowance(None, NOW, False)["why"], "no reading")
        self.assertIn("5-hour window reading missing",
                      um.allowance(reading(10.0, 5, session_window=True), NOW, False)["why"])
        self.assertIn("ended window", um.allowance(reading(10.0, -1), NOW, False)["why"])


class Interactive(unittest.TestCase):
    def row(self, minutes, event, text, week, **extra):
        t = NOW.timestamp() + minutes * 60
        return {"t": t, "event": event, "text": text,
                "readings": {"claude": {"t": t, "week": week, "resets_at": WEEK_RESET}}, **extra}

    def test_interactive_tasks_and_reviews_are_reported_apart_from_periods(self):
        rows = [self.row(0, "start", "auto-task", 10.0, plan={"claude": 1}),
                self.row(5, "istart", "tooltip-fix", 10.0, plan={"claude": 2}, request="https://claude.ai/x"),
                self.row(10, "review", "tooltip-fix", 11.0, mode="interactive", task="tooltip-fix", pr=431,
                         provider="claude", fallback="codex: week at 92%", exceptions=[]),
                self.row(20, "end", "done", 12.0),
                self.row(30, "iend", "tooltip-fix", 13.0, result="done")]
        tasks, reviews = um.interactive_since(rows, NOW.timestamp() - 1)
        self.assertEqual([(t["task"], t["planned"], t["measured"], t["result"]) for t in tasks],
                         [("tooltip-fix", {"claude": 2}, {"claude": 3.0}, "done")])
        self.assertEqual([(r["pr"], r["provider"], r["mode"]) for r in reviews], [(431, "claude", "interactive")])
        period, = um.periods_since(rows, NOW.timestamp() - 1)
        self.assertEqual((period["task"], period["measured"]), ("auto-task", {"claude": 2.0}))
        later = NOW + timedelta(hours=1)
        text = um.report({"providers": {}}, [], rows, later)
        self.assertIn("Interactive", text)
        self.assertIn("https://claude.ai/x", text)
        self.assertIn("Review", text)
        self.assertIn("fallback: codex: week at 92%", text)

    def test_interactive_rows_add_no_autonomous_window(self):
        rows = [self.row(-300, "istart", "fix", 10.0), self.row(-200, "review", "fix", 10.0, mode="interactive"),
                self.row(-100, "iend", "fix", 12.0)]
        now = NOW + timedelta(hours=2)
        week_start = WEEK_RESET - um.WEEK_S
        self.assertEqual(um.autonomous_windows(rows, "claude", week_start, now),
                         um.autonomous_windows([], "claude", week_start, now))
