"""pipeline/fpl_service.py: the game check, the fast-forward and its undo on failed tests, the checks that stop an
update, the installed-addon comparison and the watcher's restart delays. Git runs on temporary repositories."""
import contextlib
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
import private_home
from pipeline import pc_service as fs
from pipeline.checkout_lock import builds_held

PASS = "import unittest\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        pass\n"
FAIL = "import unittest\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.fail('broken')\n"


def setUpModule():
    private_home.setUpModule()
    # Service health also writes to the game when its installed TOC lists the status table.
    home = Path(unittest.enterModuleContext(tempfile.TemporaryDirectory()))
    work = home / "inputs" / "auto"
    work.mkdir(parents=True)
    save = home / "game" / "WTF" / "Account" / "test" / "SavedVariables" / "ForeverProtLogger.lua"
    unittest.enterModuleContext(mock.patch.object(fs, "WORK", work))
    unittest.enterModuleContext(mock.patch.object(fs, "saved_variables", return_value=str(save)))


def run(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@unittest.skipUnless(shutil.which("git"), "needs git")
class Update(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.template = root = Path(tmp.name)
        origin, dev, pc = root / "origin.git", root / "dev", root / "pc"
        run(root, "git", "init", "--bare", "-q", "-b", "main", str(origin))
        run(root, "git", "clone", "-q", str(origin), str(dev))
        run(dev, "git", "config", "user.email", "t@example.com")
        run(dev, "git", "config", "user.name", "t")
        run(dev, "git", "checkout", "-q", "-b", "main")
        (dev / "t_fast.py").write_text(PASS, encoding="utf-8")
        run(dev, "git", "add", "t_fast.py")
        run(dev, "git", "commit", "-q", "-m", "change t_fast.py")
        run(dev, "git", "push", "-q", "origin", "main")
        run(root, "git", "clone", "-q", str(origin), str(pc))
        run(pc, "git", "config", "user.email", "t@example.com")
        run(pc, "git", "config", "user.name", "t")
        # Both clones must fetch and push within each copy, never into the template.
        for repo in (dev, pc):
            run(repo, "git", "remote", "set-url", "origin", "../origin.git")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = shutil.copytree(self.template, Path(tmp.name) / "case")
        self.dev, self.pc = self.tmp / "dev", self.tmp / "pc"
        work = self.pc / "inputs" / "auto"
        work.mkdir(parents=True)
        for patch in (mock.patch.object(fs, "ROOT", self.pc), mock.patch.object(fs, "WORK", work),
                      mock.patch.object(fs, "FAST_TESTS", ("t_fast",)),
                      mock.patch.object(fs, "SERVICE_TESTS", ("t_fast",)),
                      mock.patch.object(fs, "PY", sys.executable)):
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

    def test_a_failed_deploy_is_reported_once(self):
        state = {}
        with mock.patch.object(fs, "addon_differs", return_value=["A.lua"]), \
                mock.patch.object(fs, "deploy", return_value=(False, "file in use")) as deploy:
            fs.update(self.tmp, state, lambda: None)
            fs.update(self.tmp, state, lambda: None)
        self.assertEqual(deploy.call_count, 2)                  # tried at every check
        log = (fs.WORK / "service.log").read_text(encoding="utf-8")
        self.assertEqual(log.count("deploy.ps1 failed: file in use"), 1)
        self.assertEqual(state["deploy_failed"], "file in use")
        with mock.patch.object(fs, "addon_differs", side_effect=[["A.lua"], []]), \
                mock.patch.object(fs, "deploy", return_value=(True, "copied")):
            fs.update(self.tmp, state, lambda: None)
        self.assertNotIn("deploy_failed", state)
        self.assertIn("deploy.ps1 ok: the installed addon matches the checkout",
                      (fs.WORK / "service.log").read_text(encoding="utf-8"))
        self.assertIn("): the installed addon matches the checkout",
                      (fs.WORK / "last-update.md").read_text(encoding="utf-8"))
        self.assertIs(json.loads((fs.WORK / "health-update.json").read_text(encoding="utf-8"))["ok"], True)

    def test_a_recorded_failure_clears_once_the_addon_matches(self):
        # The service older than the build line counts deploy.ps1's ## X-Build as a difference and records a failure;
        # the newer service it restarts into finds no difference and must clear that failure, not keep it.
        state = {"deploy_failed": "the installed addon still differs (ForeverProtLogger.toc)"}
        with mock.patch.object(fs, "addon_differs", return_value=[]), mock.patch.object(fs, "deploy") as deploy:
            fs.update(self.tmp, state, lambda: None)
        deploy.assert_not_called()
        self.assertNotIn("deploy_failed", state)
        self.assertIs(json.loads((fs.WORK / "health-update.json").read_text(encoding="utf-8"))["ok"], True)
        self.assertIn("the installed addon matches the checkout", (fs.WORK / "service.log").read_text(encoding="utf-8"))

    def test_a_deploy_that_leaves_the_addon_different_is_a_failure(self):
        # 17 December: a service older than its checkout compared the .toc without a new table and deployed each
        # minute with "ok". The second comparison catches that, and the game is told once.
        state = {}
        with mock.patch.object(fs, "addon_differs", return_value=["ForeverProtLogger.toc"]), \
                mock.patch.object(fs, "deploy", return_value=(True, "copied")):
            fs.update(self.tmp, state, lambda: None)
            fs.update(self.tmp, state, lambda: None)
        self.assertEqual(state["deploy_failed"], "the installed addon still differs (ForeverProtLogger.toc)")
        log = (fs.WORK / "service.log").read_text(encoding="utf-8")
        self.assertEqual(log.count("deploy.ps1 failed: the installed addon still differs"), 1)
        health = json.loads((fs.WORK / "health-update.json").read_text(encoding="utf-8"))
        self.assertIs(health["ok"], False)
        self.assertIn("still differs", health["note"])

    def test_the_fetch_runs_before_the_lock(self):
        target = self.commit("other.txt", "x\n")
        order = []
        real_fetch, real_locked = fs.fetch_upstream, fs.locked
        with mock.patch.object(fs, "fetch_upstream", side_effect=lambda: order.append("fetch") or real_fetch()), \
                mock.patch.object(fs, "locked", side_effect=lambda action: order.append("lock") or real_locked(action)):
            self.update({})
        self.assertEqual(order, ["fetch", "lock"])
        self.assertEqual(self.head(), target)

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

    def test_a_rejected_commit_reads_no_ci(self):
        self.commit("t_fast.py", FAIL)
        state = {}
        self.update(state)
        with mock.patch.object(fs, "ci_result", wraps=fs.ci_result) as ci:
            self.update(state)
        ci.assert_not_called()

    def test_a_commit_whose_ci_failed_is_asked_about_every_ten_minutes(self):
        target = self.commit("t_fast.py", PASS + "# ci\n")
        failed = f"{fs.CI_FAILED} {target[:7]} (gate); waiting for a newer commit or a re-run"
        state = {}
        with mock.patch.object(fs, "ci_result", return_value=failed) as ci:
            self.update(state)
            self.update(state)
            self.assertEqual(ci.call_count, 1)
            state["ci_failed_at"] -= fs.CI_FAILED_S
            self.update(state)
            self.assertEqual(ci.call_count, 2)
        state["ci_failed_at"] -= fs.CI_FAILED_S                # a re-run passed
        self.update(state)
        self.assertEqual(self.head(), target)

    def test_a_fast_forward_that_stops_partway_is_undone(self):
        before = self.head()
        target = self.commit("t_fast.py", PASS + "# next\n")
        real = fs.git

        def stops_partway(*args, **kw):
            if args[0] == "merge":
                (self.pc / "t_fast.py").write_text(PASS + "# half\n", encoding="utf-8")
                return subprocess.CompletedProcess(args, 1, "", "error: unable to unlink old 't_fast.py'")
            return real(*args, **kw)
        state = {}
        with mock.patch.object(fs, "git", stops_partway):
            self.update(state)
        self.assertEqual(self.head(), before)
        self.assertEqual(run(self.pc, "git", "status", "--porcelain", "--untracked-files=no"), "")
        self.assertEqual(state["retrying"], target)
        with mock.patch.object(fs, "RETRY_S", 0):
            state["retry_at"] = 0
            self.update(state)
        self.assertEqual(self.head(), target)

    def test_an_update_that_cannot_move_back_holds_builds_until_it_can(self):
        before = self.head()
        target = self.commit("t_fast.py", FAIL)
        real = fs.git

        def no_reset(*args, **kw):
            if args[0] == "reset":
                return subprocess.CompletedProcess(args, 128, "", "fatal: Unable to create index.lock")
            return real(*args, **kw)
        state = {}
        with mock.patch.object(fs, "git", no_reset):
            self.update(state)
            self.assertEqual((self.head(), state["move_back_to"]), (target, before))
            self.assertTrue(builds_held(fs.WORK))
            self.update(state)
            self.assertEqual(self.head(), target)
            self.assertTrue(builds_held(fs.WORK))
        self.update(state)
        self.assertEqual(self.head(), before)
        self.assertNotIn("move_back_to", state)
        self.assertFalse(builds_held(fs.WORK))
        self.assertEqual(state["rejected"], target)

    def test_a_test_run_without_a_result_is_tried_again_then_rejected(self):
        """It took too long, was ended from outside, or could not be started."""
        before = self.head()
        target = self.commit("t_fast.py", PASS + "# slow\n")
        real, state = fs.child_process.run, {}
        ends = iter([subprocess.TimeoutExpired("python", 1), subprocess.CompletedProcess([], 1, "", "test_x ... "),
                     PermissionError("python")])

        def no_result(cmd, **kw):
            if "unittest" in cmd:
                end = next(ends)
                if isinstance(end, Exception):
                    raise end
                return end
            return real(cmd, **kw)
        with mock.patch.object(fs.child_process, "run", no_result), mock.patch.object(fs, "RETRY_S", 0):
            for attempt in range(1, fs.MAX_ATTEMPTS):
                self.update(state)
                self.assertEqual(self.head(), before)
                self.assertEqual((state["retrying"], state["attempts"]), (target, attempt))
                self.assertNotIn("rejected", state)
            self.update(state)
        self.assertEqual(state["rejected"], target)
        self.assertNotIn("retrying", state)
        self.assertIn(f"Failed {fs.MAX_ATTEMPTS} times", (fs.WORK / "last-update.md").read_text(encoding="utf-8"))
        self.update(state)                                      # rejected now: not tried again
        self.assertEqual(self.head(), before)

    def test_a_retry_waits_its_time(self):
        before = self.head()
        target = self.commit("other.txt", "x\n")
        state = {"retrying": target, "attempts": 1, "retry_at": fs.time.time() + 600}
        self.update(state)
        self.assertEqual(self.head(), before)                   # not yet
        state["retry_at"] = fs.time.time() - 1
        self.update(state)
        self.assertEqual(self.head(), target)

    def test_a_retried_commit_that_passes_is_kept(self):
        target = self.commit("other.txt", "x\n")
        state = {"retrying": target, "attempts": 2}
        self.update(state)
        self.assertEqual(self.head(), target)
        self.assertEqual(state, {})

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
            if cmd[3] == "install" and "--require-hashes" in cmd and cmd[-1] == fs.LOCK:
                lock = fs.ROOT / fs.LOCK
                if not lock.exists() or "newpkg" not in lock.read_text(encoding="utf-8"):
                    return subprocess.CompletedProcess(cmd, 0, "", "")      # the old lock, after moving back
                state["installed"] = install_ok
                return subprocess.CompletedProcess(cmd, 0 if install_ok else 1, "", "" if install_ok else "no match")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return calls, mock.patch.object(fs, "run", run)

    def commit_requirements(self, fast_test):
        (self.dev / "pipeline").mkdir(exist_ok=True)
        (self.dev / "tests").mkdir(exist_ok=True)
        (self.dev / "tests" / "requirements-test.txt").write_text("newpkg\n", encoding="utf-8")
        (self.dev / fs.LOCK).write_text("newpkg==1.0 --hash=sha256:00\n", encoding="utf-8")
        run(self.dev, "git", "add", "tests/requirements-test.txt", fs.LOCK)
        self.commit("pipeline/requirements.txt", "numpy\n")
        return self.commit("t_fast.py", fast_test)

    def test_a_failed_pip_install_moves_back_without_running_the_tests(self):
        before = self.head()
        self.commit_requirements(PASS + "# new requirements\n")
        target = self.head_of_dev()
        calls, pip = self.fake_pip(install_ok=False)
        state = {}
        with pip:
            self.update(state)
        self.assertEqual(self.head(), before)
        report = (fs.WORK / "last-update.md").read_text(encoding="utf-8")
        self.assertIn("pip install failed", report)
        self.assertNotIn("Fast tests", report)
        self.assertIn("Restored the packages", report)
        self.assertNotIn(["uninstall", "--yes", "--quiet", "newpkg"], calls)
        self.assertEqual((state.get("retrying"), state.get("attempts")), (target, 1))   # the index may be down
        self.assertNotIn("rejected", state)

    def head_of_dev(self):
        return run(self.dev, "git", "rev-parse", "HEAD")

    def test_failing_tests_after_an_install_restore_the_packages(self):
        before = self.head()
        self.commit_requirements(FAIL)
        calls, pip = self.fake_pip(install_ok=True)
        with pip:
            self.update({})
        self.assertEqual(self.head(), before)
        self.assertIn(["uninstall", "--yes", "--quiet", "newpkg"], calls)
        self.assertEqual(calls[-1], ["install", "--quiet", "--require-hashes", "-r", fs.LOCK])
        self.assertIn("Restored the packages", (fs.WORK / "last-update.md").read_text(encoding="utf-8"))

    def test_packages_that_can_not_be_listed_after_a_failed_update_are_named(self):
        with mock.patch.object(fs, "installed_packages", return_value=None), mock.patch.object(
                fs, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as pip:
            report = []
            fs.restore_packages(["numpy==2.0.0"], report)
        self.assertIn("may be left", report[0])
        self.assertEqual([c.args[0][3] for c in pip.call_args_list], ["install"])

    def test_every_question_that_git_does_not_answer_holds_the_update_back(self):
        """An answer that is missing can look like "no local changes", "no required checks" or "not on GitHub"."""
        (self.dev / ".github").mkdir()
        self.commit(fs.REQUIRED_CHECKS, "one\n")
        run(self.pc, "git", "pull", "-q")
        target = self.commit(fs.REQUIRED_CHECKS, "two\n")
        real, asked, lists = fs.git, [], []

        def git(*args, **kw):
            asked.append(args)
            if len(asked) == failing:
                return subprocess.CompletedProcess(args, 128, "", "fatal: no answer")
            return real(*args, **kw)
        failing = 0
        with mock.patch.object(fs, "git", git), mock.patch.object(fs, "ci_result",
                                                                  lambda url, sha, required: lists.append(required)):
            self.assertEqual(fs.pending(), (self.head(), target))
            self.assertEqual(lists, [{"one", "two"}])
            questions = asked[:]
            self.assertLessEqual({"symbolic-ref", "for-each-ref", "fetch", "rev-parse", "merge-base", "status", "remote",
                                  "ls-tree", "show"}, {question[0] for question in questions})
            for failing, question in enumerate(questions, 1):
                asked.clear()
                with self.subTest(question):
                    self.assertIsInstance(fs.pending(), str)
            self.assertEqual(lists, [{"one", "two"}])
        with mock.patch.object(fs.child_process, "run", side_effect=FileNotFoundError("git")):
            self.assertIsInstance(fs.pending(), str)

    def test_the_state_is_empty_only_when_there_is_none(self):
        path = self.tmp / "state.json"
        self.assertEqual(fs.load_state(path), {})
        path.write_text("{", encoding="utf-8")
        self.assertEqual(fs.load_state(path), {})
        path.unlink()
        path.mkdir()                                            # refused like a file that another program holds
        with self.assertRaises(OSError):                        # it can hold the commit to move back to
            fs.load_state(path)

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

    def test_a_kept_update_to_the_service_code_asks_for_a_restart_after_deploying(self):
        (self.dev / "pipeline").mkdir()
        target = self.commit("pipeline/fpl_service.py", "x = 1\n")
        state = {}
        with mock.patch.object(fs, "addon_differs", side_effect=[["A.lua"], []]), \
                mock.patch.object(fs, "deploy", return_value=(True, "copied")) as deploy, \
                self.assertRaises(fs.ServiceCodeChanged):
            fs.update(self.tmp, state, lambda: None)
        deploy.assert_called_once()
        self.assertEqual(self.head(), target)
        self.assertIn("restarts on the new version", (fs.WORK / "last-update.md").read_text(encoding="utf-8"))

    def test_a_lasting_block_is_reported_once_and_cleared_when_updates_resume(self):
        state = {}
        with mock.patch.object(fs.time, "time", return_value=1000.0):
            fs.report_blocked(state, "local changes in a.py; commit or discard them")
        self.assertFalse((fs.WORK / "health-update.json").exists())
        later = 1000.0 + fs.service_health.STALE_S
        with mock.patch.object(fs.time, "time", return_value=later):
            fs.report_blocked(state, "local changes in a.py; commit or discard them")
            fs.report_blocked(state, "local changes in a.py; commit or discard them")
        health = json.loads((fs.WORK / "health-update.json").read_text(encoding="utf-8"))
        self.assertIs(health["ok"], False)
        self.assertIn("No code updates for 1 h: local changes in a.py", health["note"])
        fs.report_blocked(state, "CI on abc1234 has not reported gate yet")      # passes by itself
        health = json.loads((fs.WORK / "health-update.json").read_text(encoding="utf-8"))
        self.assertEqual((health["ok"], health["note"]), (True, "Code updates resumed."))
        self.assertEqual(state, {})

    def test_an_update_held_by_a_build_that_does_not_end_is_reported_once_and_cleared_when_it_goes_in(self):
        (self.dev / "pipeline").mkdir()
        first = self.commit("pipeline/x.py", "x = 1\n")
        stopped, state = [], {}
        health = fs.WORK / "health-update.json"

        def check(at):
            with self.held_until(stopped), mock.patch.object(fs, "addon_differs", return_value=[]), \
                    mock.patch.object(fs.time, "time", return_value=at), self.assertRaises(fs.UpdateWaiting):
                fs.update(self.tmp, state, lambda: stopped.append(True))
        check(1000.0)
        self.assertFalse(health.exists())
        newer = self.commit("pipeline/x.py", "x = 2\n")       # a newer commit doesn't restart the clock
        check(1000.0 + fs.service_health.STALE_S - 1)
        self.assertFalse(health.exists())
        check(1000.0 + fs.service_health.STALE_S)
        check(1000.0 + fs.service_health.STALE_S + 60)
        reported = json.loads(health.read_text(encoding="utf-8"))
        self.assertIs(reported["ok"], False)
        self.assertIn(f"No code updates for 1 h: {newer[:7]} waits for a table build", reported["note"])
        self.assertEqual((fs.WORK / "service.log").read_text(encoding="utf-8").count("No code updates"), 1)
        self.assertNotEqual(first, newer)
        self.assertEqual(self.update(state), [True])             # the build ended: the update goes in
        self.assertEqual(self.head(), newer)
        reported = json.loads(health.read_text(encoding="utf-8"))
        self.assertEqual((reported["ok"], reported["note"]), (True, f"Installed {newer[:7]}."))
        for key in ("waiting", "waiting_since", "waiting_reported"):
            self.assertNotIn(key, state)

    def test_one_lasting_problem_clearing_keeps_the_other_reported(self):
        health = fs.WORK / "health-update.json"
        state = {}
        late = 1000.0 + fs.service_health.STALE_S
        with mock.patch.object(fs.time, "time", return_value=1000.0):
            fs.report_waiting(state, "a" * 40)
            fs.report_blocked(state, "git fetch stopped after 300 s")
        with mock.patch.object(fs.time, "time", return_value=late):
            fs.report_waiting(state, "a" * 40)
            fs.report_blocked(state, "git fetch stopped after 300 s")
        fs.report_blocked(state, None)                # the fetch works again; the build still holds the update
        self.assertIs(json.loads(health.read_text(encoding="utf-8"))["ok"], False)
        fs.end_waiting(state)
        self.assertEqual(json.loads(health.read_text(encoding="utf-8"))["note"], "Code updates resumed.")
        with mock.patch.object(fs.time, "time", return_value=1000.0):
            fs.report_waiting(state, "b" * 40)
            fs.report_blocked(state, "git fetch stopped after 300 s")
        with mock.patch.object(fs.time, "time", return_value=late):
            fs.report_waiting(state, "b" * 40)
            fs.report_blocked(state, "git fetch stopped after 300 s")
        fs.end_waiting(state)                          # the build ended; the fetch still fails
        self.assertIs(json.loads(health.read_text(encoding="utf-8"))["ok"], False)

    def test_a_rejected_update_is_reported_to_the_game(self):
        target = self.commit("t_fast.py", FAIL)
        self.update({})
        health = json.loads((fs.WORK / "health-update.json").read_text(encoding="utf-8"))
        self.assertIs(health["ok"], False)
        self.assertEqual(health["commit"], target[:7])
        self.assertIn("failed its tests on the PC", health["note"])
        self.assertIn("FPLServiceHealth", (self.pc / "inputs" / "ServiceHealthData.lua").read_text(encoding="utf-8"))


class FastTests(unittest.TestCase):
    def test_an_addon_or_docs_change_runs_the_addon_tests(self):
        checks = fs.tests_for(["addon/ForeverProtLogger/Rotation.lua", "CHANGELOG.md"])
        self.assertTrue(set(fs.ADDON_TESTS) <= set(checks))

    def test_only_known_paths_can_omit_the_private_score_test(self):
        self.assertEqual(fs.tests_for(["addon/ForeverProtLogger/Rotation.lua", "pipeline/fpl_refresh.py"]),
                         fs.FAST_TESTS)
        for path in ("pipeline/unknown.py", "config/constants.yaml", "model/pull_sim.py", "requirements.lock"):
            self.assertIn("tests.test_score_pipeline", fs.tests_for(["pipeline/run_mana.py", path]))
        for path in (".github/workflows/tests.yml", "README.md", "tests/test_after_run.py",
                     "pipeline/run_mana.py", "pipeline/paired_build.py"):
            checks = fs.tests_for([path])
            self.assertIn("tests.test_deploy", checks)
            self.assertNotIn("tests.test_score_pipeline", checks)
        self.assertIn("tests.test_paired_build", fs.tests_for(["pipeline/paired_build.py"]))
        self.assertIn("tests.test_after_run", fs.tests_for(["pipeline/run_mana.py"]))
        self.assertIn("tests.test_fpl_service.RequiredChecks", fs.tests_for([".github/workflows/tests.yml"]))
        self.assertEqual(fs.tests_for([]), fs.FAST_TESTS)

    def test_the_addon_tests_are_fast_tests_that_exist(self):
        self.assertLess(set(fs.ADDON_TESTS), set(fs.FAST_TESTS))
        for name in fs.FAST_TESTS:
            self.assertTrue((Path(__file__).parent / f"{name.split('.')[1]}.py").is_file(), name)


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

    def test_the_build_line_deploy_adds_is_not_a_difference(self):
        # deploy.ps1 writes ## X-Build into the installed .toc only; counting it would deploy again every minute.
        (self.dest / "ForeverProtLogger.toc").write_text("## Version: 1\n## X-Build: 0123456789ab\nA.lua\n"
                                                         "ItemScoreData.lua\n", encoding="utf-8")
        self.assertEqual(fs.addon_differs(self.dest, self.src), [])

    def test_a_changed_file_or_version_is_found(self):
        (self.src / "A.lua").write_text("a = 2\n", encoding="utf-8")
        (self.src / "ForeverProtLogger.toc").write_text("## Version: 2\nA.lua\nB.lua\n", encoding="utf-8")
        (self.src / "B.lua").write_text("b = 1\n", encoding="utf-8")
        self.assertEqual(fs.addon_differs(self.dest, self.src), ["ForeverProtLogger.toc", "A.lua", "B.lua"])

    def test_no_installed_addon(self):
        self.assertIn("ForeverProtLogger.toc", fs.addon_differs(self.tmp / "none", self.src))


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

    def test_start_runs_the_watcher_and_stop_ends_it(self):
        # A stand-in fpl_refresh.py that runs until it is stopped; the pid file and service.log record it. On Windows
        # stop() waits for the venv's python.exe, and the interpreter that it started can hold watcher.log a moment longer.
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            root, work = Path(folder) / "pc", Path(folder) / "pc" / "inputs" / "auto"
            (root / "pipeline").mkdir(parents=True)
            work.mkdir(parents=True)
            (root / "pipeline" / "fpl_refresh.py").write_text("import time\nprint('watching', flush=True)\n"
                                                              "time.sleep(60)\n", encoding="utf-8")
            with mock.patch.object(fs, "ROOT", root), mock.patch.object(fs, "WORK", work), \
                    mock.patch.object(fs, "PY", sys.executable):
                w = fs.Watcher()
                w.start()
                pid = w.proc.pid
                self.assertEqual((work / "watcher.pid").read_text(encoding="ascii"), str(pid))
                self.assertIsNone(w.proc.poll())
                proc = w.proc
                w.stop()
                self.assertIsNone(w.proc)
                self.assertIsNotNone(proc.poll())
                self.assertIn(f"Watcher started (process {pid}).", (work / "service.log").read_text(encoding="utf-8"))


class UsageReadings(unittest.TestCase):
    def test_reads_every_usage_s_and_never_twice_at_once(self):
        meter = fs.UsageMeter()
        running = mock.Mock(poll=mock.Mock(return_value=None))
        with mock.patch.object(fs.subprocess, "Popen", return_value=running) as popen:
            meter.keep_reading(0)
            meter.keep_reading(fs.USAGE_S - 1)              # not due yet
            meter.keep_reading(fs.USAGE_S)                  # due, but the first reading still runs
            self.assertEqual(popen.call_count, 1)
            self.assertEqual(popen.call_args.args[0][1:], [str(fs.ROOT / "tools" / "usage_meter.py"), "record"])
            running.poll.return_value = 0
            meter.keep_reading(2 * fs.USAGE_S)
            self.assertEqual(popen.call_count, 2)

    def test_a_meter_that_cannot_start_is_logged(self):
        notes = []
        with mock.patch.object(fs.subprocess, "Popen", side_effect=OSError("no python")), \
                mock.patch.object(fs, "note", notes.append):
            fs.UsageMeter().keep_reading(0)
        self.assertEqual(notes, ["Usage meter did not start: no python"])


class FailedCheckout(unittest.TestCase):
    def test_the_recovery_target_survives_refused_writes_and_damaged_status(self):
        head, target = "a" * 40, "b" * 40
        for damage in (None, "{", "[]", '{"move_back_to": false}'):
            with self.subTest(damage=damage), tempfile.TemporaryDirectory() as folder, \
                    mock.patch.object(fs, "WORK", Path(folder)), mock.patch.object(fs, "pending", return_value=(head, target)), \
                    mock.patch.object(fs, "git", return_value=subprocess.CompletedProcess([], 0, "addon/A.lua\0", "")), \
                    mock.patch.object(fs, "apply_update", return_value=(fs.REJECTED, False)), \
                    mock.patch.object(fs, "record_outcome"), mock.patch.object(fs, "write_report"), \
                    mock.patch.object(fs, "save_state"), mock.patch.object(fs, "hold_builds", side_effect=PermissionError):
                with contextlib.suppress(PermissionError):
                    fs.checkout_update(fs.WORK, {}, mock.Mock())
                if damage is not None:
                    (fs.WORK / "update-state.json").write_text(damage)
                self.assertEqual(fs.load_state().get("move_back_to"), head)
                self.assertTrue(builds_held(fs.WORK))

    def test_a_refused_recovery_record_prevents_the_update(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(fs, "WORK", Path(folder)), \
                mock.patch.object(fs, "pending", return_value=("a" * 40, "b" * 40)), \
                mock.patch.object(fs, "git", return_value=subprocess.CompletedProcess([], 0, "addon/A.lua\0", "")), \
                mock.patch.object(fs, "apply_update", return_value=(fs.KEPT, True)) as apply, \
                mock.patch.object(fs, "deploy_if_needed"), mock.patch.object(fs, "record_outcome"), \
                mock.patch.object(fs, "write_report"), mock.patch.object(fs, "save_state"), \
                mock.patch.object(fs.os, "replace", side_effect=PermissionError):
            with contextlib.suppress(PermissionError):
                fs.checkout_update(fs.WORK, {}, mock.Mock())
            apply.assert_not_called()

    def test_a_failed_reset_prevents_deployment_on_the_first_check(self):
        head, target = "a" * 40, "b" * 40
        state = {}
        def git(*args):
            result = {"diff": "addon/A.lua\0", "log": "change", "rev-parse": target}
            return subprocess.CompletedProcess(args, 0, result[args[0]], "")
        with (mock.patch.object(fs, "pending", return_value=(head, target)), mock.patch.object(fs, "git", git),
              mock.patch.object(fs, "apply_update", return_value=(fs.REJECTED, False)), mock.patch.object(fs, "record_outcome"),
              mock.patch.object(fs, "release_builds") as release, mock.patch.object(fs, "hold_builds") as hold,
              mock.patch.object(fs, "write_report"), mock.patch.object(fs, "save_state") as save,
              mock.patch.object(fs, "deploy_if_needed") as deploy):
            fs.checkout_update(fs.WORK, state, mock.Mock())
            self.assertEqual(state["move_back_to"], head)
            deploy.assert_not_called()
            release.assert_not_called()
            hold.assert_called_once_with(fs.WORK)
            save.assert_called_with(state)


class ServiceLoop(unittest.TestCase):
    def setUp(self):
        # The checkout that the tests run in can belong to an installed version, and to a service that runs.
        self.enterContext(mock.patch.object(fs.locations, "publisher", return_value=True))
        self.enterContext(mock.patch.object(fs, "only_service", contextlib.nullcontext))

    def test_health_writes_stay_in_the_test_folder(self):
        # Inspect the destinations without writing anything if a test ever inherits the PC's settings.
        with mock.patch.object(fs.service_health, "record") as record:
            fs.health("update", False, "test")
        work, save = record.call_args.args[:2]
        self.assertNotEqual(work, fs.ROOT / "inputs" / "auto")
        self.assertTrue(Path(save).is_relative_to(work.parents[1] / "game"))

    def serve_once(self, update, update_code=True, state=None):
        """Run serve until its first sleep with update_code on; returns (notes, watcher keep_running calls)."""
        notes, kept = [], []

        class Stop(Exception):
            pass

        def sleep(_seconds):
            raise Stop

        with mock.patch.object(fs, "lower_priority"), \
                mock.patch.object(fs, "write_pid"), mock.patch.object(fs.service_health.Heartbeat, "beat"), \
                mock.patch.object(fs, "saved_variables", return_value="g/WTF/Account/A/SavedVariables/F.lua"), \
                mock.patch.object(fs, "load_state", return_value=state or {}), mock.patch.object(fs, "update", update), \
                mock.patch.object(fs, "note", notes.append), mock.patch.object(fs.time, "sleep", sleep), \
                mock.patch.object(fs.Watcher, "keep_running", lambda self, now: kept.append(now)), \
                mock.patch.object(fs.UsageMeter, "keep_reading"):
            with self.assertRaises(Stop):
                fs.serve(update_code=update_code)
        return notes, kept

    def test_no_update_still_recognizes_a_repaired_checkout(self):
        for head, dirty, restored in (("a", "", True), ("a", "dirty", False), ("b", "", False)):
            update = mock.Mock()
            with self.subTest(head=head, dirty=dirty), mock.patch.object(fs, "git_value", return_value=head * 40), \
                    mock.patch.object(fs, "git_status", return_value=dirty), mock.patch.object(fs, "save_state"), \
                    mock.patch.object(fs, "move_back") as reset, tempfile.TemporaryDirectory() as folder, \
                    mock.patch.object(fs, "WORK", Path(folder)):
                notes, kept = self.serve_once(update, update_code=False, state={"move_back_to": "a" * 40})
                self.assertEqual(bool(kept), restored)
                if not restored:
                    self.assertTrue(any("hold" in line for line in notes))
                reset.assert_not_called()
                update.assert_not_called()

    def test_no_watcher_runs_from_a_rejected_checkout(self):
        def failed(dest, state, stop):
            state["move_back_to"] = "a" * 40
        self.assertEqual(self.serve_once(failed)[1], [])

    def test_a_failed_update_check_is_logged_and_the_watcher_kept_running(self):
        notes, kept = self.serve_once(mock.Mock(side_effect=RuntimeError("network down")))
        self.assertIn("Update check failed (RuntimeError): network down", notes)
        self.assertEqual(len(kept), 1)

    def test_it_goes_on_while_nobody_can_say_who_owns_the_pc(self):
        with mock.patch.object(fs.locations, "publisher", side_effect=[True, PermissionError("publisher is in use")]):
            notes, kept = self.serve_once(mock.Mock())
        self.assertIn("Cannot read who publishes results: publisher is in use", notes)
        self.assertEqual(len(kept), 1)

    def test_an_update_check_runs_before_the_watcher_starts(self):
        order = []
        update = mock.Mock(side_effect=lambda dest, state, stop: order.append(("update", dest)))
        notes, kept = self.serve_once(update)
        self.assertEqual(order, [("update", Path("g/Interface/AddOns/ForeverProtLogger").resolve())])
        self.assertEqual(notes, ["Service started."])
        self.assertEqual(len(kept), 1)

    def test_it_neither_starts_nor_goes_on_when_an_installed_version_owns_the_pc(self):
        """Only the installer returns the PC to the checkout. A supervisor left from before the move can still start this."""
        with mock.patch.object(fs, "note"), mock.patch.object(fs, "only_service") as alone, \
                mock.patch.object(fs.locations, "publisher", return_value=False):
            self.assertEqual(fs.serve(), fs.NOT_OWNER)
            alone.assert_not_called()
        with mock.patch.object(fs, "note"), mock.patch.object(fs, "lower_priority"), \
                mock.patch.object(fs, "saved_variables", return_value="g/WTF/Account/A/SavedVariables/F.lua"), \
                mock.patch.object(fs, "update") as update, mock.patch.object(fs, "deploy_if_needed") as deploy, \
                mock.patch.object(fs.locations, "publisher", side_effect=[True, False]):
            self.assertEqual(fs.serve(), fs.NOT_OWNER)
        update.assert_not_called()
        deploy.assert_not_called()

    def test_an_update_to_the_service_code_returns_restart(self):
        stop = mock.Mock()
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (work / "service.pid").write_text("123", encoding="ascii")
        with mock.patch.object(fs, "WORK", work), mock.patch.object(fs, "lower_priority"), \
                mock.patch.object(fs, "write_pid"), \
                mock.patch.object(fs.service_health.Heartbeat, "beat"), \
                mock.patch.object(fs, "saved_variables", return_value="g/WTF/Account/A/SavedVariables/F.lua"), \
                mock.patch.object(fs, "load_state", return_value={}), mock.patch.object(fs, "note"), \
                mock.patch.object(fs, "update", side_effect=fs.ServiceCodeChanged("abc")), \
                mock.patch.object(fs.Watcher, "stop", stop):
            self.assertEqual(fs.serve(), fs.RESTART)
        stop.assert_called_once()
        self.assertFalse((work / "service.pid").exists())


class Supervisor(unittest.TestCase):
    def test_restarts_at_once_for_new_code_and_after_a_wait_otherwise(self):
        codes = iter([fs.RESTART, 1, fs.RESTART])
        calls, waits = [], []

        class Done(Exception):
            pass

        def child(cmd, **kw):
            calls.append(cmd)
            try:
                return mock.Mock(returncode=next(codes))
            except StopIteration:
                raise Done

        with mock.patch.object(fs.subprocess, "run", side_effect=child), mock.patch.object(fs, "note"), \
                self.assertRaises(Done):
            fs.supervise(["--no-update"], wait=waits.append)
        self.assertEqual(len(calls), 4)
        self.assertEqual(calls[0][-2:], ["--child", "--no-update"])
        self.assertEqual(waits, [fs.CRASH_WAIT_S])

    def test_ends_when_an_installed_version_owns_the_pc(self):
        with mock.patch.object(fs.subprocess, "run", return_value=mock.Mock(returncode=fs.NOT_OWNER)) as run:
            fs.supervise([], wait=self.fail)
        run.assert_called_once()


class Logs(unittest.TestCase):
    def test_a_long_log_keeps_its_newest_half_from_a_line_start(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "service.log"
            line = b"x" * 99 + b"\n"
            log.write_bytes(line * (fs.LOG_BYTES // 100 + 10))
            fs.trim(log)
            data = log.read_bytes()
            self.assertLessEqual(len(data), fs.LOG_BYTES // 2)
            self.assertTrue(data.startswith(b"x") and data.endswith(b"\n"))
            self.assertEqual(len(data) % 100, 0)

    def test_a_short_log_is_left_as_it_is(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "service.log"
            log.write_bytes(b"one\n")
            fs.trim(log)
            self.assertEqual(log.read_bytes(), b"one\n")



def http_error(code):
    return fs.urllib.error.HTTPError("https://api.github.com/x", code, "error", {}, io.BytesIO(b"{}"))


class CiGate(unittest.TestCase):
    def setUp(self):
        # Windows drops empty Git config values when a mock clears the native environment.
        clear = self.enterContext(mock.patch.object(fs.os.environ, "clear", wraps=fs.os.environ.clear))
        self.addCleanup(clear.assert_not_called)

    URL = "https://github.com/Owner/Repo.git"
    REQUIRED = {"unittest", "lint"}

    def result(self, runs=None, error=None, required=REQUIRED):
        body = io.BytesIO(json.dumps({"check_runs": runs or []}).encode())
        opener = mock.MagicMock(side_effect=error) if error else mock.MagicMock(return_value=body)
        with mock.patch.object(fs.urllib.request, "urlopen", opener):
            return fs.ci_result(self.URL, "a" * 40, required), opener

    def test_a_remote_outside_github_has_no_ci_to_wait_for(self):
        self.assertIsNone(fs.ci_result("/tmp/origin.git", "a" * 40, None))

    def test_every_required_check_passed(self):
        runs = [dict(name="unittest", status="completed", conclusion="success"),
                dict(name="lint", status="completed", conclusion="success"),
                dict(name="extra", status="completed", conclusion="skipped")]
        found, opener = self.result(runs)
        self.assertIsNone(found)
        request = opener.call_args[0][0]
        self.assertIn("/repos/Owner/Repo/commits/" + "a" * 40, request.full_url)
        self.assertIsNone(request.get_header("Authorization"))

    def test_running_failed_missing_or_unreadable_checks_wait(self):
        running = [dict(name="unittest", status="in_progress", conclusion=None),
                   dict(name="lint", status="completed", conclusion="success")]
        failed = [dict(name="unittest", status="completed", conclusion="failure"),
                  dict(name="lint", status="completed", conclusion="success")]
        self.assertIn("still running", self.result(running)[0])
        self.assertIn("CI failed on aaaaaaa (unittest)", self.result(failed)[0])
        self.assertIn("not reported lint, unittest", self.result([])[0])
        self.assertIn("cannot read CI", self.result(error=OSError("offline"))[0])
        with mock.patch.object(fs.urllib.request, "urlopen", return_value=io.BytesIO(b'{"message": "try later"}')):
            self.assertIn("cannot read CI", fs.ci_result(self.URL, "a" * 40, self.REQUIRED))

    def test_a_partial_check_list_waits_for_the_rest(self):
        # GitHub lists a check only once its job is queued; one passed job is not the whole run.
        runs = [dict(name="lint", status="completed", conclusion="success")]
        self.assertEqual(self.result(runs)[0], "CI on aaaaaaa has not reported unittest yet")

    def test_a_skipped_required_check_did_not_pass(self):
        runs = [dict(name="unittest", status="completed", conclusion="skipped"),
                dict(name="lint", status="completed", conclusion="success")]
        self.assertIn("CI failed on aaaaaaa (unittest)", self.result(runs)[0])

    def test_a_commit_without_a_required_list_waits(self):
        runs = [dict(name="unittest", status="completed", conclusion="success")]
        self.assertIn("has no .github/required-checks.txt", self.result(runs, required=None)[0])

    def test_ssh_remote_names_the_repository(self):
        self.URL = "git@github.com:Owner/Repo.git"
        runs = [dict(name=n, status="completed", conclusion="success") for n in self.REQUIRED]
        _, opener = self.result(runs)
        self.assertIn("/repos/Owner/Repo/", opener.call_args[0][0].full_url)

    def test_private_repository_is_read_with_the_git_credential(self):
        runs = [dict(name=n, status="completed", conclusion="success") for n in self.REQUIRED]
        body = io.BytesIO(json.dumps({"check_runs": runs}).encode())
        opener = mock.MagicMock(side_effect=[http_error(404), body])
        filled = subprocess.CompletedProcess([], 0, "protocol=https\nhost=github.com\nusername=x\npassword=tok\n", "")
        with mock.patch.object(fs.urllib.request, "urlopen", opener), \
                mock.patch.object(fs.os, "environ", fs.os.environ.copy()), \
                mock.patch.object(fs.subprocess, "run", return_value=filled) as run:
            fs.os.environ.pop("FPL_GITHUB_TOKEN", None)
            self.assertIsNone(fs.ci_result(self.URL, "a" * 40, self.REQUIRED))
        self.assertEqual(run.call_args[0][0], ["git", "credential", "fill"])
        self.assertEqual(run.call_args.kwargs["env"]["GCM_INTERACTIVE"], "never")
        self.assertIsNone(opener.call_args_list[0][0][0].get_header("Authorization"))
        self.assertEqual(opener.call_args_list[1][0][0].get_header("Authorization"), "Bearer tok")

    def test_private_repository_without_a_credential_waits(self):
        opener = mock.MagicMock(side_effect=http_error(404))
        failed = subprocess.CompletedProcess([], 1, "", "no credential")
        with mock.patch.object(fs.urllib.request, "urlopen", opener), \
                mock.patch.object(fs.subprocess, "run", return_value=failed), \
                mock.patch.object(fs.os, "environ", {**fs.os.environ, "FPL_GITHUB_TOKEN": ""}):
            found = fs.ci_result(self.URL, "a" * 40, self.REQUIRED)
        self.assertIn("HTTP 404 without a login, and no GitHub credential", found)

    def test_token_from_the_environment_comes_first(self):
        with mock.patch.object(fs.os, "environ", {**fs.os.environ, "FPL_GITHUB_TOKEN": "env"}), \
                mock.patch.object(fs.subprocess, "run") as run:
            self.assertEqual(fs.github_token(), "env")
        run.assert_not_called()

    def test_every_page_of_check_runs_is_read(self):
        first = [dict(name=f"c{i}", status="completed", conclusion="success") for i in range(fs.CI_PAGE)]
        second = [dict(name=n, status="completed", conclusion="success") for n in self.REQUIRED]
        pages = [io.BytesIO(json.dumps({"check_runs": page}).encode()) for page in (first, second)]
        opener = mock.MagicMock(side_effect=pages)
        with mock.patch.object(fs.urllib.request, "urlopen", opener):
            self.assertIsNone(fs.ci_result(self.URL, "a" * 40, self.REQUIRED))
        self.assertIn("page=2", opener.call_args_list[1][0][0].full_url)


class TlsContext(unittest.TestCase):
    """GitHub's certificate is checked by the operating system's own verifier (truststore), which on Windows can
    fetch a trusted root the PC hasn't installed yet; Python's OpenSSL reads only the roots already installed."""

    def test_check_runs_passes_the_verifying_context(self):
        body = io.BytesIO(json.dumps({"check_runs": []}).encode())
        opener = mock.MagicMock(return_value=body)
        with mock.patch.object(fs.urllib.request, "urlopen", opener):
            fs.check_runs("Owner", "Repo", "a" * 40)
        context = opener.call_args.kwargs["context"]
        self.assertIsInstance(context, fs.ssl.SSLContext)
        self.assertEqual(context.verify_mode, fs.ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    def test_the_context_comes_from_truststore(self):
        import truststore   # pinned in requirements.lock
        self.assertIsInstance(fs.tls_context(), truststore.SSLContext)

    def test_without_truststore_the_standard_context_still_verifies(self):
        # The service's first check after a merge runs before it installs a lock that adds the package.
        with mock.patch.dict(sys.modules, {"truststore": None}):
            context = fs.tls_context()
        self.assertEqual(type(context), fs.ssl.SSLContext)
        self.assertEqual(context.verify_mode, fs.ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)


class RequiredChecks(unittest.TestCase):
    """The service's list of required checks: the CI workflow's gate job, which needs every other job."""

    def test_the_gate_needs_every_job_and_is_the_list(self):
        import yaml
        root = Path(fs.ROOT)
        workflow = yaml.safe_load((root / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8"))
        jobs = workflow["jobs"]
        self.assertEqual(set(jobs["gate"]["needs"]), set(jobs) - {"gate"})
        self.assertEqual(jobs["gate"]["if"], "always()")       # it runs, and fails, when a job it needs failed
        listed = (root / fs.REQUIRED_CHECKS).read_text(encoding="utf-8").splitlines()
        self.assertEqual({line.split("#", 1)[0].strip() for line in listed} - {""}, {jobs["gate"]["name"]})

    def test_an_incomplete_git_read_cannot_authorize_installation(self):
        head, target = "a" * 40, "b" * 40
        url = "https://github.com/example/repo.git"
        ref = "refs/heads/master"
        upstream = ("for-each-ref", "--format=%(upstream:remotename)%00%(upstream:remoteref)", ref)
        answers = {("symbolic-ref", "-q", "HEAD"): ref, upstream: "origin\0refs/heads/master",
                   ("rev-parse", "HEAD"): head, ("rev-parse", "@{u}"): target,
                   ("merge-base", "--is-ancestor", head, target): "",
                   ("status", "--porcelain", "--untracked-files=no"): "",
                   ("remote", "get-url", "origin"): url}
        for sha, name in ((head, "old"), (target, "new")):
            answers["ls-tree", "--name-only", sha, "--", fs.REQUIRED_CHECKS] = fs.REQUIRED_CHECKS
            answers["show", f"{sha}:{fs.REQUIRED_CHECKS}"] = name

        def read(*args):
            # A failed Git command can still return part of its output.
            return subprocess.CompletedProcess(args, 128 if args == failure else 0, answers[args], "read error")

        with (mock.patch.object(fs, "git", side_effect=read),
              mock.patch.object(fs, "ci_result", return_value=None) as ci):
            for failure in answers:
                ci.reset_mock()
                with self.subTest(failure=failure):
                    self.assertIsInstance(fs.pending(fetch=False), str)
                    ci.assert_not_called()
            failure = None
            remote = ("remote", "get-url", "origin")
            answers[remote] = ""
            self.assertIsInstance(fs.pending(fetch=False), str)
            ci.assert_not_called()
            answers[remote] = url
            self.assertEqual(fs.pending(fetch=False), (head, target))
            ci.assert_called_once_with(url, target, {"old", "new"})

    def test_list_is_read_from_the_commit(self):
        answers = {"ls-tree": ".github/required-checks.txt\n", "show": "# comment\nunittest\n\nlint  # style\n"}

        def ask(*args):
            return subprocess.CompletedProcess(args, args[0] == failing, "" if args[0] == failing else answers[args[0]], "")
        failing = None
        self.assertEqual(fs.required_checks(ask, "b" * 40), {"unittest", "lint"})
        for failing in answers:
            with self.assertRaises(OSError):
                fs.required_checks(ask, "b" * 40)
        failing, answers = None, {"ls-tree": ""}                # the commit has no list
        self.assertIsNone(fs.required_checks(ask, "b" * 40))

    def test_the_installed_commit_list_counts_too(self):
        lists = {"a" * 40: {"unittest", "lint"}, "b" * 40: {"unittest"}}
        with mock.patch.object(fs, "required_checks", side_effect=lambda ask, sha: lists.get(sha)):
            self.assertEqual(fs.checks_to_pass(None, "a" * 40, "b" * 40), {"unittest", "lint"})
            self.assertEqual(fs.checks_to_pass(None, "c" * 40, "b" * 40), {"unittest"})
            self.assertIsNone(fs.checks_to_pass(None, "c" * 40, "d" * 40))


if __name__ == "__main__":
    unittest.main()
