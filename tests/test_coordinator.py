"""The local budget ledger and work reservation use synthetic account readings and no model calls."""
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
import coordinator_usage as u


NOW = datetime(2026, 12, 18, 13).timestamp()
RESET = int(NOW + 3 * 86400)


def sample(used=35, reset=RESET, short=1):
    return dict(used=used, reset=reset, short=short)


class Meters(unittest.TestCase):
    def test_weekly_can_be_primary_or_secondary(self):
        week = dict(windowDurationMins=10080, usedPercent=91, resetsAt=RESET)
        short = dict(windowDurationMins=300, usedPercent=8, resetsAt=int(NOW+500))
        for a, b in [(week, short), (short, week), (week, None)]:
            limits = dict(primary=a, secondary=b)
            row = u.codex_sample(dict(rateLimitsByLimitId=dict(codex=limits), rateLimits={}), NOW)
            self.assertEqual((row["used"], row["reset"]), (91, RESET))
            self.assertEqual(row["short"], 8 if b else None)

    def test_missing_malformed_and_expired_are_not_zero(self):
        for used in (None, True, -1, 110, float("nan")):
            with self.assertRaises(ValueError):
                u.validate(sample(used), NOW)
        with self.assertRaises(ValueError):
            u.validate(sample(reset=NOW-1), NOW)
        with self.assertRaises(ValueError):
            u.codex_sample({"rateLimits": {}}, NOW)
        with self.assertRaises(ValueError):
            u.claude_sample({"cost": {"total_cost_usd": 1}}, NOW)

    def test_claude_discards_other_fields(self):
        data = dict(rate_limits=dict(seven_day=dict(used_percentage=42.5, resets_at=RESET)),
                    transcript_path="sensitive", session_id="sensitive")
        self.assertEqual(u.claude_sample(data, NOW), sample(42.5, short=None))

    def test_only_account_calls(self):
        requests = []
        def rpc(method, params=None):
            requests.append(method)
            return {"rateLimits": {}}
        u.account_limits(rpc)
        self.assertEqual(requests, ["initialize", "initialized", "account/rateLimits/read"])


class Coordination(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = c.connect(self.root)
        self.addCleanup(self.db.close)

    def record(self, who="codex", used=35, at=NOW, **kw):
        u.record(self.db, who, sample(used, **kw), at)

    def prime(self):
        for who in ("claude", "codex"):
            self.record(who, 33, NOW - 14*3600)
            self.record(who)

    def status(self, who="codex", at=NOW):
        return u.budget(self.db, who, at)

    def test_first_day_stale_and_missing_block_background_work(self):
        self.assertEqual(self.status()["available"], 0)
        self.record()
        self.assertIsNone(self.status()["today"])
        self.assertEqual(self.status()["available"], 0)
        self.assertEqual(self.status(at=NOW+3600)["available"], 0)

    def test_budgets_are_separate_and_cannot_catch_up(self):
        self.prime()
        self.record(used=38)
        self.assertEqual(self.status()["today"], 5)
        self.assertEqual(self.status()["available"], 1)
        self.assertEqual(self.status("claude")["available"], 3)
        self.record(used=40)
        self.assertEqual(self.status()["available"], 0)
        self.record(used=41, at=NOW+8*3600)
        self.assertEqual(self.status(at=NOW+8*3600)["available"], 3)

    def test_resets_and_short_limits(self):
        self.prime()
        self.record(used=1, reset=int(NOW+7*86400))
        self.assertEqual(self.status()["available"], 0)
        self.record("claude", short=100)
        self.assertEqual(self.status("claude")["available"], 0)

    def test_stale_meter_pause_and_missed_checkpoints(self):
        self.prime()
        self.assertEqual(self.status(at=NOW+3600)["available"], 0)
        self.db.execute("INSERT INTO control VALUES('paused')")
        self.db.commit()
        with self.assertRaises(ValueError):
            c.reserve(self.db, "no", "codex", 1, 0, NOW)
        self.assertEqual(c.status(self.db, False)["codex"]["available"], 0)

    def test_limit_block_does_not_change_reported_short_usage(self):
        week = dict(windowDurationMins=10080, usedPercent=30, resetsAt=RESET)
        short = dict(windowDurationMins=300, usedPercent=6)
        response = dict(ordinaryUsageAllowed=False, rateLimits=dict(primary=week, secondary=short))
        with self.assertRaises(ValueError):
            u.codex_sample(response, NOW)

    def test_late_refresh_cannot_refill_a_spent_period(self):
        self.prime()
        c.reserve(self.db, "first", "claude", 0, 1, NOW)
        c.finish(self.db, "first", "done")
        self.assertFalse(c.status(self.db, True)["can_start"])

    def test_weekly_remainder_is_shared_between_remaining_windows(self):
        self.record(used=90, at=NOW-14*3600, reset=int(NOW+2*86400))
        self.record(used=91, reset=int(NOW+2*86400))
        self.assertGreater(self.status()["available"], 0)
        self.assertLessEqual(self.status()["available"], 1)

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
        self.record("claude", 45)
        for a, b in [(0, 0), (0, 1), (1, 1), (4, 0), (-1, 0), (float("nan"), 0)]:
            with self.assertRaises(ValueError):
                c.reserve(self.db, "bad", "codex", a, b, NOW)
        c.reserve(self.db, "ok", "codex", 1, 0, NOW)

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
        with self.db:
            self.db.execute("INSERT INTO control VALUES('paused')")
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
