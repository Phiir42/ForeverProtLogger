"""tools/usage_meter.py: meter parsing, points spent today across a weekly reset, and reviewer availability."""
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
NOW = datetime(2026, 12, 19, 13, 0, tzinfo=EST)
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

    def test_unused_session_without_reset_time(self):
        week = USAGE.split("\n", 1)[1]
        reading = um.parse_claude("Current session: 0% used\r\n" + week, NOW)
        self.assertEqual(reading.get("session"), 0.0)
        self.assertNotIn("session_resets_at", reading)
        self.assertEqual(um.capacity(dict(reading, t=NOW.timestamp()), NOW, False), "")
        for value in ("1% used", "100% used", "0% used (unknown)", "unknown"):
            with self.subTest(value=value):
                partial = um.parse_claude(f"Current session: {value}\n" + week, NOW)
                self.assertIn("missing", um.capacity(dict(partial, t=NOW.timestamp()), NOW, False))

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


class Summary(unittest.TestCase):
    def test_summary_per_provider(self):
        rows = [row(-0.25, 3), row(12.9, 5, session=10.0),
                {"provider": "codex", "t": NOW.timestamp() - 30, "error": "FileNotFoundError: codex"}]
        summary = um.summarize(rows, NOW, False)
        claude, codex = summary["providers"]["claude"], summary["providers"]["codex"]
        self.assertEqual(claude["spent_today"], 2.0)
        self.assertEqual(codex["last_error"], "FileNotFoundError: codex")
        self.assertEqual((claude["available"], claude["why"]), (True, ""))
        self.assertEqual((codex["available"], codex["why"]), (False, "latest reading failed"))
        self.assertNotIn("schedule", json.dumps(summary))

    def test_a_week_past_the_retired_ceiling_leaves_a_provider_available(self):
        # The PC's summary on 19 December 2026: 21% used with the ceiling at 17 said "reached this point's
        # ceiling", which read as no work may start. Assigned work has no budget (Chris, 19 December 2026).
        rows = [row(-0.25, 8.0, session=1.0, session_window=True), row(12.9, 21.0, session=18.0, session_window=True)]
        summary = um.summarize(rows, NOW, False)
        claude = summary["providers"]["claude"]
        self.assertEqual((claude["available"], claude["why"]), (True, ""))
        text = um.report({"providers": {"claude": claude}}, [], NOW)
        self.assertIn("a reviewer may start", text)
        self.assertNotIn("ceiling", text)
        claude = um.summarize(rows, NOW, True)["providers"]["claude"]
        self.assertFalse(claude["available"])
        self.assertIn("no reviewer may start (paused", um.report({"providers": {"claude": claude}}, [], NOW))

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
        text = um.report(um.summarize(rows, NOW, False), [], NOW)
        self.assertIn("99.8% of the week used, resets 2026-12-25", text)
        self.assertIn("a reviewer may start", text)


class ReviewDefects(unittest.TestCase):
    """Defects found by Codex's review of PRs 419 and 420 (19 December 2026)."""

    def test_expired_weekly_reset_is_unavailable(self):
        # A fresh reading whose reset time has passed describes a window that no longer exists.
        self.assertIn("ended window", um.capacity(reading(5.0, -0.5, session=1.0, session_window=True), NOW, False))

    def test_missing_claude_five_hour_reading_is_unavailable(self):
        self.assertIn("5-hour", um.capacity(reading(5.0, 5, session_window=True), NOW, False))
        reading_text = um.parse_claude("Current week (all models): 4% used · resets Dec 25, 9am\n", NOW)
        self.assertTrue(reading_text["session_window"])
        self.assertNotIn("session", reading_text)

    def test_codex_without_a_short_window_says_so(self):
        week_only = um.parse_codex({"rateLimits": {"primary": {"usedPercent": 9, "windowDurationMins": 10080,
                                                               "resetsAt": 2}, "secondary": None}})
        self.assertFalse(week_only["session_window"])
        self.assertEqual(um.capacity(reading(5.0, 5, session_window=False), NOW, False), "")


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


class Reviews(unittest.TestCase):
    def row(self, minutes, event, text, week, **extra):
        t = NOW.timestamp() + minutes * 60
        return {"t": t, "event": event, "text": text,
                "readings": {"claude": {"t": t, "week": week, "resets_at": WEEK_RESET}}, **extra}

    def test_report_lists_the_last_days_reviews_beside_old_history(self):
        # periods.jsonl keeps the retired scheduled periods and task records; the report shows only reviews.
        rows = [self.row(-2000, "review", "pr-400", 9.0, pr=400, provider="codex"),
                self.row(0, "start", "auto-task", 10.0, plan={"claude": 1}),
                self.row(5, "istart", "tooltip-fix", 10.0, request="https://claude.ai/x"),
                self.row(10, "review", "tooltip-fix", 11.0, mode="interactive", task="tooltip-fix", pr=431,
                         provider="claude", fallback="codex: week at 92%", exceptions=["contingency"]),
                self.row(20, "review", "pr-454", 11.0, pr=454, provider="codex", fallback=""),
                self.row(30, "end", "done", 12.0)]
        self.assertEqual([(r["pr"], r["provider"]) for r in um.reviews_since(rows, NOW.timestamp() - 1)],
                         [(431, "claude"), (454, "codex")])
        text = um.report({"providers": {}}, rows, NOW + timedelta(hours=1))
        # The time is the PC's local time, so the test leaves it out.
        self.assertEqual([line.split(" ", 3)[3] for line in text.splitlines()], [
            "PR 431 by claude, fallback: codex: week at 92%, exceptions: contingency.",
            "PR 454 by codex."])

    def test_review_log_rows_keep_their_readings(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "periods.jsonl"
            sample = {"provider": "codex", "t": 5.0, "week": 12.0}
            written = um.append_period(path, "review", "pr-1", NOW, [sample], {"pr": 1, "provider": "codex"})
            self.assertEqual(json.loads(path.read_text()), written)
            self.assertEqual(written["readings"], {"codex": {"t": 5.0, "week": 12.0}})


if __name__ == "__main__":
    unittest.main()
