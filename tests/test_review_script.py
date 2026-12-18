"""Exercise the review launcher with a local Git remote and stand-ins for both reviewers and GitHub."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SH = r"C:\Program Files\Git\bin\sh.exe" if os.name == "nt" else shutil.which("sh")
SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "review.sh"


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
        self.git("add", "tools/review.sh")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "base")
        self.git("remote", "add", "origin", self.repo.as_posix())
        self.git("update-ref", "refs/pull/17/head", "HEAD")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "--allow-empty", "-qm", "new")
        for name, body in {
            "claude": 'echo DONE "$(git rev-parse HEAD)"; case "$MODE" in fail) exit 1;; '
                      'edit) touch new-file;; stop) kill -TERM "$PPID";; '
                      'commit) git -c user.name=Test -c user.email=t@ex.org commit -q --allow-empty -m local;; esac',
            "codex": 'while [ "$1" != "-o" ]; do shift; done; echo DONE > "$2"',
            "gh": 'test "$1" != pr || test "$MODE" != offline',
        }.items():
            path = root / name
            path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8", newline="\n")
            path.chmod(0o755)

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, env=self.env, text=True).strip()

    def launch(self, agent="claude", mode=""):
        return subprocess.run([SH, "tools/review.sh", agent, "17"], cwd=self.repo, env=dict(self.env, MODE=mode),
                              text=True, capture_output=True, timeout=30)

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
