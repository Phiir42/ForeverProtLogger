"""The local budget ledger and work reservation use synthetic account readings and no model calls."""
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import coordinator as c
import usage_meter as u

NOW = datetime(2026, 12, 18, 13).timestamp()


class Coordinator(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = c.connect(self.root)
        self.addCleanup(self.db.close)
        for mock in (patch.object(c, "meter_dir", return_value=self.root),
                     patch.object(c.time, "time", return_value=NOW)):
            mock.start()
            self.addCleanup(mock.stop)

    def record(self, who="codex", used=31, at=NOW, **extra):
        with (self.root / "readings.jsonl").open("a") as f:
            # 36 h before the reset, so the synthetic weeks sit under the pacing ceiling (usage_meter.pace).
            row = dict(provider=who, week=used, t=at, resets_at=NOW+1.5*86400, session_window=False)
            print(c.json.dumps({**row, **extra}), file=f)

    def prime(self):
        for who in ("codex", "claude"):
            self.record(who, 30, NOW-14*3600)
            self.record(who, at=NOW-1)

    def test_scheduled_windows_include_the_first_eight_minutes(self):
        for hour in (9, 13, 17, 21):
            start = datetime(2026, 12, 18, hour-1, 52)
            self.assertEqual(c.period(start.timestamp()), f"2026-12-18-{hour}")
            self.assertNotEqual(c.period(start.timestamp()-60), c.period(start.timestamp()))
            self.assertEqual(c.period(start.timestamp()), c.period(start.timestamp()+480))

    def test_account_block_stops_dispatch_even_with_weekly_room(self):
        result = dict(ordinaryUsageAllowed=False,
                      rateLimits=dict(primary=dict(windowDurationMins=10080, usedPercent=33)))
        with self.assertRaises(ValueError):
            u.parse_codex(result)

    def test_claim_and_finish_feed_one_shared_period_report(self):
        self.prime()
        c.reserve(self.db, "reports", "claude", 0.5, 1, NOW)
        self.record("claude", 32)
        c.finish(self.db, "reports", "done")
        rows = [c.json.loads(line) for line in (self.root / "periods.jsonl").read_text().splitlines()]
        self.assertEqual([row["event"] for row in rows], ["start", "end"])
        report, = u.periods_today(rows, datetime.fromtimestamp(NOW))
        self.assertEqual(report["planned"], {"claude": 1, "codex": 0.5})
        self.assertEqual(report["measured"], {"claude": 1, "codex": 0})

    def test_first_day_does_not_launch_a_model(self):
        (self.root / "enabled").touch()
        self.record()
        self.record("claude")
        self.assertFalse(c.status(self.db)["schedule"]["can_start"])
        with (patch.object(c, "local_dir", return_value=self.root), patch.object(c, "refresh") as refresh,
              patch.object(c, "worker") as worker, patch.object(sys, "stdin", io.StringIO("work"))):
            with self.assertRaisesRegex(ValueError, "budget"):
                c.main(c.parser().parse_args(["delegate", "first", "--codex", "1"]))
            refresh.assert_called_once()
            worker.assert_not_called()
            self.assertIsNone(c.active(self.db))

    def test_shared_pause_and_last_failure_block_dispatch(self):
        self.prime()
        pause = self.root / "PAUSE"
        pause.touch()
        with self.assertRaises(ValueError):
            c.reserve(self.db, "no", "codex", 1, 0, NOW)
        pause.unlink()
        with (self.root / "readings.jsonl").open("a") as f:
            print(c.json.dumps(dict(provider="codex", t=NOW, error="private")), file=f)
        with self.assertRaises(ValueError):
            c.reserve(self.db, "no", "codex", 1, 0, NOW)
        self.assertNotIn("private", str(c.status(self.db)))

    def test_late_refresh_cannot_refill_a_spent_period(self):
        self.prime()
        c.reserve(self.db, "first", "claude", 0, 1, NOW)
        c.finish(self.db, "first", "done")
        self.assertFalse(c.status(self.db)["schedule"]["can_start"])

    def test_same_task_cannot_be_taken_by_another_worker_or_repeated(self):
        self.prime()
        other = c.connect(self.root)
        self.addCleanup(other.close)
        c.reserve(self.db, "gear-9", "claude", 1, 1, NOW)
        with self.assertRaises(ValueError):
            c.reserve(other, "gear-9", "codex", 1, 1, NOW)
        with self.assertRaises(ValueError):
            c.reserve(other, "unrelated", "codex", 1, 1, NOW)
        c.finish(self.db, "gear-9", "done")
        with self.assertRaises(ValueError):
            c.reserve(other, "another", "codex", 1, 1, NOW)
        later = NOW+4*3600
        self.record(at=later)
        with self.assertRaises(ValueError):
            c.reserve(other, "gear-9", "codex", 1, 0, later)
        c.reserve(other, "another", "codex", 1, 0, later)

    def test_blocked_provider_cannot_be_charged_and_neither_can_an_empty_estimate(self):
        self.prime()
        self.record("claude", 75)   # above the ceiling of about 72 points 36 h before the reset
        for a, b in [(0, 0), (0, 1), (1, 1), (4.5, 0), (-1, 0), (float("nan"), 0)]:
            with self.assertRaises(ValueError):
                c.reserve(self.db, "bad", "codex", a, b, NOW)
        c.reserve(self.db, "ok", "codex", 1, 0, NOW)

    def test_invalid_readings_and_pause_zero_the_closing_allowance(self):
        self.prime()
        self.assertGreater(c.readings(NOW, c.samples())["providers"]["claude"]["schedule"]["closing"], 0)
        self.assertEqual(c.readings(datetime(2026, 12, 18, 7).timestamp(), c.samples())["providers"]["claude"]
                         ["schedule"]["closing"], 0)                                   # before the first checkpoint
        with (self.root / "readings.jsonl").open("a") as f:
            print(c.json.dumps(dict(provider="claude", t=NOW, error="TimeoutExpired")), file=f)
        claude = c.readings(NOW, c.samples())["providers"]["claude"]["schedule"]
        self.assertEqual((claude["allowed"], claude["closing"]), (0, 0))
        self.record("claude", 31, NOW + 1)
        (self.root / "PAUSE").touch()
        claude = c.readings(NOW + 2, c.samples())["providers"]["claude"]["schedule"]
        self.assertEqual((claude["allowed"], claude["closing"]), (0, 0))

    def test_closing_extends_active_work_only_within_its_allowance(self):
        self.prime()
        c.reserve(self.db, "fix", "claude", 0, 1, NOW)
        later = NOW + 4 * 3600                       # the 5 pm checkpoint
        self.record("codex", 31, later)
        self.record("claude", 75, later)             # over the ceiling: no new work, closing still allowed
        with patch.object(c.time, "time", return_value=later):
            out = c.status(self.db)
        self.assertEqual(out["providers"]["claude"]["schedule"]["allowed"], 0)
        self.assertEqual((out["schedule"]["can_start"], out["schedule"]["can_close"]), (False, True))
        for codex, claude in ((0, 1.5), (0, 0), (-1, 1)):
            with self.assertRaises(ValueError):
                c.extend(self.db, "fix", codex, claude, later)
        with self.assertRaises(ValueError):
            c.extend(self.db, "other", 0, 1, later)
        c.extend(self.db, "fix", 0, 1, later)
        with self.assertRaises(ValueError):
            c.extend(self.db, "fix", 0, 0.5, later)            # one closing step per checkpoint
        c.finish(self.db, "fix", "done")
        with self.assertRaises(ValueError):
            c.reserve(self.db, "new", "claude", 0, 1, later)   # the checkpoint went to closing work
        with patch.object(c.time, "time", return_value=later):
            self.assertFalse(c.status(self.db)["schedule"]["can_close"])

    def test_closing_never_overrides_pause_failed_readings_or_the_last_points(self):
        self.prime()
        c.reserve(self.db, "fix", "claude", 0, 1, NOW)
        later = NOW + 4 * 3600
        self.record("codex", 31, later)
        self.record("claude", 75, later)
        (self.root / "PAUSE").touch()
        with self.assertRaises(ValueError):
            c.extend(self.db, "fix", 0, 1, later)
        (self.root / "PAUSE").unlink()
        with (self.root / "readings.jsonl").open("a") as f:
            print(c.json.dumps(dict(provider="claude", t=later + 1, error="TimeoutExpired")), file=f)
        with self.assertRaises(ValueError):
            c.extend(self.db, "fix", 0, 1, later + 2)
        self.record("claude", 100, later + 3)
        with self.assertRaises(ValueError):
            c.extend(self.db, "fix", 0, 0.5, later + 4)
        self.record("claude", 80, later + 5, session=100.0, session_window=True)
        with self.assertRaises(ValueError):
            c.extend(self.db, "fix", 0, 0.5, later + 6)        # 5-hour window past its limit

    def test_checkpoint_rows_bracket_a_scheduled_run(self):
        (self.root / "enabled").touch()
        self.prime()
        with patch.object(c, "local_dir", return_value=self.root), patch.object(c, "refresh") as refresh:
            c.main(c.parser().parse_args(["checkpoint", "open"]))
            c.main(c.parser().parse_args(["checkpoint", "close", "--work-left"]))
            self.assertEqual(refresh.call_count, 2)
        rows = [c.json.loads(line) for line in (self.root / "periods.jsonl").read_text().splitlines()]
        self.assertEqual([(r["event"], r["text"]) for r in rows], [("open", ""), ("close", "work-left")])
        self.assertEqual(set(rows[0]["readings"]), {"claude", "codex"})

    def test_reserved_windows_devices_cannot_be_report_names(self):
        self.prime()
        for key in ("con", "nul", "lpt1", "com9", "prn", "aux"):
            with self.assertRaises(ValueError):
                c.reserve(self.db, key, "codex", 1, 0, NOW)

    def test_invalid_keys_and_running_jobs(self):
        self.prime()
        for key in ("../x", "-arg", "two words", "a/b", "Mixed", "."):
            with self.assertRaises(ValueError):
                c.reserve(self.db, key, "codex", 1, 0, NOW)
        c.reserve(self.db, "probe", "codex", 1, 0, NOW)
        with self.assertRaises(ValueError):
            c.finish(self.db, "probe", "done")

    def test_worker_in_isolated_checkout_and_private_result(self):
        self.prime()
        c.reserve(self.db, "probe", "codex", 1, 0, NOW)
        calls = []
        def run(args, **kwargs):
            calls.append((args, kwargs))
            if "exec" in args:
                self.assertNotIn("synthetic assignment", args)
                self.assertIn("synthetic assignment", kwargs["input"])
                self.assertIn("workspace-write", args)
                self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", args)
                Path(args[args.index("--output-last-message")+1]).write_text("ok")
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
        with patch.object(c, "run", run), patch.object(c, "executable", return_value="codex"):
            c.worker(self.db, self.root, "probe", "synthetic assignment")
        self.assertEqual(c.active(self.db)["state"], "ready")
        self.assertTrue(any("worktree" in argv and "add" in argv for argv, _ in calls))
        self.assertEqual((self.root/"probe.txt").read_text(), "ok")
        c.finish(self.db, "probe", "done")

    @unittest.skipUnless(shutil.which("git"), "Git required")
    def test_real_worktree_with_stubbed_model_only(self):
        origin, local = self.root / "origin", self.root / "local"
        checkout = self.root / "checked-out"
        def git(*args):
            subprocess.run(["git", *map(str, args)], check=True, capture_output=True)
        git("init", "-b", "master", origin)
        (origin / "fixture").write_text("before")
        git("-C", origin, "add", "fixture")
        git("-C", origin, "-c", "user.name=Test", "-c", "user.email=test@example.org",
            "-c", "commit.gpgsign=false", "commit", "-m", "fixture")
        git("clone", origin, local)
        self.prime()
        c.reserve(self.db, "fixture", "codex", 1, 0, NOW)

        def dispatch(argv, **kwargs):
            if argv[0] == "git":
                return subprocess.run(argv, **kwargs)
            self.assertEqual(kwargs["cwd"], checkout)
            self.assertEqual((checkout / "fixture").read_text(), "before")
            (checkout / "fixture").write_text("after")
            Path(argv[argv.index("--output-last-message")+1]).write_text("ready")

        with (patch.object(c, "ROOT", local), patch.object(c, "worktree", return_value=checkout),
              patch.object(c, "executable", return_value="stub"), patch.object(c, "run", dispatch)):
            c.worker(self.db, self.root, "fixture", "edit fixture")
            common = c.local_dir()
            with patch.object(c, "ROOT", checkout):
                self.assertEqual(c.local_dir(), common)
        self.assertEqual((local / "fixture").read_text(), "before")
        self.assertEqual((checkout / "fixture").read_text(), "after")
        self.assertEqual(c.active(self.db)["state"], "ready")

    def test_other_clone_cannot_dispatch_a_second_worker(self):
        with patch.object(c, "local_dir", return_value=self.root), patch.object(c, "refresh") as refresh:
            with self.assertRaisesRegex(ValueError, "designated PC"):
                c.main(c.parser().parse_args(["claim", "duplicate", "--claude", "1"]))
            refresh.assert_not_called()

    def test_worker_cannot_start_from_a_paused_queue(self):
        self.prime()
        c.reserve(self.db, "probe", "codex", 1, 0, NOW)
        (self.root / "PAUSE").touch()
        with patch.object(c, "run") as invoke:
            with self.assertRaisesRegex(ValueError, "Paused"):
                c.worker(self.db, self.root, "probe", "work")
            invoke.assert_not_called()
        self.assertEqual(c.active(self.db)["state"], "failed")

    def test_failure_remains_visible_and_blocks_duplicate(self):
        self.prime()
        c.reserve(self.db, "probe", "codex", 1, 0, NOW)
        with patch.object(c, "run", side_effect=OSError("failed")):
            with self.assertRaises(OSError):
                c.worker(self.db, self.root, "probe", "work")
        self.assertEqual(c.active(self.db)["state"], "failed")
        with self.assertRaises(ValueError):
            c.reserve(self.db, "probe", "codex", 1, 0, NOW)


class ReviewLaunch(Coordinator):
    REQUEST = "https://claude.ai/code/project/p?thread=t"

    def logged(self, event="review"):
        path = self.root / "periods.jsonl"
        rows = [c.json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [row for row in rows if row["event"] == event]

    def review(self, fallback=False, key="pr-447"):
        return c.review_check("codex", 447, key, fallback, NOW)

    def test_review_without_registration_uses_remaining_capacity(self):
        self.record("codex", 99, session=97, session_window=True)
        self.assertEqual(self.review(True), ("codex", ""))
        self.assertEqual(c.open_interactive(self.db), [])
        review, = self.logged()
        self.assertEqual((review["pr"], review["task"], review["provider"]), (447, "pr-447", "codex"))

    def test_existing_assignment_and_history_survive_an_unrelated_review(self):
        self.prime()
        c.begin_interactive(self.db, "fix", self.REQUEST, NOW)
        self.db.execute("INSERT INTO exceptions VALUES('contingency','codex','fix',?,'then',NULL)", (self.REQUEST,))
        self.assertEqual(self.review(), ("codex", ""))
        self.assertEqual(c.status(self.db)["interactive"], ["fix"])
        self.record("codex", 100)
        with self.assertRaisesRegex(ValueError, "week"):
            self.review(key="fix")
        c.end_interactive(self.db, "fix", "done")
        self.assertTrue(self.db.execute("SELECT closed FROM exceptions").fetchone()[0])
        self.assertEqual(c.open_interactive(self.db), [])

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
            c.begin_interactive(self.db, "fix", self.REQUEST, NOW)
        (self.root / "PAUSE").unlink()
        with (self.root / "readings.jsonl").open("a") as f:
            print(c.json.dumps(dict(provider="codex", t=NOW, error="TimeoutExpired")), file=f)
        with self.assertRaisesRegex(ValueError, "failed"):
            self.review()
        self.assertFalse(self.logged())

    def test_failed_refresh_does_not_reuse_an_old_baseline(self):
        self.prime()
        (self.root / "enabled").touch()
        args = c.parser().parse_args(["interactive", "fix", "--request", self.REQUEST])
        with (patch.object(c, "local_dir", return_value=self.root), patch.object(c, "refresh", side_effect=OSError),
              patch.object(c, "connect", return_value=self.db), patch.object(sys, "stdout", io.StringIO()),
              patch.object(sys, "stderr", io.StringIO())):
            c.main(args)
        self.assertEqual(self.logged("istart")[0]["readings"], {})

    def test_independent_optional_records_have_unique_keys(self):
        self.prime()
        for link in ("not a link", "codex://threads/bad"):
            with self.assertRaises(ValueError):
                c.begin_interactive(self.db, "fix", link, NOW)
        c.begin_interactive(self.db, "fix", self.REQUEST, NOW)
        c.begin_interactive(self.db, "other", self.REQUEST, NOW)
        c.end_interactive(self.db, "fix", "done")
        self.assertEqual(c.open_interactive(self.db), ["other"])
        with self.assertRaisesRegex(ValueError, "already used"):
            c.begin_interactive(self.db, "fix", self.REQUEST, NOW)
        c.reserve(self.db, "auto", "claude", 0, 0.5, NOW + 1)
        with self.assertRaisesRegex(ValueError, "already used"):
            c.begin_interactive(self.db, "auto", self.REQUEST, NOW)

    def test_the_command_prints_the_reviewer_and_the_fallback_reason(self):
        (self.root / "enabled").touch()
        self.record("codex", 100)
        self.record("claude", 1)
        out = io.StringIO()
        with (patch.object(c, "local_dir", return_value=self.root), patch.object(c, "refresh"),
              patch.object(c, "connect", return_value=self.db), patch.object(sys, "stdout", out)):
            c.main(c.parser().parse_args(["review-check", "codex", "431",
                                          "--fallback-ok"]))
        provider, reason = out.getvalue().splitlines()
        self.assertEqual(provider, "claude")
        self.assertIn("week", reason)
        self.assertEqual(self.logged()[0]["task"], "pr-431")

    def test_status_reports_availability_not_the_disabled_schedule(self):
        # Chris, 19 December 2026: no usage budget governs assigned work. A week past the old pacing ceiling
        # (75% with 36 h left) leaves both providers available; only the scheduled section shows the ceiling.
        for who in ("codex", "claude"):
            self.record(who, 70, NOW - 14 * 3600)
            self.record(who, 75)
        out = c.status(self.db)
        for who in ("claude", "codex"):
            info = out["providers"][who]
            self.assertEqual((info["available"], info["why"]), (True, ""), who)
            self.assertEqual(info["schedule"]["allowed"], 0)
            self.assertIn("ceiling", info["schedule"]["why"])
        self.assertNotIn("can_start", out)
        self.assertNotIn("can_close", out)
        self.assertNotIn("ceiling", c.json.dumps({k: v for k, v in out.items() if k != "providers"}))

    def test_status_marks_a_failed_or_paused_reading_unavailable(self):
        self.record("claude", 10)
        with (self.root / "readings.jsonl").open("a") as f:
            print(c.json.dumps(dict(provider="codex", t=NOW, error="TimeoutExpired")), file=f)
        providers = c.status(self.db)["providers"]
        self.assertEqual((providers["codex"]["available"], providers["codex"]["why"]),
                         (False, "latest reading failed"))
        self.assertTrue(providers["claude"]["available"])
        (self.root / "PAUSE").touch()
        self.assertIn("paused", c.status(self.db)["providers"]["claude"]["why"])

    def test_a_stated_fallback_reason_is_logged_and_checks_only_the_named_reviewer(self):
        # Codex's review of PR 432: review.sh --fallback "<reason>" must reach the launch log.
        (self.root / "enabled").touch()
        self.record("claude", 1)
        self.record("codex", 1)
        out = io.StringIO()
        with (patch.object(c, "local_dir", return_value=self.root), patch.object(c, "refresh"),
              patch.object(c, "connect", return_value=self.db), patch.object(sys, "stdout", out)):
            c.main(c.parser().parse_args(["review-check", "claude", "431", "--fallback=-Codex is down"]))
        self.assertEqual(out.getvalue().splitlines(), ["claude", "-Codex is down"])
        self.assertEqual(self.logged()[0]["fallback"], "-Codex is down")
        self.record("claude", 100)
        with self.assertRaisesRegex(ValueError, "claude: week"):
            c.review_check("claude", 431, "pr-431", False, NOW, reason="Codex is down")
        self.assertEqual(len(self.logged()), 1)
        with self.assertRaises(SystemExit), patch.object(sys, "stderr", io.StringIO()):
            c.parser().parse_args(["review-check", "claude", "431", "--fallback-ok", "--fallback=x"])
