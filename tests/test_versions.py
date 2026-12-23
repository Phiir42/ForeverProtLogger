"""pipeline/versions.py, service_launcher.py and locations.py: environments, versions, the launcher's choice and the
permission to publish. Git, virtual environments and processes are real; no package is downloaded.
tests/test_version_faults.py covers interruptions."""
import contextlib
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import locations, ownership, service_launcher as launcher, version_marks as marks, version_setup, versions

ROOT = Path(__file__).resolve().parents[1]
CHOICE = """import json, sys
from pathlib import Path
root = Path(__file__).resolve().parents[1]
home = Path((root / ".data-home").read_text())
(root.parent / "seen.json").write_text(json.dumps([sys.prefix, str(home), json.loads(Path(sys.argv[1]).read_text()),
                                                   sorted(p.name for p in (home / "inputs").iterdir()),
                                                   {p.name: p.read_text() for p in (home / "game").rglob("*.txt")}]))
verdict = (root / "verdict.txt").read_text().strip()
if verdict == "fail":
    print("FAILED (failures=1)", file=sys.stderr)       # as unittest ends
sys.exit(verdict != "pass")
"""


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def tree(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file() and not p.is_symlink()}


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.base = self.tmp / "a service"          # a space, as in many Windows account names
        self.base.mkdir()

    def version(self, name, *names):
        folder = self.base / "versions" / name
        (folder / "code").mkdir(parents=True)
        for mark in names:
            marks.put_mark(folder, mark, "env" if mark == "ready" else "")
        return folder


class Interrupted(Folder):
    def test_launcher_can_read_settings_written_with_a_byte_order_mark(self):
        path = self.base / "settings.json"
        path.write_text(json.dumps({"home": str(self.tmp)}), encoding="utf-8-sig")
        self.assertEqual(launcher.stopped_file(self.base), self.tmp / "inputs" / "auto" / "versions-stopped")

    def test_interrupted_git_initialization_can_retry_once_the_lock_is_stale(self):
        repo = versions.repository(self.base)
        repo.mkdir()
        lock = repo / "config.lock"
        lock.touch()
        settings = versions.Settings(self.tmp, "unused", "master")
        failure = subprocess.CompletedProcess([], 1, "", "locked")
        success = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(versions, "call", return_value=failure):
            with self.assertRaises(versions.Failed):
                versions.fetch(self.base, settings)
            self.assertTrue(lock.exists())
        os.utime(lock, (1, 1))
        with mock.patch.object(versions, "call", side_effect=[failure, success, success,
                               subprocess.CompletedProcess([], 0, "abc", "")]):
            self.assertEqual(versions.fetch(self.base, settings), "abc")
            self.assertFalse(lock.exists())


class Environments(Folder):
    def lock(self, text="# nothing\n"):
        path = self.tmp / "requirements.lock"
        path.write_text(text, encoding="utf-8", newline="")
        return path

    def test_one_environment_is_shared_and_never_changed(self):
        first = versions.environment(self.base, self.lock())
        before = tree(first)
        self.assertEqual(versions.environment(self.base, self.lock("# nothing\r\n")), first)      # a Windows checkout

        # An installation that ended before its last step.
        (first / versions.COMPLETE).rename(self.tmp / "kept.json")
        second = versions.environment(self.base, self.lock())
        self.assertNotEqual(second, first)
        (self.tmp / "kept.json").rename(first / versions.COMPLETE)
        self.assertEqual({k: v for k, v in tree(first).items() if "__pycache__" not in k},
                         {k: v for k, v in before.items() if "__pycache__" not in k})

        # Another package than the ones it was finished with.
        site = next(second.rglob("site-packages"))
        (site / "extra-1.0.dist-info").mkdir()
        (site / "extra-1.0.dist-info" / "METADATA").write_text("Metadata-Version: 2.1\nName: extra\nVersion: 1.0\n")
        self.assertEqual(versions.environment(self.base, self.lock()), first)

        # A file of a package is damaged or gone, for instance after a virus scanner took it.
        module = next(first.rglob("pip/_internal/commands/download.py"))
        text = module.read_bytes()
        for damage in (lambda: module.write_bytes(b""), module.unlink):
            damage()
            self.assertFalse(versions.usable(first, versions.identity(versions.interpreter(), self.base)))
            module.write_bytes(text)
        self.assertEqual(versions.environment(self.base, self.lock()), first)

        # Its Python is gone, for instance after Windows Python was removed.
        python = versions.env_python(first)
        python.unlink()
        third = versions.environment(self.base, self.lock())
        self.assertNotIn(third, (first, second))

    def test_another_python_or_platform_gets_its_own(self):
        with mock.patch.object(versions, "call", return_value=subprocess.CompletedProcess([], 0, "", "")) as call, \
                mock.patch.object(versions, "identity", side_effect=["cpython 3.11.9 win-amd64 cp311"]):
            one = versions.environment(self.base, self.lock())
            with mock.patch.object(versions, "identity", side_effect=["cpython 3.11.10 win-amd64 cp311"]):
                two = versions.environment(self.base, self.lock())
            with mock.patch.object(versions, "identity", side_effect=["cpython 3.11.9 win-arm64 cp311"]):
                three = versions.environment(self.base, self.lock())
        self.assertEqual(len({path.name[:12] for path in (one, two, three)}), 3)
        self.assertTrue(all("--require-hashes" in c.args[0] for c in call.call_args_list if "install" in c.args[0]))

    def test_a_failed_install_is_not_used(self):
        with self.assertRaisesRegex(versions.Failed, "pip install"):
            versions.environment(self.base, self.lock("no-such-package-here==1.0 --hash=sha256:" + "0" * 64 + "\n"))
        self.assertEqual([p.exists() for p in (self.base / "env").glob(f"*/{versions.COMPLETE}")], [])


