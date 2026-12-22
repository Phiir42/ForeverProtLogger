"""The PC service's code update as a sequence of steps, with a fault at every one of them.

A step is something that changes the disk: a git fetch, merge or reset, a pip command, the test run, a write or
deletion of the undo record, a deletion in the checkout. At each step the service is ended, or the step fails once, or
it fails until later. The states that a git ended in the middle of a merge or reset leaves are built by hand.
Whatever happened, the same must hold: no rejected file reaches the game or a table build, local files stay, the old
version comes back whole, and updates go in again without help. Git is real; pip, the test run and deploy.ps1 are
stand-ins."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import checkout_lock
from pipeline import fpl_service as fs

ss = fs.service_start
ADDON = "addon/ForeverProtLogger"
HOUR = 3600


class Ended(BaseException):
    """The service's process ends here."""


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def version(name, verdict, extra):
    """The files of one commit. Each version changes a file, and has one that no other version has."""
    return {f"{ADDON}/A.lua": f"-- {name}\n" * 50, f"{ADDON}/ForeverProtLogger.toc": f"## Version: {name}\nA.lua\n",
            "pipeline/x.py": f"x = '{name}'\n", "pipeline/fpl_service.py": "import sys\n", f"only-{name}.txt": name * 50,
            "verdict.txt": verdict, fs.LOCK: "\n".join(["numpy", *extra]) + "\n"}


