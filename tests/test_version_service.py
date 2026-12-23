"""pipeline/version_service.py and version_setup.py: the start checks, the change to another version between two builds,
and the person's checkout, which only ever moves by a fast-forward. Git is real."""
import contextlib
import functools
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from private_home import setUpModule  # noqa: F401
from pipeline import build_revision, checkout_lock, child_process, destinations, install_tests, locations, versions, version_setup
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
        (self.tmp / "work").mkdir()
        self.patched((fs, "ROOT", self.version), (fs, "WORK", self.tmp / "work"), (vs, "note", self.notes.append))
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

    def unanswered(self, ask):
        """ask() once for each question that it puts to git, where that one gets no answer. Yields the question and what
        came of it, the text of the error when there was one."""
        real, asked, failing = child_process.run, [], 0

        def run(cmd, **kw):
            if cmd[0] == "git":
                asked.append(cmd[1:])
                if len(asked) == failing:
                    return subprocess.CompletedProcess(cmd, 128, "", "fatal: no answer")
            return real(cmd, **kw)
        with mock.patch.object(child_process, "run", run):
            ask()
            for failing, question in enumerate(asked[:], 1):
                asked.clear()
                try:
                    yield question, ask()
                except (versions.Failed, OSError) as exc:
                    yield question, str(exc)

    def required(self):
        """The commit that is installed and a newer one. Each lists another check."""
        (self.version / ".github").mkdir()
        installed, newer = self.commit(fs.REQUIRED_CHECKS, "one"), self.commit(fs.REQUIRED_CHECKS, "two")
        git(self.version, "reset", "-q", "--hard", installed)
        lists = []
        self.patched((fs, "ci_result", lambda url, sha, required: lists.append(required)))
        return installed, newer, lists

    def test_an_update_needs_an_answer_to_every_question(self):
        """Without one a check that only the installed commit lists would not be waited for."""
        installed, newer, lists = self.required()
        self.base.mkdir()
        updates = vs.Updates(self.base, self.follower.settings, {})
        self.assertEqual(updates.found(), (installed, newer))
        for question, found in self.unanswered(updates.found):
            with self.subTest(question):
                self.assertIsInstance(found, str)
        self.assertEqual({frozenset(asked) for asked in lists}, {frozenset({"one", "two"})})

    def test_no_damaged_object_holds_back_the_updates(self):
        """A fetch goes on without noticing one. Every object of both commits, one after the other."""
        installed, newer, _ = self.required()
        self.base.mkdir()
        updates, made = vs.Updates(self.base, self.follower.settings, {}), []
        self.patched((versions, "install", lambda base, commit, changed, *_: made.append((commit, changed))))
        updates.look()
        self.assertEqual([commit for commit, _ in made], [newer])
        repo, expected = versions.repository(self.base), made[0]
        objects = git(repo, "rev-list", "--objects", "--no-object-names", newer).split()
        for damage in (Path.unlink, lambda path: path.write_bytes(bytes(40))):
            for name in objects:
                with self.subTest(git(repo, "cat-file", "-t", name)):
                    made.clear()
                    path = repo / "objects" / name[:2] / name[2:]
                    path.chmod(0o600)
                    damage(path)
                    for _ in range(2):
                        updates.not_before = 0
                        updates.look()
                    self.assertEqual(made[-1:], [expected])

    def test_a_branch_without_the_installed_commit_needs_a_person(self):
        """The repository is whole and stays, or each look would download it again."""
        self.required()
        self.base.mkdir()
        updates = vs.Updates(self.base, self.follower.settings, {})
        self.assertIsInstance(updates.found(), tuple)
        git(self.version, "push", "-q", "-f", "origin", f"{self.first}:main")
        for _ in range(2):
            self.assertRegex(updates.found(), "no longer contains the installed commit .*; install by hand")
            (versions.repository(self.base) / "mine").touch()
        self.assertTrue((versions.repository(self.base) / "mine").exists())

    def test_setup_and_return_need_an_answer_to_every_question(self):
        installed, _, lists = self.required()
        git(self.home, "fetch", "-q")
        git(self.home, "merge", "-q", "--ff-only", installed)
        for ask in (lambda: version_setup.verified(self.home, self.home),
                    lambda: (version_setup.returnable(self.home, self.base),)):
            for question, found in self.unanswered(ask):
                with self.subTest(question):
                    self.assertIsInstance(found, str)
        self.assertEqual({frozenset(asked) for asked in lists}, {frozenset({"one"})})

    def test_the_checkout_stays_while_a_question_has_no_answer(self):
        """The update leaves the edited file alone, so git itself would advance the checkout."""
        (self.home / "a.txt").write_text("my edit")
        self.commit("b.txt", "two")

        def follow():
            self.follower.next_at = 0
            self.follower.follow()
        for question, _ in self.unanswered(follow):
            self.assertEqual((self.head(), (self.home / "a.txt").read_text()), (self.first, "my edit"), question)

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

    def test_setup_takes_no_commit_that_failed_its_checks(self):
        (self.home / "inputs" / "auto").mkdir(parents=True, exist_ok=True)
        with mock.patch.object(fs, "ci_result", return_value="a check failed") as checks, \
                mock.patch.object(version_setup, "record"), mock.patch.object(versions, "install") as install, \
                self.assertRaisesRegex(versions.Failed, "a check failed"):
            version_setup.prepare(self.home, self.base, True, [])
        self.assertEqual(checks.call_args.args[:2], (str(self.origin), self.first))
        install.assert_not_called()

    def test_the_checkout_takes_the_pc_back_only_at_a_commit_that_passed(self):
        """Its service asks GitHub about newer commits only, so the commit it stands at is asked about before it returns."""
        with mock.patch.object(fs, "ci_result", return_value="CI failed on x") as checks:
            with self.assertRaisesRegex(versions.Failed, "CI failed"):
                version_setup.returnable(self.home, self.base)
            self.assertEqual(checks.call_args.args[:2], (str(self.origin), self.first))
            checks.return_value = None
            version_setup.returnable(self.home, self.base)
            (self.home / self.tracked()).write_text("changed", encoding="utf-8")
            with self.assertRaisesRegex(versions.Failed, "local changes"):
                version_setup.returnable(self.home, self.base)

    def tracked(self):
        return git(self.home, "ls-files").splitlines()[0]

    def test_a_setup_that_fails_leaves_the_settings_and_the_record_alone(self):
        """At each of its steps, with a changed game folder and -NoUpdate."""
        old_addon = str(self.tmp / "game/Interface/AddOns/old")
        old = {destinations.record_path(self.home): json.dumps({"addon": old_addon, "paths": {}}).encode(),
               self.base / versions.SETTINGS:
               json.dumps({"home": str(self.home), "url": "old", "branch": "main", "update": True}).encode()}
        for path, data in old.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        steps = {"followed": (version_setup, "followed"), "checks": (fs, "ci_result"), "fetch": (versions, "fetch"),
                 "write": (version_setup, "write"), "install": (versions, "install"), "check": (versions, "must")}
        for name, (module, function) in steps.items():
            with self.subTest(name), mock.patch.object(version_setup, "record", return_value=b'{"addon": "new"}'), \
                    mock.patch.object(fs, "ci_result", return_value=None), \
                    mock.patch.object(versions, "install", return_value=self.ready()), \
                    mock.patch.object(module, function, side_effect=versions.Failed("no")) as failed, \
                    self.assertRaises(versions.Failed):
                version_setup.prepare(self.home, self.base, False, [])
            failed.assert_called()
            self.assertEqual({path: path.read_bytes() for path in old}, old)

    def test_the_repair_of_damaged_settings_can_test_its_version(self):
        """While nobody can read where the PC's real installation writes, no other copy of the code may write anywhere, and
        that includes the tests of the version that is to repair it. A new checkout has no folder for its data yet. A
        damaged repository is downloaded again in the same run."""
        base = self.tmp / "CharacterExport-files" / "service"
        settings, record = base / versions.SETTINGS, destinations.record_path(self.home)
        game = self.tmp / "game" / "Interface" / "AddOns" / "ForeverProtLogger"
        (self.home / "config").mkdir(exist_ok=True)
        (self.home / "config" / "local.yaml").write_text(json.dumps({"paths": {"forever_root": str(self.tmp / "game")}}))
        repo = versions.repository(base)
        whole = {settings: json.dumps({"home": str(self.home), "url": "x", "branch": "main"}),
                 record: json.dumps({"addon": str(game), "service": str(base), "paths": {}, "within": None})}
        other = self.tmp / "other" / "Interface" / "AddOns" / "ForeverProtLogger"

        def install(*_args):
            self.assertIsNone(destinations.problem(other))
            self.assertEqual(destinations.problem(game) is None, not settings.exists())     # still the real one's folder
            self.assertTrue((self.home / "inputs").is_dir())
            self.assertEqual(versions.git(repo, "fsck").returncode, 0)
            version = base / "versions" / "0009-ffffffffffff"
            vs.put_mark(version, "ready", "env")
            vs.put_mark(version, "removed")
            return version
        self.assertFalse((self.home / "inputs").exists())
        for damaged in ({settings: None, record: None}, {}, {settings: "{"}, {record: ""}, {settings: "[]", record: "null"},
                        {settings: '{"home": 5}'}, {settings: "{}", record: '{"service": 5}'}, {record: None}):
            present = {path: text for path, text in {**whole, **damaged}.items() if text is not None}
            with self.subTest(damaged=list(damaged.values())), mock.patch.object(os, "environ", {**os.environ, "USERPROFILE": str(self.tmp)}), \
                    mock.patch.object(fs, "ci_result", return_value=None), \
                    mock.patch.object(versions, "install", side_effect=install) as made, \
                    mock.patch.object(version_setup, "can_run", return_value=versions.Run([], 0, "", "")):
                for path in whole:
                    path.unlink(missing_ok=True)
                for path, text in present.items():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(text, encoding="utf-8")
                for name in git(repo, "rev-list", "--objects", "--no-object-names", "main").split() if repo.exists() else ():
                    if git(repo, "cat-file", "-t", name) == "blob":         # a fetch notices a missing commit by itself
                        blob = repo / "objects" / name[:2] / name[2:]
                        blob.chmod(0o600)                                   # Windows deletes no read-only file
                        blob.unlink()
                self.assertEqual(destinations.problem(other) is None, not damaged or not present)
                version_setup.prepare(self.home, base, True, [])
                made.assert_called_once()
                for path in whole:
                    if present and path in damaged:
                        self.assertEqual(path.read_bytes(), (base / "next" / path.name).read_bytes())
                        if path in present:
                            self.assertEqual(path.with_name(path.name + ".damaged").read_text(encoding="utf-8"), present[path])
                    else:
                        self.assertEqual(path.read_text(encoding="utf-8") if path.exists() else None, present.get(path))

    def test_the_repair_makes_a_new_version_when_the_one_that_may_run_does_not_work(self):
        """A version that broke just now, or whose rest is over, still may run."""
        old = self.base / "versions" / "0001-ffffffffffff"
        vs.put_mark(old, "ready", "env")
        vs.put_mark(old, "confirmed")
        problem = destinations.record_path(self.home).with_name(fs.PROBLEM)
        problem.parent.mkdir(parents=True, exist_ok=True)
        for works, reported, wanted in ((True, False, old.name), (False, False, "0009-ffffffffffff"), (True, True, "0009-ffffffffffff")):
            with self.subTest(works=works, reported=reported), mock.patch.object(version_setup, "record", return_value=b"{}"), \
                    mock.patch.object(fs, "ci_result", return_value=None), \
                    mock.patch.object(versions, "install", return_value=self.ready()), \
                    mock.patch.object(version_setup, "can_run", lambda base, version, staged, home:
                                      versions.Run([], 0 if works or version != old else 1, "", "broken")):
                problem.write_text("x") if reported else problem.unlink(missing_ok=True)
                self.assertEqual(version_setup.prepare(self.home, self.base, True, [])["version"], wanted)

    def ready(self):
        version = self.base / "versions" / "0009-ffffffffffff"
        vs.put_mark(version, "ready", "env")
        vs.put_mark(version, "removed")         # so that pick() passes it over and each case installs
        return version


