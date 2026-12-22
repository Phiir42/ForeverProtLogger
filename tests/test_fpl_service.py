"""pipeline/fpl_service.py: the game check, the fast-forward and its undo on failed tests, the checks that stop an
update, the installed-addon comparison and the watcher's restart delays. Git runs on temporary repositories."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import fpl_service as fs
from pipeline import checkout_lock, github_checks
from pipeline.checkout_lock import builds_held

PASS = "import unittest\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        pass\n"
FAIL = "import unittest\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.fail('broken')\n"


def setUpModule():
    # The PC service runs these tests in its own checkout while its state file says how to undo the update under test.
    # A test that reached the real folder could end the live service or move its checkout.
    work = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(work.cleanup)
    patch = mock.patch.object(fs, "WORK", Path(work.name))
    patch.start()
    unittest.addModuleCleanup(patch.stop)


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
            self.update(state)
            self.assertEqual(self.head(), target)
            self.assertTrue(builds_held(fs.WORK))
        self.update(state)
        self.assertEqual(self.head(), before)
        self.assertNotIn("move_back_to", state)
        self.assertFalse(builds_held(fs.WORK))
        self.assertEqual(state["rejected"], target)

    ADDON = "addon/ForeverProtLogger"

    def commit_files(self, files):
        for name, text in files.items():
            path = self.dev / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            run(self.dev, "git", "add", name)
        run(self.dev, "git", "commit", "-q", "-m", "change several files")
        run(self.dev, "git", "push", "-q", "origin", "main")
        return self.head_of_dev()

    def install_first_version(self):
        """A checkout with table code and an addon, and the installed addon copied from it."""
        good = self.commit_files({"pipeline/x.py": "x = 'good'\n", f"{self.ADDON}/A.lua": "-- good\n",
                                  f"{self.ADDON}/ForeverProtLogger.toc": "## Version: 1\nA.lua\n"})
        run(self.pc, "git", "pull", "-q", "--ff-only")
        self.dest = self.tmp / "game" / "Interface" / "AddOns" / "ForeverProtLogger"
        self.dest.parent.mkdir(parents=True)
        shutil.copytree(self.pc / self.ADDON, self.dest)
        return good

    def installed(self):
        return (self.dest / "A.lua").read_text(encoding="utf-8")

    def index_lock(self):
        return self.pc / ".git" / "index.lock"

    def after_tests(self, action):
        """fs.run with action() called once a test run has ended, before the service acts on its result."""
        real = fs.run

        def wrapped(cmd, timeout):
            result = real(cmd, timeout)
            if "unittest" in cmd:
                action()
            return result
        return mock.patch.object(fs, "run", wrapped)

    def serve(self, passes):
        """The real service loop from a fresh start (state read from disk) for a number of passes. Returns the
        table code (pipeline/x.py) each watcher started on. The deploy copies the checkout's addon."""
        started, left = [], [passes]

        class Stop(Exception):
            pass

        def sleep(_seconds):
            left[0] -= 1
            if not left[0]:
                raise Stop

        def deploy(dest):
            shutil.copytree(self.pc / self.ADDON, dest, dirs_exist_ok=True)
            return True, "copied"

        def start(watcher):
            started.append((self.pc / "pipeline" / "x.py").read_text(encoding="utf-8"))
            watcher.proc = mock.Mock(poll=mock.Mock(return_value=None))

        # The service's own sleep only: subprocess waits with time.sleep on POSIX.
        clock = mock.Mock(sleep=sleep, time=fs.time.time, monotonic=fs.time.monotonic)
        saved = self.tmp / "game" / "WTF" / "Account" / "A" / "SavedVariables" / "F.lua"
        with mock.patch.object(fs, "lower_priority"), mock.patch.object(fs, "end_stale"), \
                mock.patch.object(fs, "saved_variables", return_value=str(saved)), \
                mock.patch.object(fs.service_health.Heartbeat, "beat"), \
                mock.patch.object(fs.UsageMeter, "keep_reading"), mock.patch.object(fs, "kill_tree"), \
                mock.patch.object(fs.Watcher, "start", start), mock.patch.object(fs, "deploy", deploy), \
                mock.patch.object(fs, "CHECK_S", 0), mock.patch.object(fs, "LOOP_S", 0), \
                mock.patch.object(fs, "time", clock), self.assertRaises(Stop):
            fs.serve()
        return started

    def test_rejected_code_is_never_installed_or_built_while_the_checkout_cannot_move_back(self):
        good = self.install_first_version()
        bad = self.commit_files({"pipeline/x.py": "x = 'bad'\n", f"{self.ADDON}/A.lua": "-- bad\n", "t_fast.py": FAIL})
        # A leftover index.lock makes both forms of git reset fail, as when another git process was ended.
        with self.after_tests(self.index_lock().touch):
            with self.subTest("the pass whose tests fail"):
                self.assertEqual(self.serve(1), [])
                self.assertEqual((self.head(), self.installed()), (bad, "-- good\n"))
                self.assertTrue(builds_held(fs.WORK))
        with self.subTest("a restart, and its later passes"):
            (fs.WORK / "update-waiting").unlink(missing_ok=True)         # older than HOLD_S counts as absent
            self.assertEqual(self.serve(3), [])
            self.assertEqual((self.head(), self.installed()), (bad, "-- good\n"))
            self.assertTrue(builds_held(fs.WORK))
            health = json.loads((fs.WORK / "health-update.json").read_text(encoding="utf-8"))
            self.assertIs(health["ok"], False)
            self.assertIn("cannot move back", health["note"])
        self.index_lock().unlink(missing_ok=True)
        with self.subTest("recovery"):
            self.assertEqual(self.serve(2), ["x = 'good'\n"])
            self.assertEqual((self.head(), self.installed()), (good, "-- good\n"))
            self.assertFalse(builds_held(fs.WORK))
        with self.subTest("the next good commit"):
            fixed = self.commit_files({"pipeline/x.py": "x = 'fixed'\n", f"{self.ADDON}/A.lua": "-- fixed\n",
                                       "t_fast.py": PASS})
            self.assertEqual(self.serve(1), ["x = 'fixed'\n"])
            self.assertEqual((self.head(), self.installed()), (fixed, "-- fixed\n"))

    def test_a_service_ended_during_the_tests_moves_back_at_the_next_start(self):
        # Without a record written before the fast-forward, HEAD equals the upstream commit at the next start, so the
        # untested commit looks up to date.
        self.install_first_version()
        bad = self.commit_files({"pipeline/x.py": "x = 'bad'\n", f"{self.ADDON}/A.lua": "-- bad\n", "t_fast.py": FAIL})
        with self.after_tests(mock.Mock(side_effect=KeyboardInterrupt)), self.assertRaises(KeyboardInterrupt):
            self.serve(1)
        self.assertEqual(self.head(), bad)
        self.assertEqual(self.serve(1), ["x = 'good'\n"])
        self.assertEqual(self.installed(), "-- good\n")
        state = fs.load_state()                    # counted, so an update that ends the service each time stops
        self.assertEqual((state["retrying"], state["attempts"]), (bad, 1))
        self.assertNotIn("applying", state)

    def test_a_partial_fast_forward_that_cannot_be_undone_is_not_installed(self):
        # HEAD never moved here: only the files show that the checkout is not the installed commit.
        good = self.install_first_version()
        self.commit_files({"pipeline/x.py": "x = 'new'\n", f"{self.ADDON}/A.lua": "-- new\n"})
        real = fs.git

        def stops_partway(*args, **kw):
            if args[0] == "merge":
                (self.pc / self.ADDON / "A.lua").write_text("-- new\n", encoding="utf-8")
                self.index_lock().touch()
                return subprocess.CompletedProcess(args, 1, "", "error: unable to unlink old 'pipeline/x.py'")
            return real(*args, **kw)
        with mock.patch.object(fs, "git", stops_partway):
            self.assertEqual(self.serve(2), [])
        self.assertEqual((self.head(), self.installed()), (good, "-- good\n"))
        self.index_lock().unlink()
        self.assertEqual(self.serve(1), ["x = 'good'\n"])
        self.assertEqual(self.installed(), "-- good\n")

    def test_a_blocked_fast_forward_that_changed_nothing_holds_nothing(self):
        # The same leftover lock refuses the fast-forward and the reset, but the checkout is still the good commit.
        good = self.install_first_version()
        self.commit_files({"pipeline/x.py": "x = 'new'\n"})
        self.index_lock().touch()
        self.assertEqual(self.serve(2), ["x = 'good'\n"])
        self.assertEqual(self.head(), good)
        self.assertFalse(builds_held(fs.WORK))
        self.assertNotIn("move_back_to", fs.load_state())

    def test_the_supervisor_starts_no_service_from_a_failed_update(self):
        good = self.install_first_version()
        self.commit_files({"pipeline/fpl_service.py": "raise SystemExit(1)\n", "t_fast.py": FAIL})
        with self.after_tests(self.index_lock().touch):
            self.serve(1)
        starts, waits = [], []

        class Done(Exception):
            pass

        real = subprocess.run

        def child(cmd, **kw):
            if "--child" not in cmd:
                return real(cmd, **kw)
            starts.append(self.head())
            raise Done

        def wait(seconds):
            self.assertEqual(starts, [])
            waits.append(seconds)
            if len(waits) == 2:
                self.index_lock().unlink()
        with mock.patch.object(fs, "end_stale"), mock.patch.object(fs.subprocess, "run", side_effect=child), \
                self.assertRaises(Done):
            fs.supervise([], wait=wait)
        self.assertEqual((starts, waits), ([good], [fs.CRASH_WAIT_S] * 2))
        self.assertNotIn("move_back_to", fs.load_state())
        health = json.loads((fs.WORK / "health-update.json").read_text(encoding="utf-8"))
        self.assertIn("was undone", health["note"])              # no longer "Stuck"

    def test_the_supervisor_waits_while_the_lock_is_held(self):
        (fs.WORK / "update-state.json").write_text(json.dumps({"move_back_to": self.head()}), encoding="utf-8")
        with mock.patch.object(fs, "end_stale"):
            with self.held_until([]):
                self.assertFalse(fs.checkout_ready())
            self.assertTrue(fs.checkout_ready())

    def test_a_failed_update_beside_a_build_that_cannot_move_back_is_not_deployed(self):
        self.install_first_version()
        self.commit_files({f"{self.ADDON}/A.lua": "-- bad\n", "t_fast.py": FAIL})
        state, stopped = {}, []
        with self.after_tests(self.index_lock().touch), self.held_until([]), \
                mock.patch.object(fs, "ADDON_TESTS", ("t_fast",)), mock.patch.object(fs, "INSTALL_TESTS", ("t_fast",)), \
                mock.patch.object(fs, "deploy") as deploy:
            for _ in range(2):
                fs.update(self.dest, state, lambda: stopped.append(True))
        deploy.assert_not_called()
        self.assertEqual(stopped, [])                             # the build runs on unchanged table code
        self.assertTrue(builds_held(fs.WORK))

    def test_packages_are_restored_once_the_checkout_is_back(self):
        # Before that, the checkout's requirements.lock is the failed update's.
        before = self.head()
        self.commit_requirements(FAIL)
        calls, pip = self.fake_pip(install_ok=True)
        state = {}
        with pip:
            with self.after_tests(self.index_lock().touch):
                self.update(state)
            self.assertEqual([c[0] for c in calls], ["freeze", "install"])
            self.index_lock().unlink()
            state = fs.load_state()                               # a restart
            self.update(state)
        self.assertEqual(self.head(), before)
        self.assertIn(["uninstall", "--yes", "--quiet", "newpkg"], calls)
        self.assertEqual(calls[-1], ["install", "--quiet", "--require-hashes", "-r", fs.LOCK])
        self.assertNotIn("packages_before", state)

    def test_a_failed_package_restore_is_tried_again(self):
        before = self.head()
        self.commit_requirements(FAIL)
        calls, pip = self.fake_pip(install_ok=True)
        with pip:
            real, offline = fs.run, [True]

            def no_index(cmd, timeout):
                if cmd[1:4] == ["-m", "pip", "install"] and offline[0] and self.head() == before:
                    return subprocess.CompletedProcess(cmd, 1, "", "no connection")
                return real(cmd, timeout)
            with mock.patch.object(fs, "run", no_index):
                self.update({})
                self.assertEqual(self.head(), before)
                self.assertTrue(builds_held(fs.WORK))
                self.assertEqual(fs.load_state()["move_back_to"], before)
                offline[0] = False
                state = fs.load_state()
                self.update(state)
        self.assertNotIn("move_back_to", state)
        self.assertFalse(builds_held(fs.WORK))

    def test_a_damaged_state_file_does_not_release_a_failed_update(self):
        good = self.install_first_version()
        self.commit_files({"pipeline/x.py": "x = 'bad'\n", f"{self.ADDON}/A.lua": "-- bad\n", "t_fast.py": FAIL})
        with self.after_tests(self.index_lock().touch):
            self.serve(1)
        self.index_lock().unlink()
        bad, saved = self.head(), (fs.WORK / "update-state.json").read_text(encoding="utf-8")
        record = json.loads(saved)
        lost = {k: v for k, v in record.items() if k != "move_back_to"}      # exactly as saved, less the commit
        for text in (saved[:20], "", "null", "[]", json.dumps(lost), json.dumps({**record, "packages_before": 5}),
                     *(json.dumps({**record, "move_back_to": value}) for value in (None, False, "", 5))):
            with self.subTest(text=text), mock.patch.object(fs, "end_stale"):
                run(self.pc, "git", "reset", "-q", "--hard", bad)
                (fs.WORK / "update-undo.json").write_text(saved, encoding="utf-8")
                (fs.WORK / "update-state.json").write_text(text, encoding="utf-8")
                self.assertTrue(fs.checkout_ready())
                self.assertEqual(self.head(), good)
        with self.subTest("both copies damaged"):
            run(self.pc, "git", "reset", "-q", "--hard", bad)
            for name in ("update-undo.json", "update-state.json"):
                (fs.WORK / name).write_text("", encoding="utf-8")
            self.assertEqual(self.serve(2), [])
            self.assertEqual(self.installed(), "-- good\n")

    def test_a_changed_or_missing_field_in_one_copy_changes_nothing_about_the_recovery(self):
        good = self.head()
        self.commit_requirements(FAIL)
        calls, pip = self.fake_pip(install_ok=True)
        state = {"retrying": self.head_of_dev(), "attempts": 1, "retry_at": 0.0}
        with pip, mock.patch.object(fs, "end_stale"):
            with self.after_tests(self.index_lock().touch), mock.patch.object(fs, "record_outcome"):
                self.update(state)                       # ends as if the service stopped before recording the outcome
            self.index_lock().unlink()
            bad, names = self.head(), ("update-undo.json", "update-state.json")
            whole = (fs.WORK / names[0]).read_text(encoding="utf-8")
            record = json.loads(whole)
            self.assertLessEqual({"move_back_to", "applying", "packages_before", "retrying", "attempts"}, set(record))
            damaged = [{k: v for k, v in record.items() if k != name} for name in record]
            damaged += [{**record, name: value} for name in record for value in (None, 5, "x", [5])
                        if value != record[name]]
            for name in names:
                for text in (*map(json.dumps, damaged), whole[:20], "", "null", "[]", "[" * 100_000 + "]" * 100_000,
                             "\udc80"):
                    with self.subTest(copy=name, text=text):
                        run(self.pc, "git", "reset", "-q", "--hard", bad)
                        for each in names:
                            (fs.WORK / each).write_text(text if each == name else whole, encoding="utf-8",
                                                        errors="surrogateescape")       # \udc80 is not UTF-8
                        calls.clear()
                        self.assertTrue(fs.checkout_ready())
                        self.assertEqual(self.head(), good)
                        self.assertEqual(calls[-1], ["install", "--quiet", "--require-hashes", "-r", fs.LOCK])
                        self.assertEqual({k: fs.load_state().get(k) for k in ("retrying", "attempts")},
                                         {"retrying": bad, "attempts": 2})

    def test_the_state_of_a_service_that_wrote_no_checksum(self):
        # Only the commit to move back to matters; a value of the wrong kind would stop every later start.
        path = fs.WORK / "update-state.json"
        path.write_text(json.dumps({"rejected": 5, "attempts": "x"}), encoding="utf-8")
        self.assertEqual(fs.load_state(), {})
        path.write_text(json.dumps({"move_back_to": self.head(), "attempts": "x"}), encoding="utf-8")
        self.assertEqual(fs.load_state(), {"move_back_to": self.head()})

    def test_a_damaged_state_file_without_an_update_under_way_starts_afresh(self):
        for text in ("{", "null", "[]", '{"rejected": "x", "check": "0"}'):
            (fs.WORK / "update-state.json").write_text(text, encoding="utf-8")
            self.assertEqual(fs.load_state(), {})
            self.assertTrue(fs.checkout_ready())

    def test_an_unreadable_state_file_is_not_an_empty_one(self):
        (fs.WORK / "update-state.json").write_text("{}", encoding="utf-8")
        with mock.patch.object(Path, "read_text", side_effect=PermissionError("in use")):
            self.assertRaises(PermissionError, fs.load_state)
            self.assertFalse(fs.checkout_ready())

    def test_a_cold_start_runs_none_of_the_failed_update(self):
        # A new interpreter runs the task's command, with the launcher outside the interrupted checkout.
        source = Path(fs.__file__).resolve().parents[1]
        launcher = Path(shutil.copy(source / "tools" / "service_launcher.py", self.tmp))
        for name in ("service_start.py", "checkout_lock.py"):
            shutil.copy(source / "pipeline" / name, self.tmp)
        code = {name: (source / name).read_text(encoding="utf-8")
                for name in fs.SERVICE_CODE | {"pipeline/__init__.py"}}
        # The restored version reports that it started, in place of supervising for ever.
        main = "\nif __name__ == \"__main__\":\n    main()"
        self.assertIn(main, code["pipeline/fpl_service.py"])
        code["pipeline/fpl_service.py"] = code["pipeline/fpl_service.py"].replace(
            main, "\nif __name__ == \"__main__\" and '--help' in sys.argv:\n    main()\n"
                  "elif __name__ == \"__main__\":\n    print('ready', checkout_ready())")
        good = self.commit_files(code)
        run(self.pc, "git", "pull", "-q", "--ff-only")
        broken = "raise RuntimeError('broken')\n"
        for name, text in (("generated.py", broken), ("_paths.py", broken), ("service_start.py", broken),
                           ("__init__.py", broken), ("build_revision.py", "REPORT_ONLY = ()\n"),
                           ("fpl_service.py", "def (\n"), ("fpl_service.py", ""),
                           # Rejected service code that loads, and a fast-forward that never began.
                           ("fpl_service.py", code["pipeline/fpl_service.py"].replace("'ready'", "'rejected'")),
                           ("generated.py", None)):
            with self.subTest(name=name, text=text and text[:9]):
                # Only this file is broken: the commit also mends the one before.
                bad = self.commit_files({**code, "attempt.txt": f"{name} {text}\n",
                                         f"pipeline/{name}": broken if text is None else text})
                fs.begin_update(good, bad, {}, [])
                if text is not None:
                    run(self.pc, "git", "pull", "-q", "--ff-only")
                else:
                    self.index_lock().touch()                      # blocks a reset, which is not needed
                started = subprocess.run([sys.executable, "-I", str(launcher), str(self.pc)],
                                         cwd=self.tmp, capture_output=True, text=True, timeout=60)
                self.assertEqual(started.stdout.strip(), "ready True", started.stderr)
                self.assertEqual(self.head(), good)
                self.assertEqual(fs.load_state()["retrying"], bad)
                self.assertFalse((fs.WORK / "update-undo.json").exists())
        with self.subTest("--help, which the installer runs, undoes nothing"):
            self.index_lock().unlink(missing_ok=True)
            bad = self.commit_files({**code, "attempt.txt": "help\n"})
            fs.begin_update(good, bad, {}, [])
            run(self.pc, "git", "pull", "-q", "--ff-only")
            started = subprocess.run([sys.executable, "-I", str(launcher), str(self.pc), "--help"],
                                     cwd=self.tmp, capture_output=True, text=True, timeout=60)
            self.assertIn("usage", started.stdout, started.stderr)
            self.assertEqual((self.head(), fs.load_state()["move_back_to"]), (bad, good))

    def launch(self, **break_at):
        """service_start.recover on the PC checkout. break_at maps a wait's number to what happens during it. Returns
        the number of waits before the checkout was ready."""
        waits = []

        def wait(seconds):
            self.assertEqual(seconds, fs.service_start.WAIT_S)
            waits.append(seconds)
            self.assertLess(len(waits), 5, "never recovered")
            break_at.get(f"wait{len(waits)}", lambda: None)()
        fs.service_start.recover(self.pc, checkout_lock.recovery_lock, wait)
        return len(waits)

    def test_the_launcher_ends_a_left_service_and_waits_for_the_lock(self):
        good = self.commit_files({"pipeline/fpl_service.py": "import sys\n"})
        run(self.pc, "git", "pull", "-q", "--ff-only")
        bad = self.commit_files({"pipeline/fpl_service.py": "def (\n"})
        run(self.pc, "git", "pull", "-q", "--ff-only")
        self.assertTrue(fs.save_state({"move_back_to": good, "applying": bad}))
        ended, held, heads = [], fs.checkout_lock(fs.WORK, checkout_lock.UPDATE_LOCK), []
        held.__enter__()

        def release():
            heads.append(self.head())
            held.__exit__(None, None, None)
        with mock.patch.object(fs.service_start, "end_stale", lambda work, name: ended.append((work, name))):
            self.assertEqual(self.launch(wait1=release), 1)
        self.assertEqual((heads, self.head()), ([bad], good))            # nothing moved while the lock was held
        self.assertEqual(ended[:2], [(fs.WORK, "service.pid"), (fs.WORK, "watcher.pid")])

    def test_the_launcher_waits_until_the_checkout_and_its_packages_are_back(self):
        service = "import sys\n"
        good = self.commit_files({"pipeline/fpl_service.py": service, fs.LOCK: "good\n"})
        run(self.pc, "git", "pull", "-q", "--ff-only")
        bad = self.commit_files({"pipeline/fpl_service.py": "def (\n", fs.LOCK: "bad\n"})
        self.assertTrue(fs.save_state({"move_back_to": good, "applying": bad, "packages_before": ["numpy==2.0.0"]}))
        run(self.pc, "git", "pull", "-q", "--ff-only")
        self.index_lock().touch()
        real, offline, installs = fs.service_start.run, [True], []

        def pip(root, command, limit):
            if "pip" not in command:
                return real(root, command, limit)
            installs.append((root / fs.LOCK).read_text(encoding="utf-8").strip())
            return None if offline[0] else ""
        with mock.patch.object(fs.service_start, "run", pip):
            waits = self.launch(wait1=self.index_lock().unlink, wait2=lambda: offline.__setitem__(0, False))
        self.assertEqual((waits, self.head()), (2, good))
        self.assertEqual(installs, ["good", "good"])                      # never the failed update's packages
        self.assertEqual((fs.WORK / "service.log").read_text(encoding="utf-8").count("can't start"), 1)
        self.assertEqual(fs.load_state()["move_back_to"], good)           # the service finishes the recovery

    def test_the_launcher_reads_damaged_records_as_the_service_does(self):
        good = self.commit_files({"pipeline/fpl_service.py": "import sys\n"})
        run(self.pc, "git", "pull", "-q", "--ff-only")
        bad = self.commit_files({"pipeline/fpl_service.py": "def (\n"})
        run(self.pc, "git", "pull", "-q", "--ff-only")
        state, undo = fs.WORK / "update-state.json", fs.WORK / "update-undo.json"
        self.assertTrue(fs.save_state({"move_back_to": good, "applying": bad}))
        whole = undo.read_text(encoding="utf-8")
        for name, damaged in (("the first", (whole[:9], whole)), ("the second", (whole, ""))):
            with self.subTest(damaged=name):
                run(self.pc, "git", "reset", "-q", "--hard", bad)
                state.write_text(damaged[0], encoding="utf-8")
                undo.write_text(damaged[1], encoding="utf-8")
                self.assertEqual((self.launch(), self.head()), (0, good))
        with self.subTest(damaged="both, until someone repairs one"):
            run(self.pc, "git", "reset", "-q", "--hard", bad)
            state.write_text("", encoding="utf-8")
            undo.write_text("", encoding="utf-8")
            self.assertEqual(self.launch(wait2=lambda: undo.write_text(whole, encoding="utf-8")), 2)
            self.assertEqual(self.head(), good)

    def test_one_copy_that_cannot_be_opened_leaves_the_other(self):
        good = self.head()
        self.assertTrue(fs.save_state({"move_back_to": good, "applying": "x"}))
        real = Path.read_text

        def bad_sector(path, *args, **kw):
            if path.name == broken:
                raise OSError("input/output error")
            return real(path, *args, **kw)
        for broken in ("update-undo.json", "update-state.json"):
            with self.subTest(broken=broken), mock.patch.object(Path, "read_text", bad_sector):
                self.assertEqual(fs.load_state(), {"move_back_to": good, "applying": "x"})

    def test_no_update_begins_while_the_installer_holds_the_update_lock(self):
        # The installer also holds refresh.lock, which alone would look like a table build and let this update in.
        before = self.head()
        self.commit_files({f"{self.ADDON}/A.lua": "-- new\n"})
        state = {}
        with fs.checkout_lock(fs.WORK, checkout_lock.UPDATE_LOCK), fs.checkout_lock(fs.WORK), \
                self.assertRaises(fs.RefreshBusy):
            self.update(state)
        self.assertEqual((self.head(), state), (before, {}))
        self.assertFalse((fs.WORK / "update-undo.json").exists())

    def test_an_update_beside_a_build_holds_the_update_lock(self):
        self.install_first_version()
        self.commit_files({f"{self.ADDON}/A.lua": "-- new\n"})
        busy = []

        def look():
            try:
                with fs.checkout_lock(fs.WORK, checkout_lock.UPDATE_LOCK):
                    busy.append(False)
            except fs.RefreshBusy:
                busy.append(True)
        with self.after_tests(look), self.held_until([]), mock.patch.object(fs, "ADDON_TESTS", ("t_fast",)), \
                mock.patch.object(fs, "INSTALL_TESTS", ("t_fast",)):
            self.update({})
        self.assertEqual(busy, [True])

    def test_git_locks_an_ended_update_left_are_removed_once_they_are_old(self):
        # A git killed during the fast-forward leaves them, and every later reset would fail on them.
        service = {"pipeline/fpl_service.py": "import sys\n"}
        good = self.commit_files(service)
        run(self.pc, "git", "pull", "-q", "--ff-only")
        bad = self.commit_files({"pipeline/fpl_service.py": "def (\n"})
        git = self.pc / ".git"
        locks = [git / "index.lock", git / "HEAD.lock", git / "refs" / "heads" / "main.lock"]
        for by, recover in (("launcher", self.launch), ("supervisor", fs.checkout_ready)):
            with self.subTest(by=by), mock.patch.object(fs, "end_stale"):
                run(self.pc, "git", "reset", "-q", "--hard", bad if by == "supervisor" else "origin/main")
                run(self.pc, "git", "pull", "-q", "--ff-only")
                self.assertTrue(fs.save_state({"move_back_to": good, "applying": bad}))
                for lock in locks:
                    lock.touch()
                    old = lock.stat().st_mtime - fs.service_start.GIT_LOCK_S - 1
                    os.utime(lock, (old, old))
                self.assertIn(recover(), (0, True))
                self.assertEqual(self.head(), good)

    def test_an_update_whose_undo_cannot_be_recorded_is_not_applied(self):
        before = self.head()
        self.commit("other.txt", "x\n")
        state = {}
        with mock.patch.object(fs, "save_state", return_value=False), self.assertRaises(OSError):
            self.update(state)
        self.assertEqual((self.head(), state), (before, {}))

    def test_a_test_run_that_times_out_is_tried_again_and_later_less_often(self):
        before = self.head()
        target = self.commit("t_fast.py", PASS + "# slow\n")
        real, state = fs.run, {}

        def timed_out(cmd, timeout):
            if "unittest" in cmd:
                return subprocess.CompletedProcess(cmd, fs.TIMED_OUT, "", f"stopped after {timeout} s")
            return real(cmd, timeout)
        with mock.patch.object(fs, "run", timed_out), mock.patch.object(fs, "RETRY_S", 0):
            for attempt in range(1, fs.MAX_ATTEMPTS):
                self.update(state)
                self.assertEqual(self.head(), before)
                self.assertEqual((state["retrying"], state["attempts"]), (target, attempt))
                self.assertNotIn("rejected", state)
            for _ in range(2):                                  # the second is not due for RETRY_LATER_S
                self.update(state)
        self.assertEqual((state["retrying"], state["attempts"]), (target, fs.MAX_ATTEMPTS))
        self.assertGreater(state["retry_at"], fs.time.time() + fs.RETRY_LATER_S - 60)
        self.assertEqual(self.head(), before)
        health = json.loads((fs.WORK / "health-update.json").read_text(encoding="utf-8"))
        self.assertIn(f"failed {fs.MAX_ATTEMPTS} times", health["note"])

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

        def lock(folder, name="refresh.lock"):
            if name == "refresh.lock" and not stopped:
                raise fs.RefreshBusy("busy")
            return real(folder, name)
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
        # A stand-in fpl_refresh.py that runs until it is stopped; the pid file and service.log record it.
        with tempfile.TemporaryDirectory() as folder:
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


