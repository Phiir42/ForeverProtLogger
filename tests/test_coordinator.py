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
        self.assertFalse(c.status(self.db)["can_start"])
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
        self.assertFalse(c.status(self.db)["can_start"])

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
        self.assertGreater(c.readings(NOW, c.samples())["providers"]["claude"]["closing"], 0)
        self.assertEqual(c.readings(datetime(2026, 12, 18, 7).timestamp(), c.samples())["providers"]["claude"]
                         ["closing"], 0)                                   # before the first checkpoint
        with (self.root / "readings.jsonl").open("a") as f:
            print(c.json.dumps(dict(provider="claude", t=NOW, error="TimeoutExpired")), file=f)
        claude = c.readings(NOW, c.samples())["providers"]["claude"]
        self.assertEqual((claude["allowed"], claude["closing"]), (0, 0))
        self.record("claude", 31, NOW + 1)
        (self.root / "PAUSE").touch()
        claude = c.readings(NOW + 2, c.samples())["providers"]["claude"]
        self.assertEqual((claude["allowed"], claude["closing"]), (0, 0))

    def test_closing_extends_active_work_only_within_its_allowance(self):
        self.prime()
        c.reserve(self.db, "fix", "claude", 0, 1, NOW)
        later = NOW + 4 * 3600                       # the 5 pm checkpoint
        self.record("codex", 31, later)
        self.record("claude", 75, later)             # over the ceiling: no new work, closing still allowed
        with patch.object(c.time, "time", return_value=later):
            out = c.status(self.db)
        self.assertEqual(out["providers"]["claude"]["allowed"], 0)
        self.assertEqual((out["can_start"], out["can_close"]), (False, True))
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
            self.assertFalse(c.status(self.db)["can_close"])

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
        self.record("claude", 96, later + 3)                   # the last 5 points stay untouched
        with self.assertRaises(ValueError):
            c.extend(self.db, "fix", 0, 0.5, later + 4)
        self.record("claude", 80, later + 5, session=85.0, session_window=True)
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
    """tools/review.sh asks review_check before starting a reviewer (Chris, 19 December 2026): capacity for every
    kind of work, the reservation and the checkpoints for autonomous work only, and exceptions scoped to one check,
    one provider and one task."""
    REQUEST = "https://claude.ai/code/project/p?thread=t"

    def pr_431_readings(self, at=NOW):
        # 23:45 on 18 December: Codex at 92%, over every limit; Claude at 6%.
        self.record("codex", 30, at - 14 * 3600)
        self.record("claude", 5, at - 14 * 3600)
        self.record("codex", 92, at - 60)
        self.record("claude", 6, at - 60)

    def after_midnight(self):
        """00:25 the next night, with the service's readings since the 1 pm checkpoint."""
        at = datetime(2026, 12, 19, 0, 25).timestamp()
        for who in ("codex", "claude"):
            self.record(who, 31, at - 3600)
            self.record(who, 31, at - 60)
        return at

    def logged(self, event="review"):
        path = self.root / "periods.jsonl"
        rows = [c.json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [row for row in rows if row["event"] == event]

    def test_codex_over_the_contingency_hands_the_review_to_the_claude_fallback(self):
        self.pr_431_readings()
        c.begin_interactive(self.db, "tooltip-fix", self.REQUEST, NOW)
        provider, why = c.review_check(self.db, "codex", 431, "interactive", "tooltip-fix", True, 1.0, NOW)
        self.assertEqual(provider, "claude")
        self.assertIn("codex", why)
        self.assertIn("contingency", why)
        review, = self.logged()
        self.assertEqual((review["provider"], review["pr"], review["mode"], review["task"]),
                         ("claude", 431, "interactive", "tooltip-fix"))
        self.assertEqual(review["fallback"], why)

    def test_without_a_fallback_the_refusal_names_the_reason_and_logs_nothing(self):
        self.pr_431_readings()
        c.begin_interactive(self.db, "tooltip-fix", self.REQUEST, NOW)
        with self.assertRaisesRegex(ValueError, "contingency"):
            c.review_check(self.db, "codex", 431, "interactive", "tooltip-fix", False, 1.0, NOW)
        self.assertEqual(self.logged(), [])

    def test_the_fallback_must_pass_its_own_checks(self):
        self.pr_431_readings()
        c.begin_interactive(self.db, "tooltip-fix", self.REQUEST, NOW)
        self.record("claude", 6, NOW - 30, session=85.0, session_window=True)
        with self.assertRaisesRegex(ValueError, "5-hour"):
            c.review_check(self.db, "codex", 431, "interactive", "tooltip-fix", True, 1.0, NOW)

    def test_after_midnight_interactive_reviews_run_and_autonomous_ones_wait(self):
        self.prime()
        c.reserve(self.db, "night", "claude", 1, 1, NOW)            # an assignment from the 1 pm checkpoint
        at = self.after_midnight()
        c.begin_interactive(self.db, "duet-fixes", self.REQUEST, at)
        self.assertEqual(c.review_check(self.db, "claude", 421, "interactive", "duet-fixes", False, 1.0, at),
                         ("claude", ""))
        with self.assertRaisesRegex(ValueError, "checkpoint"):
            c.review_check(self.db, "claude", 421, "autonomous", "night", False, 1.0, at)

    def test_autonomous_reviews_need_the_assignment_and_a_reservation_for_the_reviewer(self):
        self.prime()
        c.reserve(self.db, "fix", "claude", 0, 2, NOW)
        with self.assertRaisesRegex(ValueError, "reservation"):
            c.review_check(self.db, "codex", 9, "autonomous", "fix", False, 1.0, NOW)
        with self.assertRaisesRegex(ValueError, "assignment"):
            c.review_check(self.db, "claude", 9, "autonomous", "other", False, 1.0, NOW)
        self.assertEqual(c.review_check(self.db, "codex", 9, "autonomous", "fix", True, 1.0, NOW)[0], "claude")
        with self.assertRaisesRegex(ValueError, "reservation"):
            c.review_check(self.db, "claude", 9, "autonomous", "fix", False, 3.0, NOW)

    def test_interactive_reviews_need_an_open_interactive_task(self):
        self.prime()
        with self.assertRaisesRegex(ValueError, "interactive task"):
            c.review_check(self.db, "codex", 9, "interactive", "missing", False, 1.0, NOW)
        c.begin_interactive(self.db, "fix", self.REQUEST, NOW)
        c.review_check(self.db, "codex", 9, "interactive", "fix", False, 1.0, NOW)
        c.end_interactive(self.db, "fix", "done")
        with self.assertRaisesRegex(ValueError, "interactive task"):
            c.review_check(self.db, "codex", 9, "interactive", "fix", False, 1.0, NOW)
        start, end = self.logged("istart"), self.logged("iend")
        self.assertEqual((start[0]["text"], start[0]["request"]), ("fix", self.REQUEST))
        self.assertNotIn("plan", start[0])
        self.assertEqual((end[0]["text"], end[0]["result"]), ("fix", "done"))

    def test_an_exception_covers_one_check_one_provider_and_one_task(self):
        self.pr_431_readings()
        c.begin_interactive(self.db, "tooltip-fix", self.REQUEST, NOW)
        c.grant(self.db, "contingency", "codex", "tooltip-fix", self.REQUEST, NOW)
        self.assertEqual(c.review_check(self.db, "codex", 431, "interactive", "tooltip-fix", False, 1.0, NOW),
                         ("codex", ""))
        self.assertEqual(self.logged()[-1]["exceptions"], ["contingency"])
        self.assertFalse(c.waivers(self.db, "codex", "other"))
        self.record("codex", 92, NOW - 30, session=85.0, session_window=True)
        with self.assertRaisesRegex(ValueError, "5-hour"):        # the contingency exception waives nothing else
            c.review_check(self.db, "codex", 431, "interactive", "tooltip-fix", False, 1.0, NOW)
        c.end_interactive(self.db, "tooltip-fix", "done")
        self.assertEqual(c.waivers(self.db, "codex", "tooltip-fix"), frozenset())

    def test_exceptions_never_waive_a_pause_or_an_unknown_reading(self):
        self.pr_431_readings()
        c.begin_interactive(self.db, "fix", self.REQUEST, NOW)
        for gate in ("contingency", "session"):
            c.grant(self.db, gate, "codex", "fix", self.REQUEST, NOW)
        (self.root / "PAUSE").touch()
        with self.assertRaisesRegex(ValueError, "paused"):
            c.review_check(self.db, "codex", 9, "interactive", "fix", False, 1.0, NOW)
        (self.root / "PAUSE").unlink()
        with (self.root / "readings.jsonl").open("a") as f:
            print(c.json.dumps(dict(provider="codex", t=NOW - 10, error="TimeoutExpired")), file=f)
        with self.assertRaisesRegex(ValueError, "failed"):
            c.review_check(self.db, "codex", 9, "interactive", "fix", False, 1.0, NOW)

    def test_an_autonomous_exception_lifts_only_its_own_check(self):
        self.prime()
        c.reserve(self.db, "night", "claude", 1, 2, NOW)
        at = self.after_midnight()
        c.grant(self.db, "checkpoint", "claude", "night", self.REQUEST, at)
        self.assertEqual(c.review_check(self.db, "claude", 9, "autonomous", "night", False, 1.0, at)[0], "claude")
        with self.assertRaisesRegex(ValueError, "checkpoint"):
            c.review_check(self.db, "codex", 9, "autonomous", "night", False, 1.0, at)

    def test_grants_need_a_known_check_and_a_link_to_chris_words(self):
        self.prime()
        c.begin_interactive(self.db, "fix", self.REQUEST, NOW)
        for gate, provider, link in (("pause", "codex", self.REQUEST), ("reading", "codex", self.REQUEST),
                                     ("contingency", "gemini", self.REQUEST), ("contingency", "codex", "yes"),
                                     ("contingency", "codex", "")):
            with self.subTest(gate=gate, provider=provider, link=link), self.assertRaises(ValueError):
                c.grant(self.db, gate, provider, "fix", link, NOW)
        with self.assertRaisesRegex(ValueError, "open"):
            c.grant(self.db, "contingency", "codex", "no-such-task", self.REQUEST, NOW)

    def test_only_review_launch_checks_usage(self):
        self.pr_431_readings()
        self.record("claude", 96, NOW - 1, session=95, session_window=True)
        args = c.parser().parse_args(["interactive", "fix", "--request", self.REQUEST])
        c.begin_interactive(self.db, args.key, args.request, NOW)
        self.assertEqual(c.status(self.db)["interactive"], ["fix"])
        with self.assertRaisesRegex(ValueError, "contingency.*5-hour"):
            c.review_check(self.db, "codex", 431, "interactive", "fix", True, 1.0, NOW)
        self.assertFalse(self.logged())
        c.end_interactive(self.db, "fix", "done")
        self.assertEqual(c.status(self.db)["interactive"], [])

    def test_missing_meter_blocks_review_only_and_pause_blocks_registration(self):
        (self.root / "PAUSE").touch()
        with self.assertRaisesRegex(ValueError, "paused"):
            c.begin_interactive(self.db, "fix", self.REQUEST, NOW)
        self.assertFalse(self.logged("istart"))
        (self.root / "PAUSE").unlink()
        c.begin_interactive(self.db, "fix", "codex://threads/01a28fc1-0000-0000-0000-000000000000", NOW)
        with self.assertRaises(ValueError):
            c.review_check(self.db, "codex", 431, "interactive", "fix", True, 1.0, NOW)

    def test_failed_refresh_does_not_reuse_an_old_baseline(self):
        self.prime()
        (self.root / "enabled").touch()
        args = c.parser().parse_args(["interactive", "fix", "--request", self.REQUEST])
        with (patch.object(c, "local_dir", return_value=self.root), patch.object(c, "refresh", side_effect=OSError),
              patch.object(c, "connect", return_value=self.db), patch.object(sys, "stdout", io.StringIO()),
              patch.object(sys, "stderr", io.StringIO())):
            c.main(args)
        self.assertEqual(self.logged("istart")[0]["readings"], {})

    def test_one_open_interactive_assignment_and_unique_keys(self):
        self.prime()
        for link in ("not a link", "codex://threads/bad"):
            with self.assertRaises(ValueError):
                c.begin_interactive(self.db, "fix", link, NOW)
        c.begin_interactive(self.db, "fix", self.REQUEST, NOW)
        with self.assertRaisesRegex(ValueError, "already open"):
            c.begin_interactive(self.db, "other", self.REQUEST, NOW)
        c.end_interactive(self.db, "fix", "done")
        with self.assertRaisesRegex(ValueError, "already used"):
            c.begin_interactive(self.db, "fix", self.REQUEST, NOW)
        c.reserve(self.db, "auto", "claude", 0, 0.5, NOW + 1)
        with self.assertRaisesRegex(ValueError, "already used"):
            c.begin_interactive(self.db, "auto", self.REQUEST, NOW)

    def test_the_command_prints_the_reviewer_and_the_fallback_reason(self):
        (self.root / "enabled").touch()
        self.pr_431_readings()
        c.begin_interactive(self.db, "tooltip-fix", self.REQUEST, NOW)
        out = io.StringIO()
        with (patch.object(c, "local_dir", return_value=self.root), patch.object(c, "refresh"),
              patch.object(c, "connect", return_value=self.db), patch.object(sys, "stdout", out)):
            c.main(c.parser().parse_args(["review-check", "codex", "431", "--interactive", "tooltip-fix",
                                          "--fallback-ok"]))
        provider, reason = out.getvalue().splitlines()
        self.assertEqual(provider, "claude")
        self.assertIn("contingency", reason)