class Repair(Folder):
    def test_setup_reuses_only_a_runnable_version_for_the_requested_home(self):
        old = self.base / "versions" / "0001-aaaaaaaaaaaa"
        code = old / "code"
        code.mkdir(parents=True)
        other = self.tmp / "other"
        for home in (self.home, other):
            (home / "inputs").mkdir(parents=True)
        vs.put_mark(old, "confirmed")
        python = versions.env_python(self.base / "env" / "env")
        python.parent.mkdir(parents=True)
        python.touch()

        def run(command, *args):
            return versions.Run(command, 0 if Path(command[0]).is_file() else versions.NOT_STARTED, "", "")

        for name, folder, reuse in (("gone", self.home, False), ("", self.home, False), ("\0", self.home, False),
                                    ("env", other, False), ("env", self.home, True)):
            versions.set_home(code, folder)
            vs.put_mark(old, "ready", name)
            with (self.subTest(name=name, folder=folder), mock.patch.object(version_setup, "record", return_value=b"{}"),
                  mock.patch.object(version_setup, "verified", return_value=("url", "main", "b" * 40)),
                  mock.patch.object(versions, "renew"), mock.patch.object(versions, "fetch"),
                  mock.patch.object(versions, "interpreter", return_value=python),
                  mock.patch.object(versions, "call", side_effect=run) as call,
                  mock.patch.object(versions, "install", side_effect=versions.Failed("replacement")) as install):
                if reuse:
                    self.assertEqual(version_setup.prepare(self.home, self.base, True, [])["version"], old.name)
                    install.assert_not_called()
                    call.assert_called_once()
                else:
                    with self.assertRaisesRegex(versions.Failed, "replacement"):
                        version_setup.prepare(self.home, self.base, True, [])
                    install.assert_called_once()
                    call.assert_not_called()

    def test_setup_stages_logs_from_the_new_configuration_even_if_the_old_record_is_unreadable(self):
        local = self.home / "config" / "local.yaml"
        local.parent.mkdir(parents=True)
        logs = self.tmp / "game" / "Logs"
        logs.mkdir(parents=True)
        local.write_text(json.dumps({"paths": {"forever_root": str(logs.parent)}}))
        sample = logs / ("sample-" + versions.TEST_LOG)
        sample.write_text("fixture")
        record = destinations.record_path(self.home)
        record.parent.mkdir(parents=True)
        cfg = self.base / versions.SETTINGS
        cfg.parent.mkdir(parents=True)
        addon = logs.parent / "Interface" / "AddOns" / "ForeverProtLogger"
        for n, name in enumerate(("forever_root", "combat_logs_dir", "combat_log_archive", None)):
            if name:
                cfg.write_text(json.dumps(dict(home=str(self.home), url="origin", branch="main")))
                record.write_text(json.dumps(dict(addon=str(addon), within=None, paths={name: 5})))
            else:
                cfg.unlink()
                record.write_text("{")
            before = record.read_bytes()

            def stage(*args):
                scratch = versions.test_home(self.tmp / f"trial-{n}", self.home, *args[5:])
                self.assertEqual((scratch / "game" / "Logs" / sample.name).read_text(), "fixture")
                raise versions.Failed("end of staging")

            with (self.subTest(name=name), mock.patch.multiple(locations, HOME=self.home, CODE=self.home),
                  mock.patch.object(version_setup, "record", return_value=b"{}"),
                  mock.patch.object(version_setup, "verified", return_value=("origin", "main", "a" * 40)),
                  mock.patch.object(versions, "renew"), mock.patch.object(versions, "fetch"),
                  mock.patch.object(versions, "install", side_effect=stage),
                  self.assertRaisesRegex(versions.Failed, "end of staging")):
                version_setup.prepare(self.home, self.base, True, [])
            self.assertEqual(record.read_bytes(), before)

    def test_partial_record_cannot_block_the_installation_tests_that_repair_it(self):
        (self.base / "next").mkdir(parents=True)
        (self.base / versions.SETTINGS).write_text(json.dumps(dict(home=str(self.home), url="origin", branch="main")))
        record = destinations.record_path(self.home)
        record.parent.mkdir(parents=True)
        game = self.home / "game"
        held = dict(addon=str(game / "Interface" / "AddOns" / "ForeverProtLogger"), service=str(self.base), within=None)
        planned = json.dumps(dict(held, paths=dict(forever_root=str(game))))
        (self.base / "next" / record.name).write_text(planned)
        for n, bad in enumerate(({}, {"paths": []}, {"paths": None})):
            before = json.dumps({**held, **bad})
            record.write_text(before)
            with self.subTest(bad=bad), mock.patch.multiple(locations, HOME=self.home, CODE=self.home):
                version_setup.mend(self.home, self.base)
                versions.test_home(self.tmp / f"version-{n}", self.home)
                self.assertEqual(record.read_text(), planned)
                self.assertEqual(record.with_name(record.name + ".damaged").read_text(), before)
        valid = json.dumps(dict(held, paths={}))
        record.write_text(valid)
        version_setup.mend(self.home, self.base)
        self.assertEqual(record.read_text(), valid)

    def test_repair_preserves_valid_paths_and_replaces_unusable_ones(self):
        base = self.tmp / "service"
        with mock.patch.object(destinations, "live_service", return_value=base):
            cfg = base / versions.SETTINGS
            rec = destinations.record_path(self.home)
            rec.parent.mkdir(parents=True)
            (base / "next").mkdir(parents=True)
            addon = self.tmp / "game" / "Interface" / "AddOns" / "ForeverProtLogger"
            planned = {cfg: dict(home=str(self.home), url="origin", branch="main"),
                       rec: dict(addon=str(addon), paths={}, service=str(base), within=None)}
            for path, data in planned.items():
                (base / "next" / path.name).write_text(json.dumps(data))
            for key, path in (("addon", rec), ("home", cfg)):
                for value in (5, "", "x", None, str(self.tmp.anchor)):
                    with self.subTest(key=key, value=value):
                        for file, data in planned.items():
                            file.write_text(json.dumps(data, indent=2))
                        damaged = json.dumps({**planned[path], key: value})
                        path.write_text(damaged)
                        version_setup.belongs(self.home, base)
                        version_setup.mend(self.home, base)
                        self.assertIsNone(destinations.live_problem(self.tmp / "other"))
                        self.assertEqual(path.read_text(), json.dumps(planned[path]))
                        self.assertEqual(path.with_name(path.name + ".damaged").read_text(), damaged)
                        other = rec if path == cfg else cfg
                        self.assertEqual(other.read_text(), json.dumps(planned[other], indent=2))
            cfg.write_text(json.dumps(dict(planned[cfg], home=str(self.tmp / "elsewhere"))))
            with self.assertRaises(versions.Failed):
                version_setup.belongs(self.home, base)

    def test_settings_stay_in_place_if_replacement_fails(self):
        self.base.mkdir()
        settings = self.base / versions.SETTINGS
        settings.write_bytes(b"damaged")
        record = destinations.record_path(self.home)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps(dict(within=[str(self.tmp)], paths={})))
        (self.base / "next").mkdir()
        (self.base / "next" / versions.SETTINGS).write_bytes(b"new")
        write = version_setup.write

        def refuse(path, data):
            if path == settings:
                raise PermissionError("locked")
            write(path, data)

        with mock.patch.object(version_setup, "write", refuse), self.assertRaises(PermissionError):
            version_setup.mend(self.home, self.base)
        self.assertEqual(settings.read_bytes(), b"damaged")
        self.assertEqual(settings.with_name(settings.name + ".damaged").read_bytes(), b"damaged")

    def test_an_inconclusive_startup_check_does_not_replace_the_current_version(self):
        current = self.base / "versions" / "0002-bbbbbbbbbbbb"
        vs.put_mark(current, "ready", "env")
        vs.put_mark(current, "confirmed")
        for code in (versions.TIMED_OUT, versions.NOT_STARTED):
            with (self.subTest(code=code), mock.patch.object(version_setup, "record", return_value=b"{}"),
                  mock.patch.object(version_setup, "verified", return_value=("url", "main", "a" * 40)),
                  mock.patch.object(versions, "renew"), mock.patch.object(versions, "fetch"),
                  mock.patch.object(version_setup, "can_run", return_value=subprocess.CompletedProcess([], code, "", "lost")),
                  mock.patch.object(versions, "install") as install):
                with self.assertRaises(versions.Failed):
                    version_setup.prepare(self.home, self.base, True, [])
                install.assert_not_called()

    def test_installation_is_reported_before_the_version_counts_as_working(self):
        watcher = vs.Watcher()
        current = self.base / "versions" / "0002-bbbbbbbbbbbb"
        report = mock.Mock(side_effect=[False, True])
        with (mock.patch.object(vs, "VERSION", current), mock.patch.object(vs, "health", report),
              mock.patch.object(vs, "note")):
            vs.settle(watcher, "bbbbbbb")
            self.assertFalse(vs.marked(current, "proven"))
            vs.settle(watcher, "bbbbbbb")
            self.assertTrue(vs.marked(current, "proven"))
            self.assertEqual(report.call_count, 2)


