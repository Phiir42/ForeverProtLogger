"""Exercise the review launcher with a local Git remote and stand-ins for both reviewers and GitHub."""
from datetime import datetime
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import sys
import unittest
from unittest.mock import Mock, patch

SH = r"C:\Program Files\Git\bin\sh.exe" if os.name == "nt" else shutil.which("sh")
SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "review.sh"


with patch.object(sys, "path", [str(SCRIPT.parents[1] / ".github"), *sys.path]):
    import windows_tests as checks


class ReviewChecks(unittest.TestCase):
    def test_either_process_can_fail_the_job(self):
        runner = Mock()
        for status, passed in ((0, True), (0, False), (1, True), (1, False)):
            with self.subTest(status=status, passed=passed), patch.object(subprocess, "Popen") as popen:
                child = popen.return_value.__enter__.return_value
                child.wait.return_value = status
                runner.run.return_value.wasSuccessful.return_value = passed
                self.assertEqual(checks.parallel(unittest.TestSuite(), runner), bool(status) or not passed)
                child.wait.assert_called_once()

    def test_partition_keeps_every_other_test_and_detects_missing_classes(self):
        def case(name):
            test = unittest.FunctionTestCase(lambda: None)
            test.id = lambda: name + ".test_example"
            return test

        other = case("test_fpl_service.UpdateOther")
        git = [case(name) for name in checks.GIT_CLASSES]
        suite = unittest.TestSuite([unittest.TestSuite(git), other])
        remaining, external = checks.sandbox_suite(suite)
        self.assertEqual(list(remaining), [other])
        self.assertEqual(external, [test.id() for test in git])
        with self.assertRaises(ValueError):
            checks.sandbox_suite(unittest.TestSuite([git[0], other]))


