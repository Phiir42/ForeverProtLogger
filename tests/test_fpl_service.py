"""pipeline/fpl_service.py: the game check, the fast-forward and its undo on failed tests, the checks that stop an
update, the installed-addon comparison and the watcher's restart delays. Git runs on temporary repositories."""
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import fpl_service as fs

PASS = "import unittest\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        pass\n"
FAIL = "import unittest\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.fail('broken')\n"


def run(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@unittest.skipUnless(shutil.which("git"), "needs git")
class Update(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        origin = self.tmp / "origin.git"
        run(self.tmp, "git", "init", "--bare", "-q", "-b", "main", str(origin))
        self.dev = self.tmp / "dev"
        run(self.tmp, "git", "clone", "-q", str(origin), str(self.dev))
        self.pc = self.tmp / "pc"
        for repo in (self.dev,):
            run(repo, "git", "config", "user.email", "t@example.com")
            run(repo, "git", "config", "user.name", "t")
            run(repo, "git", "checkout", "-q", "-b", "main")
        self.commit("t_fast.py", PASS)
        run(self.tmp, "git", "clone", "-q", str(origin), str(self.pc))
        run(self.pc, "git", "config", "user.email", "t@example.com")
        run(self.pc, "git", "config", "user.name", "t")
        work = self.pc / "inputs" / "auto"
        work.mkdir(parents=True)
        for patch in (mock.patch.object(fs, "ROOT", self.pc), mock.patch.object(fs, "WORK", work),
                      mock.patch.object(fs, "FAST_TESTS", ("t_fast",)), mock.patch.object(fs, "PY", sys.executable)):
            patch.start()
            self.addCleanup(patch.stop)

    def commit(self, name, text):
        (self.dev / name).write_text(text, encoding="utf-8")
        run(self.dev, "git", "add", name)
        run(self.dev, "git", "commit", "-q", "-m", f"change {name}")
        run(self.dev, "git", "push", "-q", "origin", "main")
        return run(self.dev, "git", "rev-parse", "HEAD")

    def head(self):
        return run(self.pc, "git", "rev-parse", "HEAD")

    def update(self, state):
        stopped = []
        with mock.patch.object(fs, "addon_differs", return_value=[]):
            fs.update(self.tmp, state, lambda: stopped.append(True))
        return stopped

    def test_up_to_date_does_nothing(self):
        self.assertIsNone(fs.pending())
        self.assertEqual(self.update({}), [])

    def test_fast_forward_with_passing_tests_is_kept(self):
        target = self.commit("other.txt", "x\n")
        state = {}
        self.assertEqual(self.update(state), [])                # no table code changed: the watcher keeps going
        self.assertEqual(self.head(), target)
        self.assertNotIn("rejected", state)
        self.assertIn("Fast tests passed", (fs.WORK / "last-update.md").read_text(encoding="utf-8"))

    def test_a_table_code_change_restarts_the_watcher(self):
        (self.dev / "pipeline").mkdir()
        target = self.commit("pipeline/x.py", "x = 1\n")
        self.assertEqual(self.update({}), [True])
        self.assertEqual(self.head(), target)

    def test_failing_tests_move_back_and_the_commit_is_not_retried(self):
        before = self.head()
        target = self.commit("t_fast.py", FAIL)
        state = {}
        self.update(state)
        self.assertEqual(self.head(), before)
        self.assertEqual(state["rejected"], target)
        report = (fs.WORK / "last-update.md").read_text(encoding="utf-8")
        self.assertIn("Fast tests failed", report)
        self.assertIn("Moved back", report)
        self.assertEqual(self.update(state), [])               # same commit: no second attempt
        fixed = self.commit("t_fast.py", PASS)
        self.update(state)
        self.assertEqual(self.head(), fixed)

    def fake_pip(self, install_ok):
        """Answer pip in place of the real one: freeze lists one package before the install and two after."""
        calls, real, state = [], fs.run, {"installed": False}

        def run(cmd, timeout):
            if cmd[1:3] != ["-m", "pip"]:
                return real(cmd, timeout)
            calls.append(cmd[3:])
            if cmd[3] == "freeze":
                lines = ["numpy==2.0.0"] + (["newpkg==1.0"] if state["installed"] else [])
                return subprocess.CompletedProcess(cmd, 0, "\n".join(lines) + "\n", "")
            if cmd[3] == "install" and "-r" in cmd and cmd[-1].endswith("requirements-test.txt"):
                state["installed"] = install_ok
                return subprocess.CompletedProcess(cmd, 0 if install_ok else 1, "", "" if install_ok else "no match")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return calls, mock.patch.object(fs, "run", run)

    def commit_requirements(self, fast_test):
        (self.dev / "pipeline").mkdir(exist_ok=True)
        (self.dev / "tests").mkdir(exist_ok=True)
        (self.dev / "tests" / "requirements-test.txt").write_text("newpkg\n", encoding="utf-8")
        run(self.dev, "git", "add", "tests/requirements-test.txt")
        self.commit("pipeline/requirements.txt", "numpy\n")
        return self.commit("t_fast.py", fast_test)

    def test_a_failed_pip_install_moves_back_without_running_the_tests(self):
        before = self.head()
        self.commit_requirements(PASS + "# new requirements\n")
        calls, pip = self.fake_pip(install_ok=False)
        with pip:
            self.update({})
        self.assertEqual(self.head(), before)
        report = (fs.WORK / "last-update.md").read_text(encoding="utf-8")
        self.assertIn("pip install failed", report)
        self.assertNotIn("Fast tests", report)
        self.assertIn("Restored the packages", report)
        self.assertNotIn(["uninstall", "--yes", "--quiet", "newpkg"], calls)

    def test_failing_tests_after_an_install_restore_the_packages(self):
        before = self.head()
        self.commit_requirements(FAIL)
        calls, pip = self.fake_pip(install_ok=True)
        with pip:
            self.update({})
        self.assertEqual(self.head(), before)
        self.assertIn(["uninstall", "--yes", "--quiet", "newpkg"], calls)
        self.assertEqual(calls[-1][:3], ["install", "--quiet", "-r"])
        self.assertEqual((fs.WORK / "packages-before-update.txt").read_text(encoding="utf-8"), "numpy==2.0.0\n")
        self.assertIn("Restored the packages", (fs.WORK / "last-update.md").read_text(encoding="utf-8"))

    def test_local_changes_stop_the_update(self):
        self.commit("other.txt", "x\n")
        (self.pc / "t_fast.py").write_text(PASS + "# edited\n", encoding="utf-8")
        found = fs.pending()
        self.assertIsInstance(found, str)
        self.assertIn("t_fast.py", found)

    def test_local_commits_stop_the_update(self):
        self.commit("other.txt", "x\n")
        (self.pc / "mine.txt").write_text("y\n", encoding="utf-8")
        run(self.pc, "git", "add", "mine.txt")
        run(self.pc, "git", "commit", "-q", "-m", "local")
        self.assertIn("has commits the upstream branch lacks", fs.pending())

    def held_until(self, stopped):
        """A checkout_lock stand-in that is busy until stopped is non-empty, as while the watcher builds."""
        real = fs.checkout_lock

        def lock(folder):
            if not stopped:
                raise fs.RefreshBusy("busy")
            return real(folder)
        return mock.patch.object(fs, "checkout_lock", lock)

    def test_a_table_code_update_waits_for_the_running_build(self):
        (self.dev / "pipeline").mkdir()
        before = self.head()
        target = self.commit("pipeline/x.py", "x = 1\n")
        stopped, state = [], {}
        with self.held_until(stopped), mock.patch.object(fs, "addon_differs", return_value=[]), \
                self.assertRaises(fs.UpdateWaiting):
            fs.update(self.tmp, state, lambda: stopped.append(True))
        self.assertEqual(stopped, [])                            # the build goes on
        self.assertEqual(self.head(), before)
        self.assertTrue((fs.WORK / "update-waiting").is_file())
        self.assertIn("Waiting for the running build", (fs.WORK / "service.log").read_text(encoding="utf-8"))
        self.assertEqual(self.update(state), [True])             # the build ended: the lock is free
        self.assertEqual(self.head(), target)
        self.assertFalse((fs.WORK / "update-waiting").exists())

    def test_an_update_outside_the_table_code_goes_in_beside_the_build(self):
        target = self.commit("other.txt", "x\n")
        stopped = []
        with self.held_until(stopped), mock.patch.object(fs, "addon_differs", return_value=[]):
            fs.update(self.tmp, {}, lambda: stopped.append(True))
        self.assertEqual(stopped, [])
        self.assertEqual(self.head(), target)
        self.assertIn("beside the running build", (fs.WORK / "last-update.md").read_text(encoding="utf-8"))

    def test_a_busy_lock_without_an_update_leaves_the_watcher(self):
        stopped = []
        with self.held_until(stopped), self.assertRaises(fs.RefreshBusy) as raised:
            fs.update(self.tmp, {}, lambda: stopped.append(True))
        self.assertNotIsInstance(raised.exception, fs.UpdateWaiting)
        self.assertEqual(stopped, [])

    def test_a_rejected_update_does_not_stop_the_watcher(self):
        target = self.commit("other.txt", "x\n")
        stopped = []
        with self.held_until(stopped), self.assertRaises(fs.RefreshBusy):
            fs.update(self.tmp, {"rejected": target}, lambda: stopped.append(True))
        self.assertEqual(stopped, [])


class Addon(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.src, self.dest = self.tmp / "src", self.tmp / "dest"
        for folder in (self.src, self.dest):
            folder.mkdir()
            (folder / "A.lua").write_text("a = 1\n", encoding="utf-8")
        (self.src / "ForeverProtLogger.toc").write_text("## Version: 1\nA.lua\n", encoding="utf-8")
        (self.dest / "ForeverProtLogger.toc").write_text("## Version: 1\nA.lua\nItemScoreData.lua\n"
                                                         "RotationData.lua\n", encoding="utf-8")

    def test_installed_copy_with_its_tables_matches(self):
        self.assertEqual(fs.addon_differs(self.dest, self.src), [])

    def test_a_changed_file_or_version_is_found(self):
        (self.src / "A.lua").write_text("a = 2\n", encoding="utf-8")
        (self.src / "ForeverProtLogger.toc").write_text("## Version: 2\nA.lua\nB.lua\n", encoding="utf-8")
        (self.src / "B.lua").write_text("b = 1\n", encoding="utf-8")
        self.assertEqual(fs.addon_differs(self.dest, self.src), ["ForeverProtLogger.toc", "A.lua", "B.lua"])

    def test_no_installed_addon(self):
        self.assertIn("ForeverProtLogger.toc", fs.addon_differs(self.tmp / "none", self.src))


class Game(unittest.TestCase):
    def test_addon_folder_from_the_save_file(self):
        sv = r"C:/Games/WoW/_forever_/WTF/Account/1#1/SavedVariables/ForeverProtLogger.lua"
        self.assertEqual(fs.addon_dest(sv), Path("C:/Games/WoW/_forever_/Interface/AddOns/ForeverProtLogger"))


class WatcherRestarts(unittest.TestCase):
    def test_quick_exits_wait_longer_each_time(self):
        w = fs.Watcher()
        starts = []
        with mock.patch.object(fs, "note"), mock.patch.object(w, "start",
                                                              side_effect=lambda: starts.append(1)):
            w.keep_running(0)
            self.assertEqual(len(starts), 1)
            for expected in (60, 120, 240):
                w.proc = mock.Mock(returncode=1, poll=mock.Mock(return_value=1))
                w.started = 1000
                w.keep_running(1010)                # exited 10 s after its start
                self.assertEqual(w.wait_until, 1010 + expected)
                w.keep_running(1010 + expected - 1)
                n = len(starts)
                w.keep_running(1010 + expected)
                self.assertEqual(len(starts), n + 1)

    def test_running_watcher_is_left_alone(self):
        w = fs.Watcher()
        w.proc = mock.Mock(poll=mock.Mock(return_value=None))
        with mock.patch.object(w, "start") as start:
            w.keep_running(5)
        start.assert_not_called()



class CiGate(unittest.TestCase):
    URL = "https://github.com/Owner/Repo.git"

    def result(self, runs=None, error=None):
        body = io.BytesIO(json.dumps({"check_runs": runs or []}).encode())
        opener = mock.MagicMock(side_effect=error) if error else mock.MagicMock(return_value=body)
        with mock.patch.object(fs.urllib.request, "urlopen", opener):
            return fs.ci_result(self.URL, "a" * 40), opener

    def test_a_remote_outside_github_has_no_ci_to_wait_for(self):
        self.assertIsNone(fs.ci_result("/tmp/origin.git", "a" * 40))

    def test_every_check_passed(self):
        runs = [dict(name="unittest", status="completed", conclusion="success"),
                dict(name="lint", status="completed", conclusion="skipped")]
        found, opener = self.result(runs)
        self.assertIsNone(found)
        self.assertIn("/repos/Owner/Repo/commits/" + "a" * 40, opener.call_args[0][0].full_url)

    def test_running_failed_missing_or_unreadable_checks_wait(self):
        running = [dict(name="unittest", status="in_progress", conclusion=None)]
        failed = [dict(name="unittest", status="completed", conclusion="failure"),
                  dict(name="lint", status="completed", conclusion="success")]
        self.assertIn("still running", self.result(running)[0])
        self.assertIn("CI failed on aaaaaaa (unittest)", self.result(failed)[0])
        self.assertIn("no CI result", self.result([])[0])
        self.assertIn("cannot read CI", self.result(error=OSError("offline"))[0])

    def test_ssh_remote_names_the_repository(self):
        self.URL = "git@github.com:Owner/Repo.git"
        _, opener = self.result([dict(name="t", status="completed", conclusion="success")])
        self.assertIn("/repos/Owner/Repo/", opener.call_args[0][0].full_url)


if __name__ == "__main__":
    unittest.main()
