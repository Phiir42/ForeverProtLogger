"""pipeline/version_service.py and version_setup.py: the start checks, the change to another version between two builds,
and the person's checkout, which only ever moves by a fast-forward. Git is real."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import build_revision, checkout_lock, install_tests, locations, versions, version_setup
from pipeline import pc_service as fs
from pipeline import version_service as vs


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home, self.base = self.tmp / "home", self.tmp / "service"
        self.notes = []

    def patched(self, *patches):
        for target, name, value in patches:
            self.enterContext(mock.patch.object(target, name, value))


@unittest.skipUnless(shutil.which("git"), "needs git")
class Checkout(Folder):
    def setUp(self):
        super().setUp()
        self.origin, self.version = self.tmp / "origin.git", self.tmp / "version"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(self.origin))
        for clone in (self.home, self.version):
            git(self.tmp, "clone", "-q", str(self.origin), str(clone))
        git(self.version, "checkout", "-q", "-b", "main")
        self.commit("a.txt", "one")
        git(self.home, "pull", "-q", "origin", "main")
        git(self.home, "branch", "-q", "--set-upstream-to=origin/main")
        self.first = git(self.home, "rev-parse", "HEAD")
        self.patched((fs, "ROOT", self.version), (vs, "note", self.notes.append))
        self.follower = vs.Follower(versions.Settings(self.home, str(self.origin), "main"))

    def commit(self, name, text):
        (self.version / name).write_text(text)
        git(self.version, "add", "-A")
        git(self.version, "commit", "-q", "-m", text)
        git(self.version, "push", "-q", "origin", "HEAD:main")
        return git(self.version, "rev-parse", "HEAD")

    def head(self):
        return git(self.home, "rev-parse", "HEAD")

    def test_a_clean_checkout_follows_the_installed_version(self):
        (self.home / "mine.txt").write_text("untracked")
        second = self.commit("a.txt", "two")
        self.follower.follow()
        self.assertEqual(self.head(), second)
        self.assertEqual((self.home / "mine.txt").read_text(), "untracked")

    def test_a_branch_with_another_name_that_follows_the_same_one(self):
        git(self.home, "branch", "-m", "codex/integration")
        second = self.commit("a.txt", "two")
        self.follower.follow()
        self.assertEqual(self.head(), second)

    def stays(self, reason):
        before = git(self.home, "status", "--porcelain")
        head = self.head()
        self.commit("a.txt", "two")
        self.commit("new.txt", "three")
        for _ in range(2):
            self.follower.follow()
            self.follower.next_at = 0
        self.assertEqual((self.head(), git(self.home, "status", "--porcelain")), (head, before))
        self.assertEqual(len(self.notes), 1, "said once")
        self.assertIn(reason, self.notes[0])

    def test_local_changes(self):
        (self.home / "a.txt").write_text("my edit")
        self.stays("local changes")
        self.assertEqual((self.home / "a.txt").read_text(), "my edit")

    def test_an_untracked_file_where_the_update_adds_one(self):
        (self.home / "new.txt").write_text("mine")
        self.stays("merge failed")
        self.assertEqual((self.home / "new.txt").read_text(), "mine")

    def test_another_branch(self):
        git(self.home, "checkout", "-q", "-b", "work")
        self.stays("not on a branch that follows main")

    def test_no_branch(self):
        git(self.home, "checkout", "-q", "--detach")
        self.stays("not on a branch")

    def test_own_commits(self):
        git(self.home, "commit", "-q", "--allow-empty", "-m", "mine")
        self.stays("commits that the installed version lacks")

    def test_git_at_work(self):
        (self.home / ".git" / "MERGE_HEAD").write_text(self.first)
        self.stays("git is at work")

    def test_a_checkout_that_is_ahead_is_left(self):
        git(self.home, "commit", "-q", "--allow-empty", "-m", "newer")
        self.follower.follow()
        self.assertEqual(self.notes, [])

    def test_its_packages_are_installed_once_per_lock_file(self):
        python = versions.env_python(self.home / ".venv")
        python.parent.mkdir(parents=True)
        python.write_text("")
        (self.home / ".git" / "info" / "exclude").write_text(".venv/\n")
        real, installs = versions.call, []

        def call(command, *rest):
            if "pip" not in command:
                return real(command, *rest)
            installs.append(command)
            return subprocess.CompletedProcess(command, len(installs) == 1, "", "no network")
        self.patched((versions, "call", call))
        self.commit(versions.LOCK, "x==1\n")
        for later in (0, 0, versions.RETRY_LATER_S + 1, 0):
            self.follower.next_at = 0
            self.follower.packages_at -= later
            self.follower.follow()
        self.assertEqual(len(installs), 2)
        self.assertTrue(all("--require-hashes" in command for command in installs))

    def test_setup_takes_the_commit_of_the_checkout(self):
        self.assertEqual(version_setup.followed(self.home), (str(self.origin), "main", self.first))
        git(self.home, "commit", "-q", "--allow-empty", "-m", "mine")
        with self.assertRaisesRegex(versions.Failed, "commits that are not on the branch"):
            version_setup.followed(self.home)


class Service(Folder):
    def setUp(self):
        super().setUp()
        self.work = self.home / "inputs" / "auto"
        self.work.mkdir(parents=True)
        self.version = self.add("0002-bbbbbbbbbbbb", "ready", "confirmed")
        self.patched((vs, "WORK", self.work), (fs, "WORK", self.work), (vs, "HOME", self.home), (vs, "VERSION", self.version),
                     (locations, "CODE", self.version / "code"), (fs, "health", mock.Mock()), (vs, "health", mock.Mock()))
        (self.base / versions.SETTINGS).write_text(json.dumps({"home": str(self.home), "url": "x", "branch": "main"}))

    def add(self, name, *marks):
        folder = self.base / "versions" / name
        (folder / "code").mkdir(parents=True)
        for mark in marks:
            vs.put_mark(folder, mark, "env" if mark == "ready" else "")
        return folder

    def test_another_version_takes_over_between_two_builds(self):
        watcher, state = mock.Mock(), {}
        self.assertFalse(vs.give_way(self.base, watcher, state))
        self.add("0003-cccccccccccc", "ready")
        with checkout_lock.checkout_lock(self.work):                        # a build is running
            self.assertFalse(vs.give_way(self.base, watcher, state))
            self.assertTrue(checkout_lock.builds_held(self.work))
        watcher.stop.assert_not_called()
        self.assertTrue(vs.give_way(self.base, watcher, state))
        watcher.stop.assert_called_once()
        self.assertFalse(checkout_lock.builds_held(self.work))

    def test_a_hold_ends_when_the_other_version_is_withdrawn(self):
        other, state = self.add("0003-cccccccccccc", "ready"), {}
        with checkout_lock.checkout_lock(self.work):
            vs.give_way(self.base, mock.Mock(), state)
        vs.put_mark(other, "rejected")
        self.assertFalse(vs.give_way(self.base, mock.Mock(), state))
        self.assertFalse(checkout_lock.builds_held(self.work))

    def test_nothing_is_published_before_the_check(self):
        new = self.add("0003-cccccccccccc", "ready")
        (self.work / locations.PUBLISHER).write_text("0002-bbbbbbbbbbbb")
        with mock.patch.object(vs, "VERSION", new), mock.patch.object(fs, "end_stale"), \
                mock.patch.object(vs, "serve", return_value=0) as serve:
            with mock.patch.object(vs, "check", side_effect=vs.NotStarted("no")), self.assertRaises(vs.NotStarted):
                vs.start(self.base)
            self.assertEqual((self.work / locations.PUBLISHER).read_text(), "0002-bbbbbbbbbbbb")
            self.assertFalse(vs.marked(new, "confirmed") or (self.base / "up").exists())
            serve.assert_not_called()
            with mock.patch.object(vs, "check"):
                vs.start(self.base)
        self.assertEqual((self.work / locations.PUBLISHER).read_text(), new.name)
        self.assertTrue(vs.marked(new, "confirmed") and (self.base / "up").exists())

    def test_a_second_service_does_not_start(self):
        with vs.only_one(self.work / "service.lock"), mock.patch.object(vs, "LOCK_WAIT_S", 0), \
                mock.patch.object(vs, "check") as check, self.assertRaisesRegex(vs.NotStarted, "still runs"):
            vs.start(self.base)
        check.assert_not_called()

    def test_a_part_that_fails_holds_back_no_other_part(self):
        """Without PowerShell, for instance, the next version is still installed."""
        done = []

        def stop(_seconds):
            raise KeyboardInterrupt
        self.patched((fs, "saved_variables", lambda: str(self.tmp / "a/b/c/d/e/f.lua")), (fs, "Watcher", mock.Mock()),
                     (fs, "UsageMeter", mock.Mock()), (vs.service_health, "Heartbeat", mock.Mock()),
                     (fs, "deploy_if_needed", mock.Mock(side_effect=FileNotFoundError("powershell"))),
                     (vs.Follower, "follow", mock.Mock(side_effect=ValueError, __name__="follow")),
                     (vs.versions, "clean", mock.Mock(side_effect=OSError, __name__="clean")),
                     (vs.Updates, "look", lambda self: done.append("looked")))
        with self.assertRaises(KeyboardInterrupt):
            vs.serve(self.base, versions.load_settings(self.base), False, stop)
        self.assertEqual(done, ["looked"])

    def test_a_newer_version_that_can_not_start_is_reported_once(self):
        state = {}
        vs.report_unstarted(self.base, state)
        self.add("0003-cccccccccccc", "ready", "start-1", "start-2", "start-3")
        for _ in range(2):
            vs.report_unstarted(self.base, state)
        [said] = vs.health.call_args_list
        self.assertEqual(said.args[:2], ("update", False))
        self.assertIn("ccccccc could not start", said.args[2])

    def test_history_waits_for_the_refresh_lock(self):
        with checkout_lock.checkout_lock(self.work):
            self.assertFalse(vs.prepare_history())
        self.assertTrue(vs.prepare_history())

    def test_the_settings_must_name_the_same_data(self):
        (self.base / versions.SETTINGS).write_text(json.dumps({"home": str(self.tmp), "url": "x", "branch": "main"}))
        with self.assertRaisesRegex(vs.NotStarted, "does not name"):
            vs.start(self.base)


class Tests(unittest.TestCase):
    def test_every_named_test_exists(self):
        """A new version that names a missing test would be rejected."""
        root = Path(__file__).resolve().parents[1]
        for name in install_tests.ALL_TESTS:
            self.assertTrue((root / "tests" / f"{name.split('.')[1]}.py").is_file(), name)
        for name in build_revision.SERVICE_ONLY | {"pipeline/history_files.py", "pipeline/locations.py"}:
            self.assertTrue((root / name).is_file(), name)

    def test_which_run(self):
        self.assertEqual(install_tests.chosen(None), install_tests.ALL_TESTS)
        self.assertEqual(install_tests.chosen(["README.md"]), fs.tests_for(["README.md"]))
        service = install_tests.chosen(["pipeline/versions.py", "README.md"])
        self.assertIn("tests.test_versions", service)
        self.assertNotIn("tests.test_score_pipeline", service)
        self.assertIn("tests.test_score_pipeline", install_tests.chosen(["pipeline/versions.py", "model/x.py"]))

    def test_no_table_script_uses_a_service_module(self):
        """Their changes leave the table revision alone, so a build must not depend on them."""
        root = Path(__file__).resolve().parents[1]
        names = [Path(name).stem for name in build_revision.SERVICE_ONLY]
        for path in (*(root / "pipeline").glob("*.py"), *(root / "model").rglob("*.py")):
            if path.relative_to(root).as_posix() in build_revision.SERVICE_ONLY:
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.lstrip().startswith(("import ", "from ")):
                    self.assertFalse(set(names) & set(line.replace(",", " ").split()), f"{path.name}: {line}")


if __name__ == "__main__":
    unittest.main()
