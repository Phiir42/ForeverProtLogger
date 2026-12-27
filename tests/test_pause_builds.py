"""tools/pause_builds.py: the pause, the window's question and the start of the task. No test starts the real task."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import child_process, pc_service
from tools import pause_builds


class PauseBuilds(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(pc_service, "WORK", self.work))
        self.enterContext(mock.patch.multiple(pause_builds, WAIT_S=0, START_S=0))
        self.schtasks = self.enterContext(mock.patch.object(pause_builds.subprocess, "run"))
        self.schtasks.side_effect = self.start
        self.ignored = 0            # starts that Windows accepts and drops

    def start(self, *_args, **_kwargs):
        if self.ignored:
            self.ignored -= 1
        else:
            service = child_process.only_one(self.work / "service.lock")
            service.__enter__()
            self.addCleanup(service.__exit__, None, None, None)
        return mock.Mock(returncode=0, stderr="")

    def command(self, *args):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["pause_builds.py", *args]), contextlib.redirect_stdout(out):
            return pause_builds.main(), out.getvalue()

    def test_pause_lasts_until_resume_starts_the_task(self):
        code, said = self.command("--pause")
        self.assertEqual((code, said[:7]), (0, "Paused."))
        self.assertTrue(pc_service.pause_file().exists())
        self.schtasks.assert_not_called()
        self.assertEqual(self.command("--resume")[0], 0)
        self.assertFalse(pc_service.pause_file().exists())
        installer = (pause_builds.ROOT / "tools" / "install-refresh-task.ps1").read_text(encoding="utf-8")
        self.assertIn(f"$name = '{self.schtasks.call_args.args[0][-1]}'", installer)

    def test_a_service_that_still_runs_is_not_called_paused(self):
        for name in ("service.lock", child_process.WATCHER_LOCK):
            with self.subTest(name), child_process.only_one(self.work / name):
                code, said = self.command("--pause")
                self.assertEqual(code, 1)
                self.assertIn("still runs", said)

    def test_a_task_that_does_not_start_is_named(self):
        self.schtasks.side_effect = None
        self.schtasks.return_value = mock.Mock(returncode=1, stderr="ERROR: the task is disabled.\n")
        code, said = self.command("--resume")
        self.assertEqual(code, 1)
        self.assertIn("the task is disabled", said)

    def test_a_start_that_windows_drops_is_repeated(self):
        """The paused service's task can still be ending, and Windows then ignores the start."""
        self.ignored = 1
        self.assertEqual(self.command("--resume")[0], 0)
        self.assertEqual(self.schtasks.call_count, 2)

    def test_a_service_that_never_starts_is_not_called_resumed(self):
        self.ignored = 9
        code, said = self.command("--resume")
        self.assertEqual(code, 1)
        self.assertIn("did not start", said)

    def test_the_window_offers_the_other_state_and_no_changes_nothing(self):
        paused = pc_service.pause_file()
        for answer, before, after in ((7, False, False), (pause_builds.YES, False, True), (7, True, True),
                                      (pause_builds.YES, True, False)):
            with self.subTest(answer=answer, before=before), \
                    mock.patch.object(pause_builds, "window", return_value=answer) as window:
                self.assertEqual(self.command()[0], 0)
                self.assertIn("Resume them?" if before else "Pause them?", window.call_args_list[0].args[0])
                self.assertEqual(paused.exists(), after)


if __name__ == "__main__":
    unittest.main()