class Service(Folder):
    def setUp(self):
        super().setUp()
        self.work = self.home / "inputs" / "auto"
        self.work.mkdir(parents=True)
        self.version = self.add("0002-bbbbbbbbbbbb", "ready", "confirmed")
        self.patched((vs, "WORK", self.work), (fs, "WORK", self.work), (vs, "HOME", self.home), (vs, "VERSION", self.version),
                     (locations, "CODE", self.version / "code"), (locations, "HOME", self.home), (locations, "WORK", self.work),
                     (fs, "health", mock.Mock()), (vs, "health", mock.Mock()))
        (self.base / versions.SETTINGS).write_text(json.dumps({"home": str(self.home), "url": "x", "branch": "main"}))
        destinations.record_path(self.home).write_text(json.dumps({"paths": {}, "service": str(self.base), "within": [str(self.tmp)]}))
        checkout_lock.pulse(self.work)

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

    def test_a_version_the_launcher_passes_over_does_not_take_over(self):
        """The launcher can't write its marks. Handing over would bring this version straight back."""
        new = self.add("0003-cccccccccccc", "ready")
        for until, leaves in ((time.time() + 60, False), (time.time() - 60, True)):
            with mock.patch.object(os, "environ", {**os.environ, vs.version_marks.SKIP: f"{new.name}={until}"}):
                self.assertEqual(vs.give_way(self.base, mock.Mock(), {}), leaves)

    def test_a_service_that_can_not_be_stopped_keeps_the_new_one_from_starting(self):
        """Windows can refuse to end a process or to say whether it runs. Only a lock that is free shows that it ended."""
        self.patched((vs, "check", mock.Mock()), (child_process, "LEAVE_S", 0), (child_process, "END_WAIT_S", 0),
                     (child_process, "end_holder", mock.Mock()))
        for held in ("service.lock", "watcher.lock"):
            with self.subTest(held), vs.version_marks.only_one(self.work / held), self.assertRaises(BlockingIOError):
                vs.start(self.base)
        vs.check.assert_not_called()

    def test_a_version_the_installer_stopped_neither_starts_nor_takes_over(self):
        """The installer restored the earlier task, but could not end this version's service."""
        (self.version / "code" / locations.HOME_FILE).write_text(str(self.home), encoding="utf-8")
        self.assertTrue(vs.take_over())
        (self.work / locations.STOPPED).write_text("", encoding="utf-8")
        self.assertFalse(locations.publisher(self.version / "code"))
        (self.work / locations.PUBLISHER).unlink()
        self.assertFalse(vs.take_over())
        self.assertFalse((self.work / locations.PUBLISHER).exists())
        self.patched((fs, "only_service", mock.Mock()), (fs, "saved_variables", lambda: str(self.tmp / "a/b/c/d/e/f.lua")),
                     (fs, "UsageMeter", mock.Mock()), (vs.service_health, "Heartbeat", mock.Mock()),
                     (fs, "deploy", mock.Mock()))
        self.assertEqual(vs.start(self.base), vs.STOPPED)
        fs.only_service.assert_not_called()             # it would end the restored service
        watcher = mock.Mock()
        self.assertEqual(vs.serve(self.base, versions.load_settings(self.base), watcher), vs.STOPPED)
        watcher.keep_running.assert_not_called()
        fs.deploy.assert_not_called()

    def test_damaged_state_is_ignored(self):
        path = self.work / vs.STATE
        for text in ("null", "[]", "3", "{", '{"waiting_since": "x", "not_started": 3, "attempts": null}'):
            path.write_text(text, encoding="utf-8")
            self.assertEqual(fs.load_state(path), {}, text)
        path.write_text('{"waiting_since": 5, "not_started": "x"}', encoding="utf-8")
        self.assertEqual(fs.load_state(path), {"waiting_since": 5, "not_started": "x"})

    def test_a_hold_ends_when_the_other_version_is_withdrawn(self):
        other, state = self.add("0003-cccccccccccc", "ready"), {}
        with checkout_lock.checkout_lock(self.work):
            vs.give_way(self.base, mock.Mock(), state)
        vs.put_mark(other, "rejected")
        self.assertFalse(vs.give_way(self.base, mock.Mock(), state))
        self.assertFalse(checkout_lock.builds_held(self.work))

    def candidate(self, watcher):
        """A new version whose watcher is the given script, beside the version that publishes now."""
        new = self.add("0003-cccccccccccc", "ready")
        (new / "code" / locations.HOME_FILE).write_text(str(self.home), encoding="utf-8")
        (new / "code" / "pipeline").mkdir()
        (new / "code" / "pipeline" / "fpl_refresh.py").write_text(watcher, encoding="utf-8")
        (self.work / locations.PUBLISHER).write_text(self.version.name)
        self.patched((vs, "VERSION", new), (locations, "CODE", new / "code"), (fs, "ROOT", new / "code"),
                     (vs, "check", mock.Mock()))
        return new

    def refused(self, new, reason):
        with mock.patch.object(vs, "serve") as serve, self.assertRaisesRegex(vs.NotStarted, reason):
            vs.start(self.base)
        serve.assert_not_called()
        self.assertEqual((self.work / locations.PUBLISHER).read_text(), self.version.name)
        self.assertFalse(vs.marked(new, "confirmed") or (self.base / "up").exists())
        self.assertFalse((self.work / "watcher.pid").exists())

    def test_nothing_is_published_before_the_check(self):
        new = self.candidate("raise SystemExit('must not start')")
        vs.check.side_effect = vs.NotStarted("no")
        self.refused(new, "no")
        self.assertFalse((self.work / "watcher.log").exists())

    def test_a_version_whose_watcher_stops_is_not_confirmed(self):
        new = self.candidate("raise SystemExit(5)")
        self.refused(new, "exit code 5")

    def test_a_version_whose_watcher_stops_after_two_passes_is_not_confirmed(self):
        new = self.candidate(f"open({str(self.work / checkout_lock.PULSE)!r}, 'a').write('..'); raise SystemExit(5)")
        self.refused(new, "exit code 5")

    def test_a_version_whose_watcher_hangs_is_not_confirmed(self):
        new = self.candidate("import time; time.sleep(60)")
        self.patched((vs, "TRIAL_LIMIT_S", 1))
        self.refused(new, "did not get through 3 passes")

    def test_a_version_whose_watcher_runs_is_confirmed_and_then_publishes(self):
        new = self.candidate(f"import time; open({str(self.work / checkout_lock.PULSE)!r}, 'a').write('...'); time.sleep(60)")
        (self.work / checkout_lock.PULSE).write_text("....")            # left by an earlier watcher

        def serve(_base, _settings, watcher):
            self.assertTrue(watcher.runs() and vs.marked(new, "confirmed") and (self.base / "up").exists())
            self.assertEqual((self.work / locations.PUBLISHER).read_text(), self.version.name)
            with checkout_lock.checkout_lock(self.work):                # a build: the right to publish waits for its end
                self.assertFalse(vs.take_over())
            self.assertEqual((self.work / locations.PUBLISHER).read_text(), self.version.name)
            self.assertTrue(vs.take_over())
            self.assertEqual((self.work / locations.PUBLISHER).read_text(), new.name)
            return 0
        with mock.patch.object(vs, "serve", serve):
            self.assertEqual(vs.start(self.base), 0)

    def test_the_version_before_runs_when_the_watcher_keeps_stopping(self):
        watcher, now = vs.Watcher(), 1000.0
        self.patched((vs.Watcher, "start", lambda w: setattr(w, "proc", mock.Mock(returncode=1)) or setattr(w, "started", now)))
        watcher.start()
        for lasted, code, failures in ((5, 1, 1), (vs.STEADY_S, 1, 0), (5, 0, 0), (90, 1, 1), (90, 1, 2), (90, 1, 3)):
            watcher.proc.returncode, watcher.proc.poll.return_value = code, code
            now += lasted
            watcher.wait_until = 0
            watcher.keep_running(now)
            watcher.wait_until, _ = 0, watcher.proc or watcher.start()
            self.assertEqual(watcher.failures, failures, (lasted, code))
            vs.rest(self.base, watcher)
            self.assertFalse(vs.marked(self.version, "resting"))        # there is no other version
        self.assertEqual([call.args[1] for call in vs.health.call_args_list], [False] * 4)
        other = self.add("0001-aaaaaaaaaaaa", "ready", "confirmed", "resting")
        vs.put_mark(self.version, "proven")
        vs.rest(self.base, watcher)
        self.assertFalse(vs.marked(self.version, "resting"))            # the other one rests too
        (other / "marks" / "resting").unlink()
        vs.rest(self.base, watcher)
        self.assertTrue(vs.marked(self.version, "resting"))
        for mark in ("resting", "proven"):              # one that never worked for long gives way at its first failure
            (self.version / "marks" / mark).unlink()
        watcher.failures = 0
        vs.rest(self.base, watcher)
        self.assertFalse(vs.marked(self.version, "resting"))
        watcher.failures = 1
        vs.rest(self.base, watcher)
        self.assertTrue(vs.marked(self.version, "resting"))
        self.assertTrue(vs.give_way(self.base, mock.Mock(), {}))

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
        vs.put_mark(self.version, "proven")
        with self.assertRaises(KeyboardInterrupt):
            vs.serve(self.base, versions.load_settings(self.base), mock.Mock(started=0.0, failures=0), stop)
        self.assertEqual(done, ["looked"])

    def test_files_that_can_not_be_read_now_end_nothing(self):
        """Neither the service nor its watcher. The next pass asks again."""
        def stop(_seconds):
            raise KeyboardInterrupt
        self.patched((fs, "saved_variables", lambda: str(self.tmp / "a/b/c/d/e/f.lua")), (fs, "UsageMeter", mock.Mock()),
                     (vs.service_health, "Heartbeat", mock.Mock()), (vs, "take_over", lambda: True),
                     (vs, "deploy", mock.Mock(__name__="deploy")), (vs.versions, "clean", mock.Mock(__name__="clean")),
                     (vs.Follower, "follow", mock.Mock(__name__="follow")), (vs.Updates, "look", mock.Mock(__name__="look")),
                     (vs, "note", self.notes.append))
        (self.work / vs.STATE).mkdir()
        vs.version_marks.put_mark(self.version, "proven")
        for module, name in ((locations, "there"), (vs, "pick"), (vs, "marked")):
            watcher = mock.Mock(started=0.0, failures=0, silent_since=None)
            unread = mock.Mock(side_effect=PermissionError("in use"), __name__=name)
            with self.subTest(name), mock.patch.object(module, name, unread), self.assertRaises(KeyboardInterrupt):
                vs.serve(self.base, versions.load_settings(self.base), watcher, stop)
            watcher.keep_running.assert_called()
            watcher.stop.assert_not_called()
            vs.Updates.look.assert_called_once()
            self.assertEqual(vs.versions.clean.called, name != "marked")
            vs.Updates.look.reset_mock()
            vs.versions.clean.reset_mock()
        self.assertIn("load_state failed", self.notes[0])

    def test_a_message_that_a_person_has_open_does_not_end_the_service(self):
        """The launcher's message that no version works. Windows refuses to delete a file that another program holds."""
        problem, unlink, seen = self.work / fs.PROBLEM, Path.unlink, []

        def held_at_first(path, missing_ok=False):
            if path == problem and not seen:
                raise PermissionError("in use")
            unlink(path, missing_ok)

        def wait(_seconds):
            seen.append(problem.exists())
            if len(seen) == 2:
                raise KeyboardInterrupt
        watcher = mock.Mock(return_value=mock.Mock(started=0.0, failures=0, silent_since=None))
        self.patched((fs, "saved_variables", lambda: str(self.tmp / "a/b/c/d/e/f.lua")), (fs, "CHECK_S", 0),
                     (fs, "UsageMeter", mock.Mock()), (fs, "Watcher", watcher), (vs, "Watcher", watcher),
                     (fs, "only_service", contextlib.nullcontext), (vs, "take_over", lambda: True),
                     (vs.service_health, "Heartbeat", mock.Mock()), (fs.time, "sleep", wait),
                     (vs, "serve", functools.partial(vs.serve, wait=wait)), (Path, "unlink", held_at_first))
        for module, part in ((vs, "check"), (vs, "deploy"), (vs.versions, "clean"), (vs.Follower, "follow"),
                             (vs.Updates, "look")):
            self.patched((module, part, mock.Mock(__name__=part)))
        for service, start in (("checkout", lambda: fs.serve_alone(False)), ("version", lambda: vs.start(self.base))):
            seen.clear()
            problem.write_text("no version works", encoding="utf-8")
            with self.subTest(service), self.assertRaises(KeyboardInterrupt):
                start()
            self.assertEqual(seen, [True, False])

    def test_the_pc_is_not_taken_while_nobody_can_say_whose_it_is(self):
        with mock.patch.object(locations, "there", side_effect=PermissionError("in use")), self.assertRaises(OSError):
            vs.take_over()
        self.assertFalse((self.work / locations.PUBLISHER).exists())

    def test_a_watcher_that_hangs_is_stopped_and_counts_as_failed(self):
        watcher, now = vs.Watcher(), 1000.0
        self.patched((vs.Watcher, "start", lambda w: setattr(w, "started", now)))
        process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        watcher.proc, watcher.started = process, now
        checkout_lock.pulse(self.work)
        pulse = self.work / checkout_lock.PULSE
        os.utime(pulse, (time.time() - 1000,) * 2)
        with checkout_lock.checkout_lock(self.work):                # a long build
            watcher.keep_running(now + 5000)
        self.assertTrue(watcher.runs() and watcher.silent_since is None)
        with mock.patch.object(vs.version_marks, "written", side_effect=PermissionError("in use")):
            watcher.keep_running(now + 5000)
        self.assertTrue(watcher.runs() and watcher.silent_since is None)
        watcher.keep_running(now + 5000)
        watcher.keep_running(now + 5000 + vs.STEADY_S)
        self.assertTrue(watcher.runs())
        watcher.keep_running(now + 5001 + vs.STEADY_S)
        self.assertEqual(watcher.failures, 1)
        self.assertIsNotNone(process.poll())

    def test_the_game_hears_of_an_installed_update_when_its_watcher_has_run_for_ten_minutes(self):
        clock, said = [1000.0], []
        watcher = vs.Watcher()
        self.patched((fs, "saved_variables", lambda: str(self.tmp / "a/b/c/d/e/f.lua")), (fs, "UsageMeter", mock.Mock()),
                     (vs.service_health, "Heartbeat", mock.Mock()), (fs, "addon_differs", mock.Mock(side_effect=[["A"], []])),
                     (fs, "deploy", lambda dest: (True, "")), (vs.Follower, "follow", mock.Mock(__name__="follow")),
                     (vs.Updates, "look", mock.Mock(__name__="look")), (vs.time, "monotonic", lambda: clock[0]),
                     (vs.Watcher, "start", lambda w: setattr(w, "proc", mock.Mock(**{"poll.return_value": None}))
                      or setattr(w, "started", clock[0])))
        (self.version / "code" / locations.HOME_FILE).write_text(str(self.home), encoding="utf-8")

        def wait(_seconds):
            fs.addon_differs.side_effect = None
            fs.addon_differs.return_value = []
            said.append([call.args[2] for call in vs.health.call_args_list])
            clock[0] += vs.STEADY_S - 1 if len(said) == 1 else 1
            self.assertEqual(vs.marked(self.version, "proven"), len(said) == 3)
            self.assertEqual(vs.Follower.follow.called, len(said) == 3)
            if len(said) == 3:
                raise KeyboardInterrupt
        with mock.patch.object(fs, "CHECK_S", 1), self.assertRaises(KeyboardInterrupt):
            vs.serve(self.base, versions.load_settings(self.base), watcher, wait)
        trying = "Trying update bbbbbbb. Its addon is copied; /reload loads it."
        self.assertEqual(said, [[trying], [trying], [trying, "Installed bbbbbbb."]])

    def test_a_newer_version_that_can_not_start_is_reported_once(self):
        state = {}
        vs.report_unstarted(self.base, state)
        self.add("0003-cccccccccccc", "ready", "start-1", "start-2", "start-3")
        for _ in range(2):
            vs.report_unstarted(self.base, state)
        [said] = vs.health.call_args_list
        self.assertEqual(said.args[:2], ("update", False))
        self.assertIn("ccccccc does not keep running", said.args[2])

    def test_the_right_to_publish_waits_for_the_refresh_lock(self):
        with checkout_lock.checkout_lock(self.work):
            self.assertFalse(vs.take_over())
        self.assertTrue(vs.take_over())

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
