"""The PC pause and the reviewer availability check, with synthetic account readings and no model calls."""
import io
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import coordinator as c

NOW = datetime(2026, 12, 18, 13).timestamp()


class ReviewLaunch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "enabled").touch()
        for mock in (patch.object(c, "meter_dir", return_value=self.root),
                     patch.object(c, "local_dir", return_value=self.root),
                     patch.object(c, "refresh"),
                     patch.object(c.time, "time", return_value=NOW)):
            mock.start()
            self.addCleanup(mock.stop)

    def record(self, who="codex", used=31, at=NOW, **extra):
        with (self.root / "readings.jsonl").open("a") as f:
            row = dict(provider=who, week=used, t=at, resets_at=NOW + 1.5 * 86400, session_window=False)
            print(c.json.dumps({**row, **extra}), file=f)

    def prime(self):
        for who in ("codex", "claude"):
            self.record(who, 30, NOW - 14 * 3600)
            self.record(who, at=NOW - 1)

    def logged(self, event="review"):
        path = self.root / "periods.jsonl"
        rows = [c.json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [row for row in rows if row["event"] == event]

    def review(self, fallback=False):
        return c.review_check("codex", 447, fallback, NOW)

    def run_main(self, *argv):
        out = io.StringIO()
        with patch.object(sys, "stdout", out):
            c.main(c.parser().parse_args(list(argv)))
        return out.getvalue()

    def test_review_uses_remaining_capacity(self):
        self.record("codex", 99, session=97, session_window=True)
        self.assertEqual(self.review(True), ("codex", ""))
        review, = self.logged()
        self.assertEqual((review["pr"], review["text"], review["provider"]), (447, "pr-447", "codex"))
        self.assertEqual(review["readings"]["codex"]["week"], 99)

    def test_only_available_fallback_may_run(self):
        self.record("codex", 100)
        self.record("claude", 96, NOW - 1, session=95, session_window=True)
        with self.assertRaisesRegex(ValueError, "week"):
            self.review()
        self.assertFalse(self.logged())
        provider, reason = self.review(True)
        self.assertEqual(provider, "claude")
        self.assertIn("codex", reason)
        self.assertEqual(self.logged()[0]["fallback"], reason)
        self.record("claude", 96, session=100, session_window=True)
        with self.assertRaisesRegex(ValueError, "week.*5-hour"):
            self.review(True)
        self.assertEqual(len(self.logged()), 1)

    def test_pause_and_unknown_readings_still_block(self):
        with self.assertRaisesRegex(ValueError, "no reading"):
            self.review(True)
        self.prime()
        (self.root / "PAUSE").touch()
        with self.assertRaisesRegex(ValueError, "paused"):
            self.review(True)
        with self.assertRaisesRegex(ValueError, "paused"):
            self.run_main("review-check", "codex", "447", "--fallback-ok")
        (self.root / "PAUSE").unlink()
        with (self.root / "readings.jsonl").open("a") as f:
            print(c.json.dumps(dict(provider="codex", t=NOW, error="TimeoutExpired")), file=f)
        with self.assertRaisesRegex(ValueError, "failed"):
            self.review()
        self.assertFalse(self.logged())

    def test_pause_and_resume_set_the_pc_pause_file(self):
        self.assertEqual(c.json.loads(self.run_main("pause")), {"paused": True})
        self.assertTrue((self.root / "PAUSE").exists())
        self.assertEqual(c.json.loads(self.run_main("resume")), {"paused": False})
        self.assertFalse((self.root / "PAUSE").exists())

    def test_only_the_designated_pc_runs_commands(self):
        (self.root / "enabled").unlink()
        with self.assertRaisesRegex(ValueError, "designated PC"):
            self.run_main("status")

    def test_the_command_prints_the_reviewer_and_the_fallback_reason(self):
        self.record("codex", 100)
        self.record("claude", 1)
        provider, reason = self.run_main("review-check", "codex", "431", "--fallback-ok").splitlines()
        self.assertEqual(provider, "claude")
        self.assertIn("week", reason)
        self.assertEqual(self.logged()[0]["text"], "pr-431")

    def test_status_reports_availability_without_a_schedule(self):
        # Chris, 19 December 2026: no usage budget governs assigned work. A week past the retired pacing ceiling
        # (75% with 36 h left) leaves both providers available, and status says nothing of the schedule.
        for who in ("codex", "claude"):
            self.record(who, 70, NOW - 14 * 3600)
            self.record(who, 75)
        out = c.json.loads(self.run_main("status"))
        for who in ("claude", "codex"):
            info = out["providers"][who]
            self.assertEqual((info["available"], info["why"], info["week_used"]), (True, "", 75), who)
        self.assertNotIn("schedule", c.json.dumps(out))
        self.assertNotIn("ceiling", c.json.dumps(out))

    def test_status_marks_a_failed_or_paused_reading_unavailable(self):
        self.record("claude", 10)
        with (self.root / "readings.jsonl").open("a") as f:
            print(c.json.dumps(dict(provider="codex", t=NOW, error="TimeoutExpired: private detail")), file=f)
        providers = c.status()["providers"]
        self.assertEqual((providers["codex"]["available"], providers["codex"]["why"]),
                         (False, "latest reading failed"))
        self.assertNotIn("private detail", c.json.dumps(providers))
        self.assertTrue(providers["claude"]["available"])
        (self.root / "PAUSE").touch()
        self.assertIn("paused", c.status()["providers"]["claude"]["why"])

    def test_a_stated_fallback_reason_is_logged_and_checks_only_the_named_reviewer(self):
        # Codex's review of PR 432: review.sh --fallback "<reason>" must reach the launch log.
        self.record("claude", 1)
        self.record("codex", 1)
        self.assertEqual(self.run_main("review-check", "claude", "431", "--fallback=-Codex is down").splitlines(),
                         ["claude", "-Codex is down"])
        self.assertEqual(self.logged()[0]["fallback"], "-Codex is down")
        self.record("claude", 100)
        with self.assertRaisesRegex(ValueError, "claude: week"):
            c.review_check("claude", 431, False, NOW, reason="Codex is down")
        self.assertEqual(len(self.logged()), 1)
        with self.assertRaises(SystemExit), patch.object(sys, "stderr", io.StringIO()):
            c.parser().parse_args(["review-check", "claude", "431", "--fallback-ok", "--fallback=x"])

    def test_retired_scheduling_commands_are_gone_and_history_is_left_alone(self):
        history = self.root / "state.sqlite"
        history.write_bytes(b"retired task ledger")
        (self.root / "periods.jsonl").write_text('{"t": 1, "event": "start", "text": "old period"}\n')
        for argv in (["delegate", "x"], ["claim", "x"], ["extend", "x"], ["checkpoint", "open"],
                     ["finish", "x", "done"], ["interactive", "x", "--request", "https://e.org"],
                     ["interactive-finish", "x", "done"], ["review-check", "codex", "1", "--interactive", "x"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit), patch.object(sys, "stderr", io.StringIO()):
                c.parser().parse_args(argv)
        self.prime()
        self.run_main("status")
        self.review()
        self.assertEqual(history.read_bytes(), b"retired task ledger")
        self.assertEqual(self.logged("start")[0]["text"], "old period")


if __name__ == "__main__":
    unittest.main()