@unittest.skipUnless(shutil.which("git"), "needs git")
class Recovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.origin, dev, cls.pc = cls.root / "origin.git", cls.root / "dev", cls.root / "pc"
        git(cls.root, "init", "--bare", "-q", "-b", "main", str(cls.origin))
        git(cls.root, "clone", "-q", str(cls.origin), str(dev))
        git(dev, "checkout", "-q", "-b", "main")
        cls.commits, previous = {}, {}
        for name, verdict, extra in (("good", "pass", []), ("bad", "fail", ["newpkg"]), ("fixed", "pass", [])):
            files = version(name, verdict, extra)
            for path in previous.keys() - files.keys():
                (dev / path).unlink()
            for path, text in files.items():
                (dev / path).parent.mkdir(parents=True, exist_ok=True)
                (dev / path).write_text(text, encoding="utf-8", newline="\n")
            git(dev, "add", "-A")
            git(dev, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", name)
            git(dev, "push", "-q", "origin", "main")
            cls.commits[name], previous = git(dev, "rev-parse", "HEAD"), files
        git(cls.root, "clone", "-q", str(cls.origin), str(cls.pc))
        cls.work = cls.pc / "inputs" / "auto"
        (cls.pc / ".git" / "info" / "exclude").write_text("inputs/\nignored.txt\n", encoding="utf-8")

    def setUp(self):
        self.step, self.fault, self.failing, self.seen = 0, None, set(), set()
        real_git, real_call, real_replace, real_unlink = fs.git, ss.call, os.replace, Path.unlink

        def service_git(*args, **kw):
            failed = args[0] in ("fetch", "merge", "reset") and self.at(f"git {args[0]}")
            return subprocess.CompletedProcess(args, 1, "", "no") if failed else real_git(*args, **kw)

        def call(root, command, limit):
            if "pip" in command:
                return self.pip(command, limit)
            failed = command[:2] == ["git", "reset"] and self.at("git reset")
            return subprocess.CompletedProcess(command, 1, "", "no") if failed else real_call(root, command, limit)

        def replace(source, target, **kw):
            if Path(target).name in (ss.STATE, ss.UNDO) and self.at(f"write {Path(target).name}"):
                raise PermissionError("in use")
            return real_replace(source, target, **kw)

        def unlink(path, missing_ok=False):
            if path.exists() and self.pc in path.parents and path.name != checkout_lock.HOLD_FILE \
                    and self.at(f"delete {path.name}"):
                raise PermissionError("in use")
            return real_unlink(path, missing_ok=missing_ok)
        for patch in (mock.patch.object(fs, "ROOT", self.pc), mock.patch.object(fs, "WORK", self.work),
                      mock.patch.object(fs, "PY", sys.executable), mock.patch.object(fs, "end_stale"),
                      mock.patch.object(ss, "end_stale"), mock.patch.object(fs, "git", service_git),
                      mock.patch.object(ss, "call", call), mock.patch.object(fs, "run", self.pip),
                      mock.patch.object(fs, "deploy", self.deploy), mock.patch.object(fs, "RETRY_S", 0),
                      mock.patch.object(fs, "RETRY_LATER_S", 0),
                      mock.patch.object(os, "replace", replace), mock.patch.object(Path, "unlink", unlink)):
            patch.start()
            self.addCleanup(patch.stop)
        self.reset("good")

    def reset(self, upstream):
        """The PC on the good version, installed in the game, with the named version pushed to the upstream branch."""
        self.step, self.fault, self.failing = 0, None, set()
        for path in ss.git_locks(self.pc):
            path.unlink()
        git(self.pc, "reset", "-q", "--hard", self.commits["good"])
        git(self.pc, "clean", "-q", "-f", "-d")
        shutil.rmtree(self.work, ignore_errors=True)
        self.work.mkdir(parents=True)
        self.push(upstream)
        git(self.pc, "fetch", "-q")
        self.dest = self.root / "game"
        shutil.rmtree(self.dest, ignore_errors=True)
        shutil.copytree(self.pc / ADDON, self.dest)
        self.packages = {"numpy"}
        (self.pc / "notes.txt").write_text("mine", encoding="utf-8")             # untracked
        (self.pc / "ignored.txt").write_text("mine too", encoding="utf-8")

    def push(self, name):
        git(self.origin, "update-ref", "refs/heads/main", self.commits[name])

    def at(self, name):
        """Count a step. True when it must fail; raises Ended when the service ends there."""
        self.step += 1
        self.seen.add(name)
        if self.fault and self.step == self.fault[0]:
            if self.fault[1] == "end":
                raise Ended
            if self.fault[1] == "until later":
                self.failing.add(name)
            return True
        return name in self.failing

    def pip(self, cmd, _limit):
        """fs.run: pip on a set of package names, and the test run, whose result the version decides."""
        done = subprocess.CompletedProcess(cmd, 0, "", "")
        if "unittest" in cmd:
            if self.at("tests"):
                return subprocess.CompletedProcess(cmd, fs.TIMED_OUT, "", "stopped")
            done.returncode = 0 if (self.pc / "verdict.txt").read_text(encoding="utf-8") == "pass" else 1
        elif "freeze" in cmd:
            done.stdout = "".join(f"{name}==1.0\n" for name in sorted(self.packages))
        elif self.at(f"pip {cmd[3]}"):
            done.returncode = 1
        elif "uninstall" in cmd:
            self.packages -= set(cmd)
        else:
            self.packages |= set((self.pc / fs.LOCK).read_text(encoding="utf-8").split())
        return done

    def deploy(self, dest):
        if self.at("deploy"):
            return False, "no"
        shutil.copytree(self.pc / ADDON, dest, dirs_exist_ok=True)
        return True, "copied"

    def released(self):
        """What the game has, and what a table build would run on (None while builds wait)."""
        return (self.dest / "A.lua").read_text(encoding="utf-8").split()[1]

    def one_pass(self, state):
        """One check of the service's loop, which logs an exception and goes on. The watcher builds afterwards unless
        the record or the hold file stops it."""
        try:
            fs.update(self.dest, state, lambda: None)
        except Exception:
            pass
        self.assertNotEqual(self.released(), "bad")
        if not state.get("move_back_to") and not checkout_lock.builds_held(self.work):
            self.assertNotIn("bad", (self.pc / "pipeline" / "x.py").read_text(encoding="utf-8"))

    def restart(self, launcher=False, tries=4):
        """The supervisor's start, repeated as it does, and the state its service begins with."""
        if launcher:
            waits = []

            def wait(_seconds):
                waits.append(1)
                self.assertLess(len(waits), tries, "the launcher never recovered")
                self.failing.clear()
            ss.recover(self.pc, checkout_lock.recovery_lock, wait)
        for _ in range(tries):
            if fs.checkout_ready():
                return fs.load_state()
            self.failing.clear()                   # what blocked it passes before the next try, a minute later
        self.fail("never recovered")

    def check_whole(self, *versions):
        """The checkout is exactly one of the versions, with its packages, and nobody's file was touched."""
        head = git(self.pc, "rev-parse", "HEAD")
        name = next(name for name, commit in self.commits.items() if commit == head)
        self.assertIn(name, versions)
        self.assertEqual(git(self.pc, "status", "--porcelain"), "?? notes.txt")
        self.assertEqual((self.pc / f"only-{name}.txt").read_text(encoding="utf-8"), name * 50)
        self.assertEqual(self.packages, {"numpy"} | ({"newpkg"} if name == "bad" else set()))
        self.check_local_files()

    def check_local_files(self):
        self.assertEqual((self.pc / "notes.txt").read_text(encoding="utf-8"), "mine")
        self.assertEqual((self.pc / "ignored.txt").read_text(encoding="utf-8"), "mine too")

    def goes_on(self, state):
        """With the fault gone, the version upstream and then the next one get their verdict without help."""
        self.fault = None
        self.failing.clear()
        bad = self.commits["bad"]
        if git(self.origin, "rev-parse", "main") == bad:
            for _ in range(4):
                self.one_pass(state)
                if state.get("rejected") == bad:
                    break
            self.check_whole("good")
            self.assertEqual(state.get("rejected"), bad)
            self.push("fixed")
        for _ in range(4):
            self.one_pass(state)
            if self.released() == "fixed":
                break
        self.check_whole("fixed")
        self.assertEqual(self.released(), "fixed")
        self.assertFalse(checkout_lock.builds_held(self.work))

    def test_a_fault_at_every_step_of_an_update(self):
        for upstream in ("bad", "fixed"):
            for kind in ("end", "once", "until later"):
                steps = 0
                for n in range(1, 60):
                    with self.subTest(upstream=upstream, kind=kind, step=n):
                        self.reset(upstream)
                        self.fault = (n, kind)
                        state = {}
                        try:
                            self.one_pass(state)
                        except Ended:
                            pass
                        if self.step < n:              # the update has fewer steps
                            break
                        steps = n
                        if kind != "end":
                            self.one_pass(state)       # the service goes on by itself
                        else:
                            state = self.restart(launcher=n % 2 == 0)
                            self.check_whole("good", "fixed")
                        self.goes_on(state)
                self.assertGreater(steps, 6)
        self.assertLessEqual({"git fetch", "git merge", "git reset", "pip install", "pip uninstall", "tests", "deploy",
                              f"write {ss.STATE}", f"write {ss.UNDO}", f"delete {ss.UNDO}"}, self.seen)

    def test_a_recovery_ended_at_every_step_and_repeated(self):
        for launcher in (False, True):
            for n in range(1, 60):
                with self.subTest(launcher=launcher, step=n):
                    self.reset("bad")
                    self.interrupted("files, index and HEAD are the new version's")
                    ends = 0
                    for each in (n, n, 1, 2):          # ended again in later attempts, each earlier or later than before
                        self.step, self.fault = 0, (each, "end")
                        try:
                            self.restart(launcher)
                        except Ended:
                            ends += 1
                    self.fault = None
                    state = self.restart(launcher)
                    self.check_whole("good")
                    self.goes_on(state)
                    if not ends:
                        break
            self.assertGreater(n, 3)

    def write(self, name, files):
        for path in files:
            text = version(name, "fail", ["newpkg"])[path]
            (self.pc / path).write_text(text, encoding="utf-8", newline="\n")

    PARTIAL = ("no file yet", "a new file cut short", "a new file and no other", "a changed file cut short",
               "all files and not the index", "files and index and not HEAD", "files, index and HEAD are the new version's",
               "a reset that wrote one file", "a reset that wrote files and index and not HEAD")

    def interrupted(self, where):
        """What a git ended at that point of the update to the bad version, or of moving back from it, leaves."""
        good, bad, git_dir = self.commits["good"], self.commits["bad"], self.pc / ".git"
        fs.begin_update(good, bad, {}, [fs.LOCK])
        locks = [git_dir / "index.lock"]
        if where == "a new file cut short":
            (self.pc / "only-bad.txt").write_text("badba", encoding="utf-8")
        elif where == "a new file and no other":
            self.write("bad", ["only-bad.txt"])
        elif where == "a changed file cut short":
            (self.pc / ADDON / "A.lua").write_text("-- bad\n-- b", encoding="utf-8", newline="\n")
        elif where == "all files and not the index":
            self.write("bad", version("bad", "", []))
            (self.pc / "only-good.txt").unlink()
        elif where != "no file yet":
            git(self.pc, "merge", "-q", "--ff-only", bad)
            self.packages.add("newpkg")
            if where == "files and index and not HEAD":
                git(self.pc, "update-ref", "refs/heads/main", good)
                locks = [git_dir / "HEAD.lock", git_dir / "refs" / "heads" / "main.lock"]
            elif where == "a reset that wrote one file":
                git(self.pc, "show", f"{good}:{ADDON}/A.lua")
                (self.pc / ADDON / "A.lua").write_text("-- good\n" * 50, encoding="utf-8", newline="\n")
            elif where == "a reset that wrote files and index and not HEAD":
                git(self.pc, "reset", "-q", "--hard", good)
                git(self.pc, "update-ref", "refs/heads/main", bad)
        return locks

    def lock(self, paths, age):
        for path in paths:
            path.touch()
            then = path.stat().st_mtime - age
            os.utime(path, (then, then))

    def test_a_git_ended_partway(self):
        for where in self.PARTIAL:
            for launcher in (False, True):
                with self.subTest(where=where, launcher=launcher):
                    self.reset("bad")
                    self.lock(self.interrupted(where), HOUR)
                    state = self.restart(launcher)
                    self.check_whole("good")
                    self.goes_on(state)
                    self.assertEqual(ss.git_locks(self.pc), [])

    def test_a_young_lock_is_left_until_it_is_old_and_costs_no_attempt(self):
        for where in self.PARTIAL:
            with self.subTest(where=where):
                self.reset("bad")
                locks = self.interrupted(where)
                self.lock(locks, 60)
                fs.checkout_ready()
                self.assertTrue(all(path.exists() for path in locks))
                state = fs.load_state()
                self.push("fixed")
                for _ in range(5):
                    self.one_pass(state)
                self.assertNotEqual(git(self.pc, "rev-parse", "HEAD"), self.commits["fixed"])
                self.assertLessEqual(state.get("attempts", 1), 1)
                self.assertNotIn("rejected", state)
                self.lock(locks, HOUR)
                self.goes_on(state)

    def test_an_old_lock_of_a_running_git_is_left(self):
        self.push("fixed")
        self.lock([self.pc / ".git" / "index.lock"], HOUR)
        state = {}
        with mock.patch.object(ss, "git_running", return_value=True):
            self.one_pass(state)
        self.assertTrue((self.pc / ".git" / "index.lock").exists())
        self.check_whole("good")
        self.assertIn("index.lock", state["blocked"])
        self.goes_on(state)

    @unittest.skipUnless(os.name == "nt", "asks Windows for its processes")
    def test_windows_names_the_gits_that_may_hold_a_lock(self):
        asleep = subprocess.Popen(["git", "cat-file", "--batch"], cwd=self.pc, stdin=subprocess.PIPE)
        try:
            self.assertTrue(ss.git_running(self.pc, fs.time.time()))
            self.assertFalse(ss.git_running(self.pc, 1_000_000_000))         # older than any process here
        finally:
            asleep.communicate()

    def test_locks_of_an_ended_fetch_are_removed(self):
        self.push("fixed")
        self.lock([self.pc / ".git" / "refs" / "remotes" / "origin" / "main.lock"], HOUR)
        self.goes_on({})

    def test_local_files_in_the_way_stay_and_the_update_waits_for_them(self):
        for ignored in (False, True):
            with self.subTest(ignored=ignored):
                self.reset("fixed")
                mine = self.pc / "only-fixed.txt"
                mine.write_text("my own", encoding="utf-8")
                if ignored:                             # git would overwrite this one without a word
                    exclude = self.pc / ".git" / "info" / "exclude"
                    kept = exclude.read_text(encoding="utf-8")
                    self.addCleanup(exclude.write_text, kept, encoding="utf-8")
                    exclude.write_text(kept + "only-fixed.txt\n", encoding="utf-8")
                state = {}
                for _ in range(5):
                    self.one_pass(state)
                self.assertEqual(mine.read_text(encoding="utf-8"), "my own")
                self.assertIn("only-fixed.txt", state["blocked"])
                self.assertNotIn("attempts", state)
                mine.unlink()
                self.goes_on(state)

    def test_edits_made_during_a_failed_update_are_kept(self):
        for launcher in (False, True):
            with self.subTest(launcher=launcher):
                self.reset("bad")
                self.interrupted("files, index and HEAD are the new version's")
                edits = {f"{ADDON}/A.lua": "-- my edit\n", "only-bad.txt": "bad, and my edit"}
                for name, text in edits.items():
                    (self.pc / name).write_text(text, encoding="utf-8")
                self.restart(launcher)
                self.check_whole("good")
                found = {path.relative_to(self.work / ss.EDITS).as_posix().rsplit(".", 1)[0]:
                         path.read_text(encoding="utf-8") for path in (self.work / ss.EDITS).rglob("*") if path.is_file()}
                self.assertEqual(found, edits)

    def test_a_file_someone_put_where_the_failed_update_had_one_stays(self):
        self.reset("bad")
        self.interrupted("no file yet")
        (self.pc / "only-bad.txt").write_text("my own", encoding="utf-8")
        state = self.restart()
        self.assertEqual((self.pc / "only-bad.txt").read_text(encoding="utf-8"), "my own")
        self.one_pass(state)
        self.assertIn("only-bad.txt", state["blocked"])

    def test_what_each_pair_of_records_means(self):
        record, older = {"move_back_to": self.commits["good"]}, {"move_back_to": self.commits["bad"]}
        cleared, unknown = {"rejected": "x"}, {"move_back_to": ss.UNKNOWN}
        for state, undo, expected in (
                (cleared, record, cleared),              # UNDO could not be deleted, or STATE not written at the start
                (cleared, "damaged", cleared), (cleared, None, cleared), (cleared, "unreadable", cleared),
                (record, older, record), (record, "damaged", record), (record, None, record),
                (record, "unreadable", record), ("damaged", record, record), (None, record, record),
                ("unreadable", record, record), ("damaged", "damaged", unknown), (None, "damaged", unknown),
                ("damaged", None, {}), (None, None, {}), ("unreadable", None, OSError),
                ("unreadable", "damaged", OSError), ("damaged", "unreadable", OSError)):
            with self.subTest(state=state, undo=undo):
                unreadable = []
                for name, content in ((ss.STATE, state), (ss.UNDO, undo)):
                    path = self.work / name
                    path.unlink(missing_ok=True)
                    if content == "unreadable":
                        unreadable.append(name)
                    if content is not None:
                        path.write_text(json.dumps(ss.sealed(content)) if isinstance(content, dict) else "{",
                                        encoding="utf-8")
                real = Path.read_text

                def read_text(path, *args, _real=real, _bad=tuple(unreadable), **kw):
                    if path.name in _bad:
                        raise PermissionError("in use")
                    return _real(path, *args, **kw)
                with mock.patch.object(Path, "read_text", read_text):
                    if expected is OSError:
                        self.assertRaises(OSError, fs.load_state)
                    else:
                        self.assertEqual(fs.load_state(), expected)

    def test_a_damaged_undo_copy_that_cannot_be_deleted_for_a_while(self):
        self.reset("bad")
        self.interrupted("files, index and HEAD are the new version's")
        (self.work / ss.UNDO).write_text("{", encoding="utf-8")
        self.failing = {f"delete {ss.UNDO}"}
        self.assertTrue(fs.checkout_ready())
        self.assertTrue((self.work / ss.UNDO).exists())
        for _ in range(3):
            self.assertTrue(fs.checkout_ready())
        state = fs.load_state()
        self.assertEqual(state["attempts"], 1)           # one failed update, however often it is looked at
        self.goes_on(state)

    def test_a_fault_that_outlasts_the_quick_retries_is_tried_again_later(self):
        self.push("fixed")
        self.failing = {"git merge"}
        state = {}
        with mock.patch.object(fs, "RETRY_LATER_S", fs.RETRY_S + HOUR):
            for _ in range(6):
                self.one_pass(state)
        self.assertEqual(state["attempts"], fs.MAX_ATTEMPTS)
        self.assertNotIn("rejected", state)
        self.assertFalse(json.loads((self.work / "health-update.json").read_text(encoding="utf-8"))["ok"])
        state["retry_at"] = 0.0
        self.goes_on(state)


if __name__ == "__main__":
    unittest.main()