@unittest.skipUnless(shutil.which("git"), "needs git")
class Install(Folder):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(tmp.cleanup)
        (Path(tmp.name) / versions.LOCK).write_text("# nothing\n", encoding="utf-8", newline="")
        versions.environment(Path(tmp.name), Path(tmp.name) / versions.LOCK)
        cls.template = Path(tmp.name) / "env"

    def setUp(self):
        super().setUp()
        shutil.copytree(self.template, self.base / "env", symlinks=True)
        self.origin, self.dev, self.home = self.tmp / "origin.git", self.tmp / "dev", self.tmp / "home"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(self.tmp, "clone", "-q", str(self.origin), str(self.dev))
        git(self.dev, "checkout", "-q", "-b", "main")
        (self.home / "inputs" / "sv-pinned").mkdir(parents=True)
        (self.home / "inputs" / "sv-pinned" / "ForeverProtLogger.lua").write_text("x")
        (self.home / "inputs" / "private.json").write_text("{}")
        self.settings = versions.Settings(self.home, str(self.origin), "main")
        self.first = self.commit("pass")

    def commit(self, verdict):
        (self.dev / "pipeline").mkdir(exist_ok=True)
        (self.dev / "pipeline" / "install_tests.py").write_text(CHOICE)
        (self.dev / "verdict.txt").write_text(verdict)
        (self.dev / ".gitignore").write_text(".data-home*\n")
        (self.dev / versions.LOCK).write_text("# nothing\n", newline="")
        git(self.dev, "add", "-A")
        git(self.dev, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", verdict)
        git(self.dev, "push", "-q", "origin", "main")
        return git(self.dev, "rev-parse", "HEAD")

    def test_a_version_is_tested_on_copies_and_then_given_the_data(self):
        before = tree(self.home)
        self.assertEqual(versions.fetch(self.base, self.settings), self.first)
        logs = {folder: self.tmp / folder for folder in ("combat_logs_dir", "combat_log_archive")}
        for folder in logs.values():
            folder.mkdir()
            (folder / "WoWCombatLog-122126_200000.txt").write_text("a log that no test reads")
        kept = {folder: (path / f"{'x-' * (folder != 'combat_logs_dir')}{versions.TEST_LOG}") for folder, path in logs.items()}
        for name, path in kept.items():
            path.write_text(name)
        with mock.patch.object(versions.game_paths, "configured", return_value={"paths": {k: str(v) for k, v in logs.items()}}):
            version = versions.install(self.base, self.first, ["a.py"], self.settings, [])
        prefix, home, changed, seen, copied = json.loads((version / "seen.json").read_text())
        self.assertEqual(copied, {path.name: name for name, path in kept.items()})
        env = self.base / "env" / (version / "marks" / "ready").read_text()
        self.assertEqual((Path(prefix), changed, seen), (env, ["a.py"], ["auto", "sv-pinned"]))
        self.assertEqual(Path(home), version / "test-home")
        self.assertFalse((version / "test-home").exists())
        self.assertEqual(locations.home(version / "code"), self.home)
        self.assertFalse(locations.publisher(version / "code"))         # it was never started
        self.assertEqual(tree(self.home), before)
        self.assertEqual(launcher.python(self.base, version), versions.env_python(env))
        self.assertEqual(git(version / "code", "remote", "get-url", "origin"), str(self.origin))
        self.assertEqual(versions.wait_reason(self.base, self.first, time.time()), "installed")

        bad = self.commit("fail")
        versions.fetch(self.base, self.settings)
        with self.assertRaises(versions.Rejected):
            versions.install(self.base, bad, None, self.settings, [])
        self.assertEqual(versions.wait_reason(self.base, bad, time.time() + 10 ** 7), "rejected")
        self.assertEqual(marks.pick(self.base, time.time()), version)
        self.assertEqual(len(list((self.base / "env").iterdir())), 1)
        marks.put_mark(version, "confirmed")
        versions.clean(self.base, version)
        rejected = versions.versions(self.base)[0]
        self.assertFalse((rejected / "code").exists())
        self.assertEqual(versions.wait_reason(self.base, bad, time.time()), "rejected")
        self.assertIsNone(versions.damage(version))
        (version / "code" / "verdict.txt").write_text("changed")
        self.assertIn("verdict.txt", versions.damage(version))

    def test_a_damaged_repository_is_made_again(self):
        versions.fetch(self.base, self.settings)
        repo = versions.repository(self.base)
        for path in (repo / "objects").rglob("*"):
            if path.is_file():
                path.chmod(0o600)
                path.write_bytes(b"")
        second = self.commit("pass")
        self.assertEqual(versions.fetch(self.base, self.settings), second)
        (repo / "HEAD").unlink()
        self.assertEqual(versions.fetch(self.base, self.settings), second)

    def test_a_damaged_object_and_a_lock_that_git_left_hold_back_no_update(self):
        """A fetch goes on without noticing a damaged file of the code, and a lock file stops every later one."""
        versions.fetch(self.base, self.settings)
        repo = versions.repository(self.base)
        blob = git(repo, "rev-parse", f"{self.first}:verdict.txt")
        for damage in (lambda path: path.unlink(), lambda path: path.write_bytes(bytes(40))):
            path = repo / "objects" / blob[:2] / blob[2:]
            path.chmod(0o600)
            damage(path)
            self.assertEqual(versions.fetch(self.base, self.settings), self.first)
            with self.assertRaises(versions.Failed):
                versions.install(self.base, self.first, None, self.settings, [])
            self.assertEqual(versions.fetch(self.base, self.settings), self.first)
            versions.install(self.base, self.first, None, self.settings, [])
        lock, real = repo / "refs" / "heads" / "main.lock", versions.git

        def newer(cwd, *args):
            """Git 2.54 calls every lock file there a damaged branch, 2.43 and 2.56 don't."""
            return versions.Run(args, 8, "", "badRefContent") if args[0] == "fsck" and lock.exists() else real(cwd, *args)
        for asked in (real, newer):
            with self.subTest(asked.__name__), mock.patch.object(versions, "git", asked):
                newest = self.commit("pass")
                lock.write_text("")
                (repo / "mine").touch()
                with self.assertRaisesRegex(versions.Failed, "fetch failed"):
                    versions.fetch(self.base, self.settings)
                self.assertTrue((repo / "mine").exists())                   # a git command that runs now can hold the lock
                os.utime(lock, (time.time() - versions.GIT_LIMIT_S - 60,) * 2)
                self.assertEqual(versions.fetch(self.base, self.settings), newest)

    def test_a_repository_above_the_service_folder_is_left_alone(self):
        """Git takes one from the folders above when the repository it was started in is damaged. A fetch then changed that
        one's branch, and the damage was never found."""
        git(self.tmp, "init", "-q", "-b", "other")
        versions.fetch(self.base, self.settings)
        (versions.repository(self.base) / "HEAD").write_text("")
        self.assertEqual(versions.fetch(self.base, self.settings), self.first)
        self.assertEqual(git(self.tmp, "for-each-ref"), "")
        self.assertEqual(git(versions.repository(self.base), "rev-parse", "main"), self.first)

    def test_a_run_of_the_tests_without_a_result_is_tried_again(self):
        """Only unittest's own result rejects a commit. The run can also be ended from outside or not start at all."""
        killed = self.commit("killed")
        versions.fetch(self.base, self.settings)
        with self.assertRaisesRegex(versions.Failed, "exit code 1 before their result"):
            versions.install(self.base, killed, None, self.settings, [])
        with mock.patch.object(versions, "env_python", lambda env: env / "gone"), \
                mock.patch.object(versions, "environment", return_value=self.base / "env" / "x"), \
                self.assertRaisesRegex(versions.Failed, f"exit code {versions.NOT_STARTED} before"):
            versions.install(self.base, killed, None, self.settings, [])
        self.assertEqual(versions.wait_reason(self.base, killed, time.time()), "retry later")
        self.assertIsNone(versions.wait_reason(self.base, killed, time.time() + versions.RETRY_S + 60))

    def test_attempts_wait_and_numbers_are_not_used_again(self):
        versions.fetch(self.base, self.settings)
        with mock.patch.object(versions, "environment", side_effect=versions.Failed("no network")):
            for tried in range(1, 4):
                with self.assertRaises(versions.Failed):
                    versions.install(self.base, self.first, None, self.settings, [])
                now = time.time() + 1
                self.assertEqual(versions.wait_reason(self.base, self.first, now), "retry later")
                later = versions.wait_reason(self.base, self.first, now + versions.RETRY_S + 60)
                self.assertEqual(later, None if tried < 3 else "retry later")
        running = versions.install(self.base, self.first, None, self.settings, [])
        self.assertEqual(marks.number(running), 4)
        versions.clean(self.base, running)
        self.assertEqual([marks.number(v) for v in marks.versions(self.base)], [4, 3, 2, 1])


class Clean(Folder):
    def test_what_is_kept(self):
        for name, names in (("0001-aaaaaaaaaaaa", ("ready", "confirmed")), ("0002-bbbbbbbbbbbb", ("ready", "confirmed")), ("0003-cccccccccccc", ("rejected",)),
                            ("0004-dddddddddddd", ("ready", "confirmed")), ("0005-eeeeeeeeeeee", ()), ("0006-ffffffffffff", ("ready", "start-1"))):
            self.version(name, *names)
        for env in ("env", "old"):
            (self.base / "env" / env).mkdir(parents=True)
        versions.clean(self.base, self.base / "versions" / "0004-dddddddddddd")
        kept = [v.name for v in marks.versions(self.base) if (v / "code").exists()]
        self.assertEqual(kept, ["0006-ffffffffffff", "0004-dddddddddddd", "0002-bbbbbbbbbbbb"])
        self.assertEqual([p.name for p in (self.base / "env").iterdir()], ["env"])
        self.assertEqual(len(marks.versions(self.base)), 6)


class Choice(Folder):
    def pick(self, after=0.0):
        found = marks.pick(self.base, time.time() + after)
        return found and found.name

    def test_the_newest_version_that_may_run(self):
        self.assertIsNone(self.pick())
        self.version("0001-aaaaaaaaaaaa", "ready", "confirmed")
        two = self.version("0002-bbbbbbbbbbbb", "ready", "confirmed")
        self.version("0003-cccccccccccc", "rejected")
        self.version("0004-dddddddddddd")
        self.version("0009-eeeeeeeeeeee", "ready", "removed")
        self.assertEqual(self.pick(), "0002-bbbbbbbbbbbb")
        ten = self.version("0010-ffffffffffff", "ready", "start-1", "start-2")
        self.assertEqual(self.pick(), "0010-ffffffffffff")                 # by number, not by the order of the letters
        marks.put_mark(ten, "start-3")
        self.assertEqual(self.pick(), "0002-bbbbbbbbbbbb")
        self.assertEqual(self.pick(marks.REST_S + 1), "0010-ffffffffffff")
        marks.put_mark(two, "resting")
        self.assertEqual(self.pick(), "0001-aaaaaaaaaaaa")
        marks.put_mark(self.base / "versions" / "0001-aaaaaaaaaaaa", "resting")
        self.assertEqual(self.pick(), "0002-bbbbbbbbbbbb")                 # all rest: the one whose rest began first
        now = time.time()
        for version, began in ((two, now), (self.base / "versions" / "0001-aaaaaaaaaaaa", now - 5)):
            os.utime(version / "marks" / "resting", (began, began))
        self.assertEqual(self.pick(), "0001-aaaaaaaaaaaa")

    def test_a_mark_with_a_time_just_ahead_of_the_clock_counts(self):
        """Windows can give a new file a time that is later than the clock read after it."""
        self.version("0001-aaaaaaaaaaaa", "ready", "confirmed")
        two = self.version("0002-bbbbbbbbbbbb", "ready", "start-1", "start-2", "start-3")
        for ahead, chosen in ((1, "0001-aaaaaaaaaaaa"), (3600, "0002-bbbbbbbbbbbb")):        # an hour ahead: the clock was set back
            os.utime(two / "marks" / "start-3", (time.time() + ahead,) * 2)
            self.assertEqual(self.pick(), chosen)

    def test_the_launcher_ends_when_the_installer_stopped_the_versions(self):
        self.version("0001-aaaaaaaaaaaa", "ready", "confirmed")
        with self.assertRaises(SystemExit) as end:
            launcher.Launcher(self.base, wait=lambda s: None, run=lambda base, v: (marks.STOPPED, 0)).once()
        self.assertEqual(end.exception.code, 0)

    def launcher(self, works=()):
        """A launcher whose versions fail at once, except the named ones, and the names it started."""
        home = self.base / "home"
        (home / "inputs" / "auto").mkdir(parents=True, exist_ok=True)
        (home / "pipeline").mkdir(exist_ok=True)
        (home / "pipeline" / "fpl_service.py").write_text("raise SystemExit('must not run')")
        (self.base / "settings.json").write_text(json.dumps(dict(home=str(home), update=True)), encoding="utf-8")
        self.problem, ran = home / "inputs" / "auto" / marks.PROBLEM, []

        def run(base, version):
            ran.append(version.name)
            return (1, marks.STEADY_S) if version.name in works else (1, 0)
        return launcher.Launcher(self.base, wait=lambda s: None, run=run), ran

    def test_a_first_version_that_never_starts_is_reported_and_tried_again_later(self):
        """A move that a restart cut short: no installer is left to put the old task back, and the launcher starts nothing
        from the checkout, whose commit nobody checked."""
        self.version("0001-aaaaaaaaaaaa", "ready")
        one, ran = self.launcher()
        (self.base / "start.log").write_text("No module named yaml")
        with mock.patch.object(launcher.subprocess, "run") as other, mock.patch.object(launcher.subprocess, "Popen") as more:
            for _ in range(marks.MAX_STARTS + 2):
                self.assertFalse(len(ran) < marks.MAX_STARTS and self.problem.exists())
                one.once()
            self.assertEqual(ran, ["0001-aaaaaaaaaaaa"] * marks.MAX_STARTS)
            self.assertIn("No module named yaml", self.problem.read_text(encoding="utf-8"))
            self.assertIn("install-refresh-task.ps1' -Rollback", self.problem.read_text(encoding="utf-8"))
            with mock.patch.object(time, "time", return_value=time.time() + marks.REST_S + 60):
                one.once()
            other.assert_not_called()
            more.assert_not_called()
        self.assertEqual(ran[-1], "0001-aaaaaaaaaaaa")
        self.assertEqual({p.name for p in self.problem.parent.iterdir()}, {marks.PROBLEM})      # nobody's right to publish changed

    def test_versions_that_worked_take_turns_when_none_starts(self):
        self.version("0001-aaaaaaaaaaaa", "ready", "confirmed", "proven")
        self.version("0002-bbbbbbbbbbbb", "ready", "confirmed")
        one, ran = self.launcher()
        clock = [time.time()]
        with mock.patch.object(time, "time", side_effect=lambda: clock[0]):
            for _ in range(marks.MAX_STARTS * 4):
                one.once()
                clock[0] += 60
        three = marks.MAX_STARTS
        self.assertEqual(ran[:three * 2], ["0002-bbbbbbbbbbbb"] * three + ["0001-aaaaaaaaaaaa"] * three)
        self.assertEqual(set(ran[three * 2:]), {"0001-aaaaaaaaaaaa", "0002-bbbbbbbbbbbb"})
        self.assertTrue(self.problem.exists())

    def test_the_only_version_that_worked_is_tried_on_and_reported(self):
        self.version("0001-aaaaaaaaaaaa", "ready", "confirmed", "proven")
        one, ran = self.launcher()
        with mock.patch.object(launcher.subprocess, "Popen") as other:
            for _ in range(marks.MAX_STARTS * 2):
                self.assertEqual(self.problem.exists(), len(ran) > marks.MAX_STARTS)
                one.once()
            other.assert_not_called()
        self.assertEqual(ran, ["0001-aaaaaaaaaaaa"] * marks.MAX_STARTS * 2)
        self.assertEqual({p.name for p in self.problem.parent.iterdir()}, {marks.PROBLEM})

    def test_an_earlier_version_that_works_runs_without_a_report(self):
        self.version("0001-aaaaaaaaaaaa", "ready", "confirmed", "proven")
        self.version("0002-bbbbbbbbbbbb", "ready", "confirmed")
        one, ran = self.launcher(works=("0001-aaaaaaaaaaaa",))
        for _ in range(marks.MAX_STARTS + 2):
            one.once()
        self.assertEqual(ran, ["0002-bbbbbbbbbbbb"] * marks.MAX_STARTS + ["0001-aaaaaaaaaaaa"] * 2)
        self.assertFalse(self.problem.exists())

    def test_a_version_with_damaged_marks_gives_way(self):
        self.version("0001-aaaaaaaaaaaa", "ready", "confirmed")
        two = self.version("0002-bbbbbbbbbbbb", "ready", "confirmed")
        (two / "marks" / "ready").write_bytes(b"\xff\xfe\xff")
        ran = []

        def run(base, version):
            launcher.python(base, version)
            ran.append(version.name)
            return 1, 0
        one = launcher.Launcher(self.base, wait=lambda s: None, run=run)
        for _ in range(launcher.MAX_STARTS + 1):
            one.once()
        self.assertEqual(ran, ["0001-aaaaaaaaaaaa"])

    def test_a_mark_that_can_not_be_read_now_starts_nothing(self):
        """A guess could start a version that was rejected or rests. The launcher asks again a minute later."""
        answer = os.stat
        self.version("0001-aaaaaaaaaaaa", "ready", "confirmed")
        for number, names in enumerate((("confirmed", "rejected"), ("confirmed", "resting"), ("start-1", "start-2", "start-3")), 2):
            self.version(f"000{number}-bbbbbbbbbbbb", "ready", *names)
            one, ran = self.launcher()
            unread = {names[-1]}

            def run(_base, version):
                ran.append(version.name)
                if unread:
                    raise RuntimeError("started on a guess")
                return 1, 0

            def stat(path, *args, **named):
                if Path(os.fsdecode(path)).name in unread:
                    raise PermissionError(13, "in use")
                return answer(path, *args, **named)

            def later(_seconds):
                unread.clear()
                raise KeyboardInterrupt
            with self.subTest(names[-1]), mock.patch.object(os, "stat", stat), \
                    mock.patch.object(sys, "argv", ["x", str(self.base)]), mock.patch.object(launcher.time, "sleep", later), \
                    mock.patch.object(launcher, "Launcher", lambda base: one), mock.patch.object(one, "run", run):
                self.assertRaises(KeyboardInterrupt, launcher.main)
                self.assertEqual(ran, [])
                self.assertFalse(self.problem.exists())
                one.once()
                self.assertEqual(ran, ["0001-aaaaaaaaaaaa"])

    def test_the_service_hears_what_the_launcher_passes_over(self):
        self.version("0001-aaaaaaaaaaaa", "ready", "confirmed")
        two = self.version("0002-bbbbbbbbbbbb", "ready")
        seen = []
        one = launcher.Launcher(self.base, wait=lambda s: None,
                                run=lambda base, v: (seen.append(marks.skipped(base, time.time())), (1, 0))[1])
        with mock.patch.object(os, "environ", os.environ.copy()), mock.patch.object(launcher, "put_mark", side_effect=OSError("denied")):
            one.once()
            one.once()
        self.assertEqual(seen, [(two,)])

    def mixed_retries(self, refused, *, persistent=False):
        old = self.version("0001-aaaaaaaaaaaa", "ready", "confirmed")
        new = self.version("0002-bbbbbbbbbbbb", "ready")
        if refused == "resting":
            marks.put_mark(new, "confirmed")
        one, ran = self.launcher()
        clock = time.time()
        failures = []

        def write(version, mark):
            if version == new and mark == refused and (persistent or not failures):
                failures.append(mark)
                raise PermissionError("blocked")
            marks.put_mark(version, mark)
            os.utime(version / "marks" / mark, (clock, clock))

        with mock.patch.object(launcher, "put_mark", side_effect=write), mock.patch.object(time, "time", side_effect=lambda: clock):
            for _ in range(marks.MAX_STARTS * 5):
                one.once()
                clock += 60
        self.assertTrue(failures)
        return old, new, ran

    def test_a_refused_trial_retries_when_the_confirmed_service_fails(self):
        old, new, ran = self.mixed_retries("start-1")
        self.assertEqual(ran[:marks.MAX_STARTS + 1], [old.name] * marks.MAX_STARTS + [new.name])
        self.assertTrue(marks.marked(new, "start-1"))

    def test_a_persistent_trial_refusal_still_runs_the_resting_service(self):
        old, new, ran = self.mixed_retries("start-1", persistent=True)
        self.assertGreaterEqual(len(ran), marks.MAX_STARTS * 3)
        self.assertEqual(set(ran), {old.name})
        self.assertFalse(marks.marked(new, "start-1"))

    def test_a_refused_rest_takes_turns_with_a_written_rest(self):
        old, new, ran = self.mixed_retries("resting")
        self.assertEqual(ran[:marks.MAX_STARTS * 2], [new.name] * marks.MAX_STARTS + [old.name] * marks.MAX_STARTS)
        self.assertEqual(set(ran[marks.MAX_STARTS * 2:]), {old.name, new.name})

    def test_clock_correction_releases_a_refused_start(self):
        self.mixed_retries_after_clock_change("start-1")

    def test_clock_correction_releases_a_refused_rest(self):
        self.mixed_retries_after_clock_change("resting")

    def mixed_retries_after_clock_change(self, refused):
        old = self.version("0001-aaaaaaaaaaaa", "ready", "confirmed")
        new = self.version("0002-bbbbbbbbbbbb", "ready")
        confirmed = refused == "resting"
        if confirmed:
            marks.put_mark(new, "confirmed")
        one, ran = self.launcher()
        now = time.time()
        with mock.patch.object(time, "time", return_value=now), mock.patch.object(launcher, "put_mark", side_effect=PermissionError):
            for _ in range(marks.MAX_STARTS if confirmed else 1):
                one.once()
        self.assertIn(new, one.skip)
        with mock.patch.object(time, "time", return_value=now - 5 * 3600):
            one.once()
        self.assertEqual(ran[-1], new.name)
        self.assertNotIn(new, one.skip)
        self.assertNotIn(old.name, ran)

    def test_clock_boundaries_match_for_the_launcher_service_and_disk(self):
        new = self.version("0002-bbbbbbbbbbbb", "ready", "confirmed")
        old = self.version("0001-aaaaaaaaaaaa", "ready", "confirmed")
        now = int(time.time())
        until = now + marks.REST_S
        with mock.patch.dict(os.environ, {marks.SKIP: f"{new.name}={until}"}):
            for offset, waiting in ((-5 * 3600, False), (-marks.AHEAD_S, True), (0, True),
                                    (marks.REST_S - 1, True), (marks.REST_S, False), (5 * 3600, False)):
                at = now + offset
                self.assertEqual(new in marks.skipped(self.base, at), waiting)
                self.assertEqual(marks.pick(self.base, at, deferred={new: until}), old if waiting else new)
                path = new / "marks" / "resting"
                marks.put_mark(new, "resting")
                os.utime(path, (now, now))
                self.assertEqual(marks.recent(path, at), waiting)
                path.unlink()

    def test_a_refused_rest_still_retries_the_only_confirmed_version(self):
        version = self.version("0001-aaaaaaaaaaaa", "ready", "confirmed")
        one, ran = self.launcher()
        with mock.patch.object(launcher, "put_mark", side_effect=PermissionError("blocked")):
            for _ in range(8):
                one.once()
        self.assertEqual(ran, [version.name] * 8)
        self.assertTrue(self.problem.exists())

    def test_a_refused_first_mark_retries_after_a_wait_without_starting_unrecorded(self):
        version = self.version("0001-aaaaaaaaaaaa", "ready")
        one, ran = self.launcher()
        one.wait = mock.Mock()
        with mock.patch.object(launcher, "put_mark", side_effect=PermissionError("blocked")):
            for _ in range(3):
                one.once()
        self.assertFalse(ran)
        one.wait.assert_called_with(launcher.WAIT_S)
        one.once()
        self.assertEqual(ran, [version.name])
        self.assertTrue(marks.marked(version, "start-1"))
        self.assertNotIn(version, marks.skipped(self.base, time.time()))

    def test_a_skipped_version_is_still_checked_before_retry(self):
        version = self.version("0001-aaaaaaaaaaaa", "ready", "confirmed")
        one, ran = self.launcher()
        with mock.patch.object(launcher, "put_mark", side_effect=PermissionError("blocked")):
            for _ in range(marks.MAX_STARTS):
                one.once()
        marks.put_mark(version, "removed")
        one.once()
        self.assertEqual(len(ran), marks.MAX_STARTS)

    def test_two_unwritable_rests_do_not_starve_the_older_version(self):
        old = self.version("0001-aaaaaaaaaaaa", "ready", "confirmed")
        new = self.version("0002-bbbbbbbbbbbb", "ready", "confirmed")
        one, ran = self.launcher()
        clock = time.time()
        with mock.patch.object(launcher, "put_mark", side_effect=PermissionError("blocked")), \
                mock.patch.object(time, "time", side_effect=lambda: clock):
            for _ in range(marks.MAX_STARTS * 4):
                one.once()
                clock += 60
        self.assertEqual(ran, ([new.name] * marks.MAX_STARTS + [old.name] * marks.MAX_STARTS) * 2)

    def test_a_start_that_can_not_be_recorded_does_not_happen(self):
        self.version("0001-aaaaaaaaaaaa", "ready", "confirmed")
        self.version("0002-bbbbbbbbbbbb", "ready")
        ran = []
        one = launcher.Launcher(self.base, wait=lambda s: None, run=lambda base, v: (ran.append(v.name), (1, 0))[1])
        with mock.patch.object(launcher, "put_mark", side_effect=OSError("disk full")):
            one.once()
            one.once()
        self.assertEqual(ran, ["0001-aaaaaaaaaaaa"])

    def test_one_launcher_and_one_service(self):
        with marks.only_one(self.base / "x.lock"), self.assertRaises(BlockingIOError):
            with marks.only_one(self.base / "x.lock"):
                pass
        with marks.only_one(self.base / "x.lock"):
            self.assertEqual(marks.holder(self.base / "x.lock"), os.getpid())

    def test_a_launcher_waits_for_the_one_before_to_end(self):
        """Windows calls a stopped task ended while its process is still there. A launcher that gave up then left none, because
        Windows starts a task again only at the next logon."""
        self.version("0001-aaaaaaaaaaaa", "ready")
        (self.base / "settings.json").write_text(json.dumps({"home": str(self.tmp)}), encoding="utf-8")
        with mock.patch.object(sys, "argv", ["x", str(self.base)]), mock.patch.object(launcher, "WAIT_S", 0.05), \
                mock.patch.object(launcher.Launcher, "once", mock.Mock(side_effect=KeyboardInterrupt)) as run:
            for patience in (30, 0.2):                  # the second gives up on the lock a few times and goes on asking
                before = marks.only_one(self.base / "launcher.lock")
                before.__enter__()
                ended = threading.Timer(1.0, before.__exit__, (None, None, None))
                ended.start()
                with mock.patch.object(launcher, "LOCK_WAIT_S", patience):
                    self.assertRaises(KeyboardInterrupt, launcher.main)
                self.assertFalse(ended.is_alive())
        self.assertEqual(run.call_count, 2)

    def test_a_real_return_survives_a_refused_first_read_and_any_clock_change(self):
        self.version("0001-aaaaaaaaaaaa", "ready")
        home = self.tmp / "home"
        (home / "inputs" / "auto").mkdir(parents=True)
        (self.base / "settings.json").write_text(json.dumps({"home": str(home)}), encoding="utf-8")
        stopped = launcher.stopped_file(self.base)
        publisher = stopped.with_name("publisher")
        began = int(time.time())
        read = launcher.returned
        for shift, active in itertools.product((-18000, -45, 0, 45, 18000), (False, True)):
            stopped.write_text("previous")
            publisher.write_text("previous owner")
            clock = began

            def refuse(base):
                nonlocal clock
                if clock == began:
                    clock += 60 + shift
                    if not active:
                        stopped.write_text("returned twice")
                    os.utime(stopped, (began + 20 + shift,) * 2)
                    raise PermissionError("busy")
                return read(base)

            reply = subprocess.CompletedProcess([], 0, b"launcher" if active else b"checkout")
            with self.subTest(shift=shift, active=active), mock.patch.object(sys, "argv", ["x", str(self.base)]), \
                    mock.patch.object(launcher, "returned", side_effect=refuse), mock.patch.object(time, "sleep"), \
                    mock.patch.object(time, "time", side_effect=lambda: clock), \
                    mock.patch.object(subprocess, "run", return_value=reply), \
                    mock.patch.object(launcher.Launcher, "once", side_effect=SystemExit) as run:
                with contextlib.suppress(SystemExit):
                    launcher.main()
                self.assertEqual((run.called, stopped.exists(), publisher.exists()), (active, not active, not active))

    def test_uncertain_task_ownership_cannot_remove_a_return(self):
        self.version("0001-aaaaaaaaaaaa", "ready")
        home = self.tmp / "home"
        (home / "inputs" / "auto").mkdir(parents=True)
        (self.base / "settings.json").write_text(json.dumps({"home": str(home)}), encoding="utf-8")
        stopped = launcher.stopped_file(self.base)
        stopped.write_text("returned")
        replies = [PermissionError(), subprocess.TimeoutExpired("query", 15), subprocess.CompletedProcess([], 1, b"launcher"),
                   subprocess.CompletedProcess([], 0, b""), subprocess.CompletedProcess([], 0, b"checkout")]
        with mock.patch.object(sys, "argv", ["x", str(self.base), "test task"]), mock.patch.object(time, "sleep"), \
                mock.patch.object(subprocess, "run", side_effect=replies) as query, \
                mock.patch.object(launcher.Launcher, "once", side_effect=SystemExit) as run:
            with contextlib.suppress(SystemExit):
                launcher.main()
            run.assert_not_called()
            self.assertEqual(query.call_count, len(replies))
            env = query.call_args.kwargs["env"]
            self.assertEqual(env["FPL_TASK"], "test task")
            self.assertEqual(env["FPL_ACTION"], f'-E -s "{Path(launcher.__file__).resolve()}" "{self.base.resolve()}" "test task"')
            self.assertEqual(stopped.read_text(), "returned")

    def test_no_refused_read_ends_the_launcher(self):
        """At the logon a virus scanner can hold any of its files for a moment. Nothing starts a launcher that ended. When
        the PC is given back meanwhile, the launcher leaves it."""
        self.version("0001-aaaaaaaaaaaa", "ready")
        home = self.tmp / "home"
        (home / "inputs" / "auto").mkdir(parents=True)
        settings, stopped = self.base / "settings.json", home / "inputs" / "auto" / locations.STOPPED
        settings.write_text(json.dumps({"home": str(home)}), encoding="utf-8")
        real = Path.read_text, Path.stat, os.open
        for returned, name in itertools.product((False, True), ("settings.json", locations.STOPPED, "versions", "launcher.lock",
                                                                "publish.lock")):
            stopped.write_text("1")
            os.utime(stopped, (time.time() - 60,) * 2)
            left = [4]

            def refuse(call):
                def refused(path, *args, **kwargs):
                    if os.path.basename(path) == name and left[0]:
                        left[0] -= 1
                        if returned and left[0] == 1:
                            time.sleep(0.05)
                            stopped.write_text("2")
                        raise PermissionError(13, "in use", str(path))
                    return call(path, *args, **kwargs)
                return refused
            reply = subprocess.CompletedProcess([], 0, b"checkout" if returned else b"launcher")
            with self.subTest(name, returned=returned), mock.patch.object(sys, "argv", ["x", str(self.base)]), \
                    mock.patch.object(subprocess, "run", return_value=reply), \
                    mock.patch.multiple(launcher, WAIT_S=0.05, LOCK_WAIT_S=0), \
                    mock.patch.object(Path, "read_text", refuse(real[0])), mock.patch.object(Path, "stat", refuse(real[1])), \
                    mock.patch.object(os, "open", refuse(real[2])), \
                    mock.patch.object(launcher.Launcher, "once", side_effect=SystemExit) as run:
                with contextlib.suppress(SystemExit):
                    launcher.main()
                self.assertEqual((left[0], run.call_count, stopped.exists()), (0, not returned, returned))
                self.assertEqual((self.base / "launcher.log").read_text(encoding="utf-8").count(f"{name}'. The launcher tries again"), 1 + returned)


class Processes(Folder):
    def service(self, text):
        version = self.version("0001-aaaaaaaaaaaa", "ready")
        script = version / launcher.SCRIPT
        script.parent.mkdir(parents=True)
        script.write_text("import sys, time\nfrom pathlib import Path\nup = Path(sys.argv[1]) / 'up'\n" + text)
        with mock.patch.object(launcher, "python", return_value=Path(sys.executable)), \
                mock.patch.object(launcher, "START_LIMIT_S", 3):
            return launcher.run_version(self.base, version)

    def test_what_a_start_can_do(self):
        self.assertEqual(self.service("up.write_text('1'); time.sleep(1); sys.exit(3)")[0], 3)

    def test_a_service_that_fails_or_hangs(self):
        code, lasted = self.service("this is not (python")
        self.assertEqual((code, lasted), (1, 0))
        self.assertIn("SyntaxError", (self.base / "start.log").read_text())
        shutil.rmtree(self.base / "versions")
        self.assertEqual(self.service("time.sleep(60)"), (None, 0))

    def test_the_launcher_runs_alone(self):
        """A copy outside the checkout, as the task runs it."""
        folder = self.tmp / "copy" / "pipeline"
        folder.mkdir(parents=True)
        for name in version_setup.LAUNCHER:
            shutil.copyfile(version_setup.CODE / name, folder / name)
        done = subprocess.run([sys.executable, "-E", "-s", str(folder / "service_launcher.py"), str(self.tmp / "nothing")],
                              cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual((done.returncode, "holds no versions" in done.stderr), (2, True))


class Publisher(Folder):
    def test_only_the_named_version_publishes(self):
        home = self.tmp / "home"
        (home / "inputs" / "auto").mkdir(parents=True)
        one, two = (self.version(name, "ready") / "code" for name in ("0001-aaaaaaaaaaaa", "0002-bbbbbbbbbbbb"))
        self.assertTrue(locations.publisher(home))                      # a checkout with its own data
        for code in (one, two):
            versions.set_home(code, home)
            self.assertFalse(locations.publisher(code))
        (home / "inputs" / "auto" / locations.PUBLISHER).write_text("0002-bbbbbbbbbbbb")
        self.assertEqual([locations.publisher(code) for code in (one, two)], [False, True])
        (home / "inputs" / "auto" / locations.STOPPED).write_text("", encoding="utf-8")
        self.assertEqual([locations.publisher(code) for code in (two, home)], [False, True])
        (home / "inputs" / "auto" / locations.PUBLISHER).write_bytes(b"\xff\xfe\xff")
        self.assertFalse(locations.publisher(two))

    def test_a_wrong_setting_is_an_error_and_never_an_empty_history(self):
        code = self.version("0001-aaaaaaaaaaaa") / "code"
        for text in ("", "somewhere", str(self.tmp / "gone")):
            (code / locations.HOME_FILE).write_text(text)
            for asked in (locations.home, locations.publisher):
                with self.assertRaises(OSError):
                    asked(code)


class InstallationTests(unittest.TestCase):
    @unittest.skipIf((ROOT / locations.HOME_FILE).exists(), "this run is one of a new version")
    def test_the_tests_that_use_the_data_folder_pass_beside_and_in_a_version_and_leave_it_alone(self):
        """A version's code names its data folder in a file, which a checkout's doesn't. No version could be installed when
        these tests fail there, or when one of them takes the folder from the version and stops the tests after it. In a
        checkout on a PC with installed versions, the folder belongs to one of them."""
        names = [p.stem for p in sorted((ROOT / "tests").glob("test_*.py"))
                 if any(marker in p.read_text(encoding="utf-8") for marker in
                        ("\nfrom private_home import setUpModule", "\n    private_home.setUpModule()"))]
        self.assertIn("test_fpl_service", names)
        names[names.index("test_fpl_service")] = "test_fpl_service.ServiceLoop"
        names[names.index("test_version_service")] = (
            "test_version_service.Checkout.test_a_clean_checkout_follows_the_installed_version")
        names.append("test_fpl_service.Update.test_a_rejected_update_is_reported_to_the_game")
        for installed in (True, False):
            with self.subTest(installed=installed), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                version, home = Path(os.path.realpath(folder)) / "versions" / "0001-aaaaaaaaaaaa", Path(folder) / "home"
                (home / "inputs" / "auto").mkdir(parents=True)
                for part in ("addon", "config", "model", "pipeline", "tests", "tools"):
                    shutil.copytree(ROOT / part, version / "code" / part,
                                    ignore=shutil.ignore_patterns("__pycache__", "local.yaml"))
                # Where the settings lead, as on a PC with the game. A test wrote its own message into the real addon folder.
                game, constants = Path(folder) / "game", version / "code" / "config" / "constants.yaml"
                constants.write_text(re.sub("forever_root: .*", f'forever_root: "{game.as_posix()}"',
                                            constants.read_text(encoding="utf-8")), encoding="utf-8")
                health = shutil.copytree(ROOT / "addon" / "ForeverProtLogger", game / "Interface" / "AddOns" / "ForeverProtLogger")
                with (health / "ForeverProtLogger.toc").open("a", encoding="utf-8") as toc:
                    toc.write("\nServiceHealthData.lua\n")
                (health / "ServiceHealthData.lua").write_text("-- the PC's own", encoding="utf-8")
                held = {path: path.read_bytes() for path in game.rglob("*") if path.is_file()}
                scratch = versions.test_home(version, home)
                if installed:
                    versions.set_home(version / "code", scratch)
                else:
                    shutil.copytree(scratch / "inputs", version / "code" / "inputs")
                    scratch = version / "code"
                done = subprocess.run([sys.executable, "-m", "unittest", *(f"tests.{name}" for name in names)],
                                      cwd=version / "code", capture_output=True, text=True, timeout=600)
                work = scratch / "inputs" / "auto"
                left = {p.name for p in work.iterdir()} - {ownership.LOCK}
                self.assertEqual(done.returncode, 0, done.stderr[-3000:])
                self.assertEqual(left, {locations.PUBLISHER, "installation.json"})
                self.assertEqual((work / locations.PUBLISHER).read_text(encoding="utf-8"), version.name)
                now = {path: path.read_bytes() for path in game.rglob("*") if path.is_file()}
                self.assertEqual([path.name for path in held | now if held.get(path) != now.get(path)], [])


if __name__ == "__main__":
    unittest.main()