class ServiceLoop(unittest.TestCase):
    def serve_once(self, update):
        """Run serve until its first sleep with update_code on; returns (notes, watcher keep_running calls)."""
        notes, kept = [], []

        class Stop(Exception):
            pass

        def sleep(_seconds):
            raise Stop

        with mock.patch.object(fs, "lower_priority"), mock.patch.object(fs, "end_stale"), \
                mock.patch.object(fs, "write_pid"), mock.patch.object(fs.service_health.Heartbeat, "beat"), \
                mock.patch.object(fs, "saved_variables", return_value="g/WTF/Account/A/SavedVariables/F.lua"), \
                mock.patch.object(fs, "load_state", return_value={}), mock.patch.object(fs, "update", update), \
                mock.patch.object(fs, "note", notes.append), mock.patch.object(fs.time, "sleep", sleep), \
                mock.patch.object(fs.Watcher, "keep_running", lambda self, now: kept.append(now)), \
                mock.patch.object(fs.UsageMeter, "keep_reading"):
            with self.assertRaises(Stop):
                fs.serve()
        return notes, kept

    def test_a_failed_update_check_is_logged_and_the_watcher_kept_running(self):
        notes, kept = self.serve_once(mock.Mock(side_effect=RuntimeError("network down")))
        self.assertIn("Update check failed (RuntimeError): network down", notes)
        self.assertEqual(len(kept), 1)

    def test_an_update_check_runs_before_the_watcher_starts(self):
        order = []
        update = mock.Mock(side_effect=lambda dest, state, stop: order.append(("update", dest)))
        notes, kept = self.serve_once(update)
        self.assertEqual(order, [("update", Path("g/Interface/AddOns/ForeverProtLogger").resolve())])
        self.assertEqual(notes, ["Service started."])
        self.assertEqual(len(kept), 1)


    def test_an_update_to_the_service_code_returns_restart(self):
        stop = mock.Mock()
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (work / "service.pid").write_text("123", encoding="ascii")
        with mock.patch.object(fs, "WORK", work), mock.patch.object(fs, "lower_priority"), \
                mock.patch.object(fs, "end_stale"), mock.patch.object(fs, "write_pid"), \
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
    return github_checks.urllib.error.HTTPError("https://api.github.com/x", code, "error", {}, io.BytesIO(b"{}"))