@unittest.skipUnless(SH and Path(SH).exists() and shutil.which("git"), "requires Git and sh")
class ReviewScript(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.home = root / "Test User"
        self.home.mkdir()
        self.repo = root / "checkout"
        self.repo.mkdir()
        self.wt = self.home / "CharacterExport-files" / "Reviews" / "pr-17"
        self.report = self.repo / "inputs" / "review" / "pr-17.md"
        self.env = dict(os.environ, HOME=self.home.as_posix(), PATH=str(root) + os.pathsep + os.environ["PATH"])
        self.git("init", "-q", "-b", "master")
        self.git("config", "core.autocrlf", "false")
        (self.repo / "tools").mkdir()
        shutil.copyfile(SCRIPT, self.repo / "tools" / "review.sh")
        # Test reviewer selection without contacting the real providers.
        (self.repo / "tools" / "coordinator.py").write_text(
            "import os, sys\n"
            "from pathlib import Path\n"
            "Path(os.environ['HOME'], 'check-args').write_text(' '.join(sys.argv[1:]))\n"
            "check, agent = os.environ.get('CHECK', 'allow'), sys.argv[2]\n"
            "other = 'claude' if agent == 'codex' else 'codex'\n"
            "if check == 'refuse':\n"
            "    sys.exit('No reviewer may start. codex: week at 100%')\n"
            "print(other if check == 'fallback' and '--fallback-ok' in sys.argv else agent)\n"
            "print('codex: week at 100% has no room' if check == 'fallback' else '')\n", encoding="utf-8")
        self.git("add", "tools/review.sh", "tools/coordinator.py")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "base")
        self.git("remote", "add", "origin", self.repo.as_posix())
        self.git("update-ref", "refs/pull/17/head", "HEAD")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "--allow-empty", "-qm", "new")
        for name, body in {
            "claude": 'printf %s "$2" > "$HOME/prompt"; '
                      'echo DONE "$(git rev-parse HEAD)"; case "$MODE" in fail) exit 1;; '
                      'edit) touch new-file;; stop) kill -TERM "$PPID";; '
                      'commit) git -c user.name=Test -c user.email=t@ex.org commit -q --allow-empty -m local;; esac',
            "codex": 'while [ "$1" != "-o" ]; do shift; done; cat > "$HOME/prompt"; echo DONE > "$2"',
            "gh": 'test "$1" != pr || { test "$MODE" != offline && cp "$7" "$HOME/posted.md"; }',
        }.items():
            path = root / name
            path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8", newline="\n")
            path.chmod(0o755)

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, env=self.env, text=True).strip()

    def launch(self, agent="claude", mode="", extra=None, check="allow"):
        extra = () if extra is None or agent == "--cleanup" else extra
        return subprocess.run([SH, "tools/review.sh", agent, "17", *extra], cwd=self.repo,
                              env=dict(self.env, MODE=mode, CHECK=check), text=True, capture_output=True,
                              timeout=30)

    def check_args(self):
        path = self.home / "check-args"
        return path.read_text() if path.exists() else None

    def assert_nothing_started(self):
        self.assertFalse(self.wt.exists())
        self.assertFalse((self.home / "posted.md").exists())
        self.assertFalse(self.report.exists())

    def test_pr_number_identifies_an_unregistered_review(self):
        result = self.launch("codex", extra=())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.check_args(), "review-check codex 17 --fallback-ok")
        prompt = (self.home / "prompt").read_text()
        self.assertIn(".github/windows_tests.py --sandbox", prompt)
        # Reviews run beside the live installation, so no test gets normal rights (Chris, 23 December 2026).
        self.assertIn("never ask to run one outside it", prompt)
        self.assertNotIn("approval", prompt)
        self.assertIn("changed behaviour", prompt)
        self.assertIn("suggestions do not block", prompt)
        for instruction in ("cover the whole list", "try the same\ncause", "every unexpected test or probe",
                            "earliest revision the\nevidence supports",
                            "do not work around it", "report BLOCKED with your findings"):
            self.assertIn(instruction, prompt)

    def test_the_reviewer_without_a_sandbox_runs_tests_through_the_protection(self):
        self.assertEqual(self.launch("claude").returncode, 0)
        prompt = (self.home / "prompt").read_text()
        self.assertIn("tools/protected_run.py", prompt)
        self.assertNotIn("--sandbox", prompt)

    def test_invalid_and_retired_options_are_rejected(self):
        for extra in (("--autonomous", "a"), ("--interactive", "a"), ("--fallback", "x", "--no-fallback")):
            with self.subTest(extra=extra):
                self.assertEqual(self.launch("codex", extra=extra).returncode, 2)
                self.assert_nothing_started()
                self.assertIsNone(self.check_args())

    def test_a_refused_check_starts_nothing(self):
        result = self.launch("codex", check="refuse")
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("week at 100%", result.stderr)
        self.assert_nothing_started()
        self.assertEqual(self.git("worktree", "list", "--porcelain").count("worktree "), 1)

    def test_the_check_hands_an_unaffordable_review_to_the_fallback(self):
        result = self.launch("codex", check="fallback")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.check_args(), "review-check codex 17 --fallback-ok")
        first = self.first_posted_line()
        self.assertIn("Claude Code CLI", first)
        self.assertIn("reason: the preferred reviewer may not start (codex: week at 100% has no room)", first)

    def test_no_fallback_and_a_given_fallback_ask_only_about_the_named_reviewer(self):
        self.assertEqual(self.launch("codex", extra=("--no-fallback",), check="fallback").returncode, 0)
        self.assertEqual(self.check_args(), "review-check codex 17")
        self.assertIn("Codex CLI", self.first_posted_line())
        self.launch("claude", extra=("--fallback", "Codex is down"))
        # The stated reason goes to the check so the launch log records it (Codex's review of PR 432). The = form
        # keeps a reason that starts with a dash from being read as an option.
        self.assertEqual(self.check_args(), "review-check claude 17 --fallback=Codex is down")

    def first_posted_line(self):
        return (self.home / "posted.md").read_text().splitlines()[0]

    def test_a_fallback_review_names_its_model_and_reason(self):
        # Chris, 19 December 2026: a same-provider reviewer may stand in when the other provider is unavailable; the
        # posted report records the reviewer's model and the reason.
        result = self.launch("claude", extra=("--fallback", "Codex unavailable"))
        self.assertEqual(result.returncode, 0, result.stderr)
        first = self.first_posted_line()
        self.assertIn("Claude Code CLI (claude-opus-5-6, medium effort)", first)
        self.assertIn("fallback reviewer from the author's provider (reason: Codex unavailable)",
                      first)
        self.assertTrue(first.startswith("Independent review of"), "earlier reviews are found by this prefix")
        self.assertFalse(self.wt.exists())

    def test_the_posted_report_says_when_the_review_ran(self):
        for agent, extra in (("codex", ()), ("claude", ("--fallback", "Codex unavailable"))):
            with self.subTest(agent=agent):
                self.assertEqual(self.launch(agent, extra=extra).returncode, 0)
                first = self.first_posted_line()
                self.assertTrue(first.startswith("Independent review of"), "earlier reviews are found by this prefix")
                times = re.search(r"Ran from (\S+ \S+) to (\S+ \S+) UTC\.$", first)
                self.assertIsNotNone(times, first)
                started, finished = (datetime.strptime(t, "%Y-%m-%d %H:%M") for t in times.groups())
                self.assertLessEqual(started, finished)

    def test_a_normal_review_is_not_marked_as_a_fallback(self):
        self.assertEqual(self.launch("codex").returncode, 0)
        self.assertNotIn("fallback", self.first_posted_line())

    def test_a_fallback_without_a_reason_or_a_stray_argument_is_refused(self):
        for extra in (("--fallback",), ("--fallback", "  "), ("--fallback", "x", "y"), ("--other", "x"), ("x",)):
            with self.subTest(extra=extra):
                result = self.launch("claude", extra=extra)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertFalse(self.wt.exists())
                self.assertFalse((self.home / "posted.md").exists())

    def test_success_keeps_report_and_removes_only_the_review_checkout(self):
        for agent in ("claude", "codex"):
            result = self.launch(agent)
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = "DONE " + self.git("rev-parse", "refs/pull/17/head") if agent == "claude" else "DONE"
            self.assertEqual(self.report.read_text().strip(), expected)
            self.assertEqual(self.git("worktree", "list", "--porcelain").count("worktree "), 1)
            self.assertFalse(self.wt.exists())
        self.assertFalse(self.git("branch", "--list", "review-pr-17"))

    def test_failed_review_post_or_termination_cleans_up(self):
        for mode in ("fail", "offline", "stop"):
            with self.subTest(mode=mode):
                result = self.launch(mode=mode)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.git("worktree", "list", "--porcelain").count("worktree "), 1)
                self.assertFalse(self.wt.exists())
                if mode == "fail":
                    self.assertTrue(self.report.with_suffix(".md.failed").exists())
                if mode == "offline":
                    self.assertTrue(self.report.with_suffix(".md.post").exists())

    def test_keep_a_new_detached_commit(self):
        result = self.launch(mode="commit")
        self.assertTrue(self.wt.exists(), result.stderr)
        self.assertEqual(self.git("-C", str(self.wt), "log", "-1", "--format=%s"), "local")

    def test_missing_pull_does_not_leave_a_checkout(self):
        self.git("update-ref", "-d", "refs/pull/17/head")
        self.assertNotEqual(self.launch().returncode, 0)
        self.assertFalse(self.wt.exists())

    def test_dirty_review_survives_retry_and_manual_cleanup_until_resolved(self):
        result = self.launch(mode="edit")
        self.assertTrue((self.wt / "new-file").exists(), result.stderr)
        self.assertNotEqual(self.launch().returncode, 0)
        self.assertNotEqual(self.launch("--cleanup").returncode, 0)
        (self.wt / "new-file").unlink()
        self.assertEqual(self.launch("--cleanup").returncode, 0)
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.launch("--cleanup").returncode, 0)
