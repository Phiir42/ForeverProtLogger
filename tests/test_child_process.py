"""A command that runs past its time limit ends with every process it started, and never keeps the caller waiting.

On Windows subprocess.run(timeout=...) killed only the venv launcher and then waited without a limit for the output
pipes, which the script's own child processes held open: on 19 December 2026 the watcher stayed in that wait with
the checkout lock held after build_item_scores.py timed out, and the PC service installed no update. These tests
start a script whose child process inherits the output and sleeps, as sim_pool's workers do, and run it through
fpl_refresh.step and fpl_service.run with a short limit. The Windows CI jobs run the same tests."""
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import child_process, fpl_refresh as fr, pc_service as fs, talent_history, talent_planning
from pipeline.checkout_lock import RefreshBusy, checkout_lock

# The grandchild ends by itself after this many seconds, so a failing run leaves nothing for long.
GRANDCHILD_S = 90
LIMIT_S = 2
# Longer than LIMIT_S plus the tree's end (taskkill on a busy Windows runner takes a few seconds) and far shorter
# than GRANDCHILD_S, so a call that waits for the grandchild fails here instead of hanging the suite.
CALLER_S = 45

PARENT = textwrap.dedent("""
    import subprocess, sys, time
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep({grandchild})"])
    with open(sys.argv[1], "w") as f:
        f.write(str(child.pid))
    print("started", flush=True)
    time.sleep({grandchild})
""")


# A build step that crashes while sim_pool's worker waits for its next piece.
CRASH = """
import os, sys
sys.path.insert(0, {root!r})
from pipeline import sim_pool
if __name__ == "__main__":
    with open(sys.argv[1], "w") as f:
        f.write(str(sim_pool._get_pool(2).submit(os.getpid).result()))
    os._exit(7)
"""


def alive(pid: int) -> bool:
    """True while process pid runs (a zombie counts as ended)."""
    if os.name == "nt":
        listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                                text=True).stdout
        return f'"{pid}"' in listed
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        return state != "Z"
    except OSError:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


def wait_ended(pid: int, seconds: float = 15) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not alive(pid):
            return True
        time.sleep(0.2)
    return False


def end(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


class Tree(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.script = self.tmp / "parent.py"
        self.script.write_text(PARENT.format(grandchild=GRANDCHILD_S), encoding="utf-8")
        self.pid_file = self.tmp / "grandchild.pid"

    def tearDown(self):
        pid = self.grandchild()
        if pid and alive(pid):
            end(pid)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def grandchild(self) -> int | None:
        try:
            return int(self.pid_file.read_text())
        except (OSError, ValueError):
            return None

    def within(self, call):
        """call() in a thread; returns (its result or exception, seconds taken), failing if it takes CALLER_S."""
        out = {}

        def target():
            try:
                out["value"] = call()
            except BaseException as exc:   # handed back to the test
                out["value"] = exc
        started = time.monotonic()
        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        thread.join(CALLER_S)
        if thread.is_alive():
            pid = self.grandchild()
            if pid:
                end(pid)
            thread.join(CALLER_S)
            self.fail(f"the call was still waiting {CALLER_S} s after a {LIMIT_S} s limit")
        return out.get("value"), time.monotonic() - started

    def assert_tree_ended(self):
        pid = self.grandchild()
        self.assertIsNotNone(pid, "the script did not start its child")
        self.assertTrue(wait_ended(pid), f"the script's child {pid} still runs after the timeout")

    def test_a_timed_out_build_step_ends_its_children_and_frees_the_checkout_lock(self):
        work = self.tmp / "work"

        def build():
            with checkout_lock(work):            # the watcher holds the lock while a build runs
                return fr.step([], self.script, self.pid_file)
        with mock.patch.multiple(fr, PY=sys.executable, STEP_TIMEOUT_S=LIMIT_S):
            result, _ = self.within(build)
        self.assertIsInstance(result, fr.StepTimeout)
        self.assert_tree_ended()
        try:
            with checkout_lock(work):
                pass
        except RefreshBusy:
            self.fail("the checkout lock is still held after the timed-out step")

    def test_a_timed_out_service_command_ends_its_children(self):
        result, _ = self.within(lambda: fs.run([sys.executable, str(self.script), str(self.pid_file)], LIMIT_S))
        self.assertEqual(result.returncode, fs.TIMED_OUT)
        self.assert_tree_ended()

    def test_the_output_written_before_the_timeout_is_kept(self):
        result, _ = self.within(lambda: child_process.run([sys.executable, str(self.script), str(self.pid_file)],
                                                          timeout=LIMIT_S))
        self.assertIsInstance(result, subprocess.TimeoutExpired)
        self.assertIn("started", result.output)
        self.assert_tree_ended()

    def test_the_workers_of_a_step_that_crashes_end_with_it(self):
        self.script.write_text(CRASH.format(root=str(Path(__file__).resolve().parents[1])), encoding="utf-8")
        result = child_process.run([sys.executable, str(self.script), str(self.pid_file)], timeout=CALLER_S)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assert_tree_ended()

    def test_the_talent_search_pools_ask_for_the_same(self):
        for start in (lambda: talent_history._init(()), lambda: talent_planning._init_worker((), None)):
            with mock.patch.object(child_process, "end_with_parent", side_effect=InterruptedError), \
                    self.assertRaises(InterruptedError):
                start()


class Finished(unittest.TestCase):
    def test_a_command_that_ends_in_time_gives_its_code_and_text(self):
        code = "import sys; sys.stdout.buffer.write(b'a\\r\\nb\\n'); sys.stderr.write('e'); sys.exit(3)"
        result = child_process.run([sys.executable, "-c", code], timeout=60)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (3, "a\nb\n", "e"))

    def test_non_ascii_output_is_read_as_utf8(self):
        result = child_process.run([sys.executable, "-c",
                                    "import sys; sys.stdout.buffer.write('Atal\\'ai \\u2013 ok'.encode())"],
                                   timeout=60)
        self.assertEqual(result.stdout, "Atal'ai \u2013 ok")


if __name__ == "__main__":
    unittest.main()