class CiGate(unittest.TestCase):
    def setUp(self):
        # Windows drops empty Git config values when a mock clears the native environment.
        clear = self.enterContext(mock.patch.object(github_checks.os.environ, "clear", wraps=github_checks.os.environ.clear))
        self.addCleanup(clear.assert_not_called)

    URL = "https://github.com/Owner/Repo.git"
    REQUIRED = {"unittest", "lint"}

    def result(self, runs=None, error=None, required=REQUIRED):
        body = io.BytesIO(json.dumps({"check_runs": runs or []}).encode())
        opener = mock.MagicMock(side_effect=error) if error else mock.MagicMock(return_value=body)
        with mock.patch.object(github_checks.urllib.request, "urlopen", opener):
            return github_checks.ci_result(self.URL, "a" * 40, required), opener

    def test_a_remote_outside_github_has_no_ci_to_wait_for(self):
        self.assertIsNone(github_checks.ci_result("/tmp/origin.git", "a" * 40, None))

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
        with mock.patch.object(github_checks.urllib.request, "urlopen", opener), \
                mock.patch.object(github_checks.os, "environ", github_checks.os.environ.copy()), \
                mock.patch.object(github_checks.subprocess, "run", return_value=filled) as run:
            github_checks.os.environ.pop("FPL_GITHUB_TOKEN", None)
            self.assertIsNone(github_checks.ci_result(self.URL, "a" * 40, self.REQUIRED))
        self.assertEqual(run.call_args[0][0], ["git", "credential", "fill"])
        self.assertEqual(run.call_args.kwargs["env"]["GCM_INTERACTIVE"], "never")
        self.assertIsNone(opener.call_args_list[0][0][0].get_header("Authorization"))
        self.assertEqual(opener.call_args_list[1][0][0].get_header("Authorization"), "Bearer tok")

    def test_private_repository_without_a_credential_waits(self):
        opener = mock.MagicMock(side_effect=http_error(404))
        failed = subprocess.CompletedProcess([], 1, "", "no credential")
        with mock.patch.object(github_checks.urllib.request, "urlopen", opener), \
                mock.patch.object(github_checks.subprocess, "run", return_value=failed), \
                mock.patch.object(github_checks.os, "environ", {**github_checks.os.environ, "FPL_GITHUB_TOKEN": ""}):
            found = github_checks.ci_result(self.URL, "a" * 40, self.REQUIRED)
        self.assertIn("HTTP 404 without a login, and no GitHub credential", found)

    def test_token_from_the_environment_comes_first(self):
        with mock.patch.object(github_checks.os, "environ", {**github_checks.os.environ, "FPL_GITHUB_TOKEN": "env"}), \
                mock.patch.object(github_checks.subprocess, "run") as run:
            self.assertEqual(github_checks.github_token(), "env")
        run.assert_not_called()

    def test_every_page_of_check_runs_is_read(self):
        first = [dict(name=f"c{i}", status="completed", conclusion="success") for i in range(github_checks.CI_PAGE)]
        second = [dict(name=n, status="completed", conclusion="success") for n in self.REQUIRED]
        pages = [io.BytesIO(json.dumps({"check_runs": page}).encode()) for page in (first, second)]
        opener = mock.MagicMock(side_effect=pages)
        with mock.patch.object(github_checks.urllib.request, "urlopen", opener):
            self.assertIsNone(github_checks.ci_result(self.URL, "a" * 40, self.REQUIRED))
        self.assertIn("page=2", opener.call_args_list[1][0][0].full_url)


