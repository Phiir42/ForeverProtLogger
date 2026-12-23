"""One service and one watcher at a time, with real processes: the locks of child_process.only_one() and the job object of
child_process.py. What Windows says about a process, or fails to say, is never taken as proof that it ended."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import child_process, pc_service

ROOT = Path(__file__).resolve().parents[1]
START = f"import subprocess, sys, time; sys.path.insert(0, {str(ROOT)!r}); from pathlib import Path; from pipeline import child_process\n"


class Holder(unittest.TestCase):
    def test_no_signal_for_invalid_or_released_lock(self):
        with (tempfile.TemporaryDirectory() as folder, mock.patch.object(os, "kill") as signal,
              mock.patch.object(subprocess, "run") as command):
            path = Path(folder) / "service.lock"
            for value in ("-1", "0", "1", "12345", "damaged"):
                with self.subTest(value):
                    command.reset_mock()
                    signal.reset_mock()
                    path.write_text(value)
                    child_process.end_holder(path)
                    signal.assert_not_called()
                    command.assert_not_called()


class Processes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        for name, seconds in (("LEAVE_S", 0.2), ("END_WAIT_S", 10)):
            self.enterContext(mock.patch.object(child_process, name, seconds))

    def start(self, code):
        """A process that writes the file `ready` once it is as the code says."""
        process = subprocess.Popen([sys.executable, "-c", START + code, str(self.work)], cwd=self.work)
        self.addCleanup(process.wait, 30)
        self.addCleanup(process.kill)
        self.until(lambda: (self.work / "ready").exists())
        return process

    def until(self, done):
        end = time.monotonic() + 30
        while not done():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.05)

    def holder(self, name):
        return self.start(f"""
with child_process.only_one(Path(sys.argv[1]) / {name!r}):
    (Path(sys.argv[1]) / "ready").write_text("")
    time.sleep(60)""")

    def test_stop_ends_the_service_but_not_during_an_update(self):
        service = self.holder("service.lock")
        with mock.patch.object(pc_service, "WORK", self.work), mock.patch.object(pc_service, "ROOT", self.work), \
                mock.patch.object(child_process, "end_children_with_this_process"), \
                mock.patch.object(pc_service.time, "sleep", lambda s, wait=time.sleep: wait(min(s, 0.05))):
            with pc_service.checkout_lock(self.work):
                self.assertEqual(pc_service.stop(), 1)
                self.assertIsNone(service.poll())
            self.assertEqual(pc_service.stop(), 0)
            self.assertIsNotNone(service.wait(10))

    @unittest.skipUnless(os.name == "nt", "Windows task restart")
    def test_a_leftover_checkout_child_and_an_unrelated_python(self):
        script = self.work / "pipeline" / "fpl_service.py"
        script.parent.mkdir()
        script.write_text("import os, time\nfrom pathlib import Path\n"
                          "Path('service.pid').write_text(str(os.getpid()))\ntime.sleep(90)\n")
        for arg in ("--unrelated", "--child"):
            saved = self.work / "service.pid"
            saved.unlink(missing_ok=True)
            process = subprocess.Popen([sys.executable, str(script), arg], cwd=self.work)
            try:
                self.until(lambda: saved.exists() and saved.read_text().isdigit())
                with mock.patch.object(pc_service, "WORK", self.work), mock.patch.object(pc_service, "ROOT", self.work), \
                        mock.patch.object(child_process, "end_children_with_this_process"), pc_service.only_service():
                    if arg == "--child":
                        self.assertIsNotNone(process.wait(5))
                    else:
                        self.assertIsNone(process.poll())
            finally:
                process.kill()
                process.wait(10)

    def test_a_service_or_watcher_that_is_left_is_ended(self):
        for name in ("service.lock", "watcher.lock"):
            with self.subTest(name), mock.patch.object(pc_service, "WORK", self.work), \
                    mock.patch.object(child_process, "end_children_with_this_process"):
                (self.work / "ready").unlink(missing_ok=True)
                left = self.holder(name)
                with pc_service.only_service():
                    self.assertIsNotNone(left.wait(5))
                    with self.assertRaises(BlockingIOError), child_process.only_one(self.work / "service.lock"):
                        pass

    def test_one_that_can_not_be_ended_keeps_its_place(self):
        """In the fifth review's sandbox tasklist failed, and its empty answer counted as the end of the process."""
        left = self.holder("watcher.lock")
        failed = subprocess.CompletedProcess([], 1, "", "ERROR: Logon failure")
        with mock.patch.object(pc_service, "WORK", self.work), mock.patch.object(child_process, "END_WAIT_S", 0.5), \
                mock.patch.object(child_process.subprocess, "run", return_value=failed), \
                mock.patch.object(child_process.os, "kill", side_effect=PermissionError):
            with self.assertRaises(BlockingIOError), pc_service.only_service():
                self.fail("a service started beside the watcher of another")
        self.assertIsNone(left.poll())

    def test_an_old_number_in_a_free_lock_ends_nobody(self):
        other = self.start("(Path(sys.argv[1]) / 'ready').write_text(''); time.sleep(60)")
        (self.work / "service.lock").write_text(str(other.pid))         # the number was given to another process since
        with child_process.alone(self.work / "service.lock"):
            pass
        self.assertIsNone(other.poll())

    def test_a_second_watcher_does_not_start(self):
        self.holder(child_process.WATCHER_LOCK)
        with self.assertRaises(BlockingIOError):
            child_process.only_watcher(self.work, lambda: self.fail("it ran"))

    @unittest.skipUnless(os.name == "nt", "Windows ends them; elsewhere the service runs only in tests")
    def test_the_builds_of_a_watcher_end_with_it_however_it_ends(self):
        """No list of processes is asked: the watcher alone is ended, as after a crash."""
        inner = f"import sys, time; sys.path.insert(0, {str(ROOT)!r}); from pathlib import Path; from pipeline import child_process\n" \
            "with child_process.only_one(Path(sys.argv[1]) / 'build.lock'):\n    (Path(sys.argv[1]) / 'ready').write_text(''); time.sleep(60)"
        self.start(f"""
def watch():
    assert child_process.end_children_with_this_process()       # again, as in a process that serves twice
    subprocess.run([sys.executable, "-c", {inner!r}, sys.argv[1]])
child_process.only_watcher(Path(sys.argv[1]), watch)""")
        with self.assertRaises(BlockingIOError), child_process.only_one(self.work / "build.lock"):
            pass
        watcher = child_process.holder(self.work / child_process.WATCHER_LOCK)
        os.kill(watcher, 9)
        with child_process.only_one(self.work / child_process.WATCHER_LOCK, 10), child_process.only_one(self.work / "build.lock", 10):
            pass


if __name__ == "__main__":
    unittest.main()