class TlsContext(unittest.TestCase):
    """GitHub's certificate is checked by the operating system's own verifier (truststore), which on Windows can
    fetch a trusted root the PC hasn't installed yet; Python's OpenSSL reads only the roots already installed."""

    def test_check_runs_passes_the_verifying_context(self):
        body = io.BytesIO(json.dumps({"check_runs": []}).encode())
        opener = mock.MagicMock(return_value=body)
        with mock.patch.object(github_checks.urllib.request, "urlopen", opener):
            github_checks.check_runs("Owner", "Repo", "a" * 40)
        context = opener.call_args.kwargs["context"]
        self.assertIsInstance(context, github_checks.ssl.SSLContext)
        self.assertEqual(context.verify_mode, github_checks.ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    def test_the_context_comes_from_truststore(self):
        import truststore   # pinned in requirements.lock
        self.assertIsInstance(github_checks.tls_context(), truststore.SSLContext)

    def test_without_truststore_the_standard_context_still_verifies(self):
        # The service's first check after a merge runs before it installs a lock that adds the package.
        with mock.patch.dict(sys.modules, {"truststore": None}):
            context = github_checks.tls_context()
        self.assertEqual(type(context), github_checks.ssl.SSLContext)
        self.assertEqual(context.verify_mode, github_checks.ssl.CERT_REQUIRED)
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

    def test_list_is_read_from_the_commit(self):
        shown = subprocess.CompletedProcess([], 0, "# comment\nunittest\n\nlint  # style\n", "")
        with mock.patch.object(fs, "git", return_value=shown) as git:
            self.assertEqual(fs.required_checks("b" * 40), {"unittest", "lint"})
        git.assert_called_once_with("show", "b" * 40 + ":.github/required-checks.txt")
        with mock.patch.object(fs, "git", return_value=subprocess.CompletedProcess([], 128, "", "")):
            self.assertIsNone(fs.required_checks("b" * 40))

    def test_the_installed_commit_list_counts_too(self):
        lists = {"a" * 40: {"unittest", "lint"}, "b" * 40: {"unittest"}}
        with mock.patch.object(fs, "required_checks", side_effect=lists.get):
            self.assertEqual(fs.checks_to_pass("a" * 40, "b" * 40), {"unittest", "lint"})
            self.assertEqual(fs.checks_to_pass("c" * 40, "b" * 40), {"unittest"})
            self.assertIsNone(fs.checks_to_pass("c" * 40, "d" * 40))


if __name__ == "__main__":
    unittest.main()
