"""Installing and starting versions of the PC service with a fault at every step, and with two faults together.

A step is a git, venv, pip or test command, a file put in its place, or a copy of the addon. At each step the service
ends, the whole PC goes off, the step fails once, or it fails until later. Git is real, and so are the launcher, the
service's start and loop, the marks and the history files. Environments, the tests, deploy.ps1 and the table build are
stand-ins that say which version they came from. After every step the same must hold: the game and the tables come from a
confirmed version, no recorded session is lost, local files stay, and with the fault gone the newest good version runs.

FPL_ALL_FAULTS=1 tries every step and many more pairs than a normal run."""
from contextlib import ExitStack
import itertools
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import checkout_lock, child_process, destinations, history_files, history_readers, history_restore, locations, service_launcher, versions
from pipeline import pc_service as fs
from pipeline import version_service as vs

ALL = bool(os.environ.get("FPL_ALL_FAULTS"))
ADDON = "addon/ForeverProtLogger"
HISTORY = "dungeon-history.json"
KINDS = ("service ends", "PC goes off", "once", "until later")
STOPPED = "installer stops the versions"     # it goes back to the old service, and this version can't be ended
REAL_TIME, REAL_REPLACE = time.time, os.replace


class Ended(BaseException):
    """The service's process ends here."""


class Off(BaseException):
    """The PC goes off here."""


class Enough(BaseException):
    """The test has seen enough passes of the service's loop."""


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


# name: (result of its tests, how far it gets, the format of its history file). The watcher of "mute" stops at its start,
# that of "hung" never finishes a pass, that of "brief" stops as soon as it may publish, and that of "sleepy" hangs then.
COMMITS = {"good": ("pass", "runs", 3), "bad": ("fail", "runs", 3), "dead": ("pass", "check fails", 3),
           "mute": ("pass", "watcher stops", 3), "hung": ("pass", "watcher hangs", 3), "brief": ("pass", "watcher is brief", 4),
           "sleepy": ("pass", "watcher falls asleep", 4),
           "newer": ("pass", "runs", 4), "last": ("pass", "runs", 4)}
NEVER_PUBLISH = ("bad", "dead", "mute", "hung")


@unittest.skipUnless(shutil.which("git"), "needs git")
class Faults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        origin, dev = cls.root / "origin.git", cls.root / "dev"
        git(cls.root, "init", "--bare", "-q", "-b", "main", str(origin))
        git(cls.root, "clone", "-q", str(origin), str(dev))
        git(dev, "checkout", "-q", "-b", "main")
        cls.commits = {}
        for name, verdict in COMMITS.items():
            files = {f"{ADDON}/A.lua": f"-- {name}\n", f"{ADDON}/ForeverProtLogger.toc": f"## Version: {name}\nA.lua\n",
                     "name.txt": name, "verdict.json": json.dumps(verdict), versions.LOCK: "a\n" if name == "good" else "b\n",
                     ".gitignore": "inputs/\n.venv/\n/.data-home\n"}
            for path, text in files.items():
                (dev / path).parent.mkdir(parents=True, exist_ok=True)
                (dev / path).write_text(text, encoding="utf-8", newline="\n")
            git(dev, "add", "-A")
            git(dev, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", name)
            git(dev, "push", "-q", "origin", "main")
            cls.commits[name] = git(dev, "rev-parse", "HEAD")
        cls.names = {commit[:12]: name for name, commit in cls.commits.items()}
        cls.origin = origin

    def setUp(self):
        self.steps, self.faults, self.failing, self.log = 0, {}, set(), []
        self.offset = 0.0
        stack = self.enterContext(ExitStack())
        real_call = versions.call

        def call(command, limit, cwd, env=None):
            words = [Path(command[0]).name, *command[1:]]
            verb = next((w for w in words[1:] if not w.startswith("-") and w != "core"), "")
            if verb in ("clone", "fetch", "checkout", "init", "merge") and self.at(f"git {verb}"):
                return subprocess.CompletedProcess(command, 1, "", "no")
            return real_call(command, limit, cwd, env)

        def replace(source, target, **kw):
            if self.at(f"write {Path(target).name}"):
                raise OSError("disk full")
            REAL_REPLACE(source, target, **kw)
            self.stamp(Path(target))
        for target, name, value in (
                (versions, "call", call), (os, "replace", replace), (time, "time", lambda: REAL_TIME() + self.offset),
                (versions, "environment", self.environment), (versions, "run_tests", self.run_tests),
                (vs, "check", self.check), (fs, "deploy", self.deploy), (vs, "Watcher", lambda: StandIn(self)),
                (fs, "UsageMeter", mock.Mock), (fs, "health", mock.Mock()),
                (vs, "health", mock.Mock()), (fs, "ci_result", lambda *a: None), (child_process, "LEAVE_S", 0),
                (vs.service_health, "Heartbeat", mock.Mock), (service_launcher, "note", lambda base, text: None)):
            stack.enter_context(mock.patch.object(target, name, value))

    def world(self, upstream):
        """A PC whose confirmed version is the good one, with a session on record and a new commit upstream."""
        self.steps, self.faults, self.failing, self.offset = 0, {}, set(), 0.0
        # The first world is kept and copied back to the same path for each scenario.
        case, first = self.root / "case", self.root / f"first-{type(self).__name__}"
        self.home, self.base, self.dest = case / "home", case / "service", case / "game"
        self.work = self.home / "inputs" / "auto"
        self.settings = versions.Settings(self.home, str(self.origin), "main")
        versions.delete(case)               # with git's read-only files
        git(self.origin, "update-ref", "refs/heads/main", self.commits["good"])
        if first.exists():
            shutil.copytree(first, case)
        else:
            self.make_world()
            shutil.copytree(case, first)
        self.sessions = 1 + 1                   # the one on record and the one of the first build
        self.running = "good"
        git(self.origin, "update-ref", "refs/heads/main", self.commits[upstream])
        self.steps, self.log = 0, []

    def make_world(self):
        self.home.parent.mkdir()
        git(self.home.parent, "clone", "-q", str(self.origin), str(self.home))
        self.work.mkdir(parents=True)
        (self.home / "notes.txt").write_text("mine", encoding="utf-8")
        self.sessions = 0
        self.record(3)
        self.base.mkdir()
        destinations.record_path(self.home).write_text(json.dumps({"addon": str(self.dest), "service": str(self.base),
                                                                   "within": [str(self.root)]}), encoding="utf-8")
        (self.base / versions.SETTINGS).write_text(json.dumps({"home": str(self.home), "url": str(self.origin),
                                                               "branch": "main"}), encoding="utf-8")
        versions.fetch(self.base, self.settings)
        versions.install(self.base, self.commits["good"], None, self.settings, [])
        self.go()
        self.assertEqual((self.running, self.built(), self.sessions), ("good", "good", 2))

    def stamp(self, *paths):
        """Give files the time of the test's clock; the system gave them the real time."""
        for path in paths or versions.versions(self.base):
            if path.stat().st_mtime < REAL_TIME() + 1 < time.time():
                os.utime(path, (time.time(), time.time()))

    def name_of(self, version):
        return self.names[version.name.partition("-")[2]]

    def at(self, name):
        """Count a step. True when it must fail."""
        self.steps += 1
        self.log.append(name)
        kind = self.faults.get(self.steps)
        if kind == "service ends":
            raise Ended
        if kind == "PC goes off":
            raise Off
        if kind == STOPPED:
            (self.work / locations.STOPPED).write_text("", encoding="utf-8")
            (self.work / locations.PUBLISHER).unlink(missing_ok=True)
            self.stopped_at = name
        if kind == "until later":
            self.failing.add(name)
        return kind == "once" or name in self.failing

    # stand-ins

    def environment(self, base, lock):
        env = base / "env" / lock.read_text(encoding="utf-8").strip()
        if not (env / versions.COMPLETE).exists():
            env.mkdir(parents=True, exist_ok=True)
            if self.at("pip"):
                raise versions.Failed("no packages")
            (env / versions.COMPLETE).write_text("{}", encoding="utf-8")
        return env

    def run_tests(self, version, env, changed):
        self.assertNotEqual(locations.home(version / "code"), self.home, "tests must not see the real data")
        self.assertTrue(locations.publisher(version / "code"))
        if self.at("tests"):
            return subprocess.CompletedProcess([], versions.TIMED_OUT, "", "")
        verdict = json.loads((version / "code" / "verdict.json").read_text(encoding="utf-8"))
        return subprocess.CompletedProcess([], 0 if verdict[0] == "pass" else 1, "", "F")

    def check(self):
        if self.at("check"):
            raise vs.NotStarted("not now")
        problem = versions.damage(vs.VERSION)
        problems = history_restore.check(self.work)
        if problem or problems or json.loads((vs.locations.CODE / "verdict.json").read_text(encoding="utf-8"))[1] == "check fails":
            raise vs.NotStarted(f"{problem} {problems}")

    def deploy(self, dest):
        """deploy.ps1 replaces the files one after another, the .toc last, so it can stop between them."""
        self.assert_may_publish()
        dest.mkdir(exist_ok=True)
        for name in ("A.lua", "ForeverProtLogger.toc"):
            if self.at(f"deploy {name}"):
                return False, "no"
            shutil.copyfile(locations.CODE / ADDON / name, dest / name)
        return True, ""

    def assert_may_publish(self):
        self.assertTrue(service_launcher.marked(vs.VERSION, "confirmed"))
        self.assertTrue(locations.publisher(locations.CODE))
        self.assertNotIn(self.name_of(vs.VERSION), NEVER_PUBLISH)

    def record(self, number):
        """A build adds one session to the history in its version's format; formats differ in the entry's shape."""
        path = self.work / HISTORY
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"version": number, "sessions": {}}
        self.assertEqual(data["version"], number, "a build read history in another version's format")
        data["sessions"][f"s{self.sessions + 1}"] = {"format": number}
        self.assertTrue(all(entry["format"] == number for entry in data["sessions"].values()))
        history_files.write_json(path, data, json.dumps(data))
        self.sessions += 1

    # the PC

    def run_version(self, base, version):
        """service_launcher.run_version with the version's service in this process, for a few passes of its loop."""
        self.running, self.passes = self.name_of(version), 0
        code = version / "code"
        number = json.loads((code / "verdict.json").read_text(encoding="utf-8"))[2]
        stores = {HISTORY: history_files.Store(number, "version", ("sessions",))}

        def convert(data):
            return {**data, "version": 4, "sessions": {key: {"format": 4} for key in data["sessions"]}}
        with ExitStack() as stack:
            for target, name, value in (
                    (locations, "CODE", code), (locations, "HOME", self.home), (locations, "WORK", self.work),
                    (vs, "VERSION", version), (vs, "WORK", self.work), (vs, "HOME", self.home), (fs, "ROOT", code),
                    (fs, "WORK", self.work), (fs, "saved_variables", lambda: "sv"),
                    (vs.table_install, "addon_dir", lambda sv: self.dest),
                    (history_files, "STORES", stores), (history_restore, "CONVERTERS", {HISTORY: {3: convert}}),
                    (history_readers, "usable", lambda *_: True), (history_readers, "fit", lambda *_: True)):
                stack.enter_context(mock.patch.object(target, name, value))
            stack.enter_context(mock.patch.object(vs.serve, "__defaults__", (self.passed,)))
            try:
                return vs.start(base), service_launcher.STEADY_S
            except (vs.NotStarted, OSError, ValueError, versions.Failed) as exc:
                self.said = exc
                return 1, 0
            except Ended:
                return 1, service_launcher.STEADY_S if self.passes else 0

    def passed(self, _seconds):
        """The time between two passes of the service's loop. After the first ones it is longer, so that the version is
        proven or rests within a few passes."""
        self.passes += 1
        self.stamp()
        self.offset += fs.CHECK_S if self.passes < 3 else 300
        self.holds()
        if self.passes > 2 and service_launcher.marked(vs.VERSION, "proven") or self.passes > 12:
            raise Enough

    def go(self, rounds=14):
        """The launcher from its start until the service has run a while or nothing changes any more."""
        launcher = service_launcher.Launcher(self.base, wait=lambda s: None, run=self.run_version)
        try:
            with mock.patch.object(time, "monotonic", lambda: REAL_TIME() + self.offset):
                for _ in range(rounds):
                    try:
                        launcher.once()
                    except OSError:
                        pass
                    self.holds()
        except Enough:
            pass
        except (Off, Ended):             # in the launcher itself, which the task or the next logon starts again
            self.go(rounds)
        self.holds()
        # A version to go back to is whole at every moment, whatever happened to the one being installed.
        self.assertTrue(any(versions.damage(v) is None for v in versions.versions(self.base)
                            if service_launcher.marked(v, "confirmed") and not service_launcher.marked(v, "removed")))

    def holds(self):
        """What must be true at every moment."""
        installed = (self.dest / "A.lua").read_text(encoding="utf-8").split()[1] if (self.dest / "A.lua").exists() else "good"
        self.assertNotIn(installed, NEVER_PUBLISH)
        table = self.work / "table.txt"
        self.assertNotIn(table.read_text(encoding="utf-8") if table.exists() else "good", NEVER_PUBLISH)
        named = self.work / locations.PUBLISHER
        self.assertNotIn(named.read_text(encoding="utf-8") if named.exists() else "", [
            v.name for v in versions.versions(self.base) if self.name_of(v) in NEVER_PUBLISH])
        for version in versions.versions(self.base):
            self.assertFalse(service_launcher.marked(version, "proven") and self.name_of(version) in (*NEVER_PUBLISH, "brief", "sleepy"))
        self.assertEqual((self.home / "notes.txt").read_text(encoding="utf-8"), "mine")
        found = set()
        for path in (self.work / HISTORY, *(p for p in (self.work / history_files.KEPT).rglob("*.json") if p.is_file())):
            found |= set(json.loads(path.read_text(encoding="utf-8"))["sessions"])
        self.assertEqual(found, {f"s{i + 1}" for i in range(self.sessions)}, "recorded sessions were lost")

    def recovers(self, expected):
        """With the faults gone, time alone brings the PC to the expected version, whole and publishing."""
        self.faults, self.failing = {}, set()
        for _ in range(3):
            self.offset += service_launcher.REST_S + 1
            self.go()
            if self.running == expected and self.built() == expected:
                break
        self.assertEqual((self.running, self.built()), (expected, expected))
        self.assertEqual((self.dest / "A.lua").read_text(encoding="utf-8").split()[1], expected)
        self.assertEqual((self.dest / "ForeverProtLogger.toc").read_text(encoding="utf-8").split()[2], expected)
        history = json.loads((self.work / HISTORY).read_text(encoding="utf-8"))
        self.assertEqual(len(history["sessions"]), self.sessions)
        self.assertFalse(checkout_lock.builds_held(self.work))
        self.assertEqual(git(self.home, "status", "--porcelain"), "?? notes.txt")
        self.assertEqual(git(self.home, "rev-parse", "HEAD"), self.commits[expected])

    def built(self):
        return (self.work / "table.txt").read_text(encoding="utf-8")

    def scenario(self, upstream, faults):
        expected = upstream if upstream in ("newer", "last") else "good"
        with self.subTest(upstream=upstream, faults=faults):
            self.world(upstream)
            self.faults = dict(faults)
            self.go()
            self.recovers(expected)
            if expected == "good":                      # a refused commit doesn't block the one after it
                git(self.origin, "update-ref", "refs/heads/main", self.commits["last"])
                self.recovers("last")

    def steps_of(self, upstream):
        self.world(upstream)
        self.go()
        return self.steps

    def test_without_faults(self):
        for upstream in COMMITS:
            if upstream != "good":
                self.scenario(upstream, ())

    def test_a_fault_at_every_step(self):
        for upstream in ("newer", "dead", "bad", "mute", "brief", "sleepy"):
            steps = self.steps_of(upstream)
            self.assertGreater(steps, 10)
            choices = [(step, kind) for step in range(1, steps + 1) for kind in KINDS]
            for step, kind in choices if ALL else random.Random(7).sample(choices, 3):
                self.scenario(upstream, ((step, kind),))

    def test_two_faults_together(self):
        for upstream in ("newer", "brief"):
            steps = self.steps_of(upstream)
            pairs = [pair for pair in itertools.combinations(itertools.product(range(1, steps + 4), KINDS), 2)
                     if pair[0][0] < pair[1][0]]
            for pair in random.Random(11).sample(pairs, 300 if ALL else 3):
                self.scenario(upstream, pair)

    def after_stop(self, upstream, faults):
        """The version goes on running, at whatever step it is, after the installer went back to the old service. Then it
        starts late, the old service uses the data, and the versions run again."""
        with self.subTest(upstream=upstream, faults=faults):
            self.world(upstream)
            self.stopped_at, self.faults = None, dict(faults)
            seen = []
            with mock.patch.object(vs, "take_over", side_effect=vs.take_over) as took:
                try:
                    self.go()
                except SystemExit as end:
                    self.assertEqual(end.code, 0)
                if self.stopped_at is None:
                    return False                    # an earlier fault ended the run before that step
                self.faults, self.failing = {}, set()
                for _ in range(2):                  # what was left of it, and a launcher that starts late
                    for version in versions.versions(self.base):        # a rejected one still names its test folder
                        if (version / "code").exists() and locations.home(version / "code") == self.home:
                            self.assertFalse(locations.publisher(version / "code"))
                    seen.append([p.read_bytes() if p.exists() else b"" for p in (
                        self.work / HISTORY, self.work / "table.txt", self.dest / "A.lua")])
                    self.offset += service_launcher.REST_S + 1
                    took.reset_mock()
                    with self.assertRaises(SystemExit):
                        self.go()
                    took.assert_not_called()
            self.assertEqual(*seen)
            # The old service: the good code in the checkout, which reads format 3.
            with mock.patch.object(history_files, "STORES", {HISTORY: history_files.Store(3, "version", ("sessions",))}), \
                    mock.patch.object(history_restore, "CONVERTERS", {}), \
                    mock.patch.multiple(history_readers, usable=lambda *_: True, fit=lambda *_: True), \
                    mock.patch.object(fs, "WORK", self.work):
                self.assertTrue(fs.prepare_history())
                self.record(3)
            (self.work / "table.txt").write_text("good", encoding="utf-8")
            self.holds()
            service_launcher.claim(self.base, REAL_TIME() + 1)                           # moved again
            self.recovers(upstream if upstream == "newer" else "good")
            return True

    def test_a_version_the_installer_stopped_never_publishes_again(self):
        for upstream in ("newer", "brief", "mute"):
            steps = self.steps_of(upstream)
            singles = [((step, STOPPED),) for step in range(1, steps + 1)]
            pairs = [((first, kind), (second, STOPPED)) for first, second in itertools.combinations(range(1, steps + 4), 2)
                     for kind in KINDS]
            rng = random.Random(13)
            tried = [self.after_stop(upstream, faults) for faults in (
                *(singles if ALL else rng.sample(singles, 3)), *rng.sample(pairs, 150 if ALL else 2))]
            self.assertTrue(any(tried))

    def test_back_to_an_older_history_format_and_forward_again(self):
        """The version that converted the history stops working. The one before it runs on the kept copy, records more,
        and the next version has the sessions of both, although no log of the earlier ones exists."""
        steps = 30
        choices = [(), *(((step, kind),) for step in range(1, steps + 1) for kind in KINDS)]
        for faults in choices if ALL else [(), *random.Random(5).sample(choices[1:], 3)]:
            with self.subTest(faults=faults):
                self.world("newer")
                self.recovers("newer")
                broken = versions.versions(self.base)[0] / "code" / "name.txt"
                broken.write_text("damaged", encoding="utf-8")
                self.steps, self.faults = 0, dict(faults)
                self.go()
                self.faults, self.failing = {}, set()
                self.offset += 600
                self.go()
                self.assertEqual((self.running, self.built()), ("good", "good"))
                git(self.origin, "update-ref", "refs/heads/main", self.commits["last"])
                self.recovers("last")


class Process:
    """The watcher's process. returncode is None while it runs."""
    returncode = None

    def poll(self):
        return self.returncode


class StandIn(vs.Watcher):
    """version_service.Watcher without a process. Each call that looks after it lets it make a pass of its loop. A build
    writes the table and a session while it holds the refresh lock."""

    def __init__(self, case):
        super().__init__()
        self.case = case
        self.name = case.name_of(vs.VERSION)
        self.does = COMMITS[self.name][1]

    def start(self):
        if self.case.at("start watcher"):
            raise OSError("no process")
        self.proc, self.started = Process(), time.monotonic()
        if self.does == "watcher stops":
            self.proc.returncode = 1

    def stop(self):
        if self.proc and self.proc.returncode is None:
            self.proc.returncode = 1        # as TerminateProcess leaves it
        self.proc = None

    def trial(self):
        def wait(_seconds):
            self.case.offset += 15
            self.case.holds()
            self.loop()
        super().trial(wait)

    def keep_running(self, now):
        if self.runs() and self.does != "watcher falls asleep":
            self.pulse()                    # it made passes since the last call
        super().keep_running(now)
        if self.runs():
            self.loop()

    def pulse(self):
        checkout_lock.pulse(self.case.work)
        self.case.stamp(self.case.work / checkout_lock.PULSE)

    def loop(self):
        case = self.case
        publishes = locations.publisher(locations.CODE)
        if self.does == "watcher hangs" or publishes and self.does == "watcher falls asleep":
            return
        if publishes and self.does == "watcher is brief" or case.at("watcher's pass"):
            self.proc.returncode = 1
            return
        self.pulse()
        # checkout_lock.build_lock() reads the file again before each build.
        if not locations.publisher(locations.CODE) or checkout_lock.builds_held(case.work):
            return
        case.assert_may_publish()
        try:
            with checkout_lock.checkout_lock(case.work):
                if case.at("build"):
                    return
                if not (case.work / "table.txt").exists() or case.built() != self.name:
                    case.record(COMMITS[self.name][2])
                    if not locations.publisher(locations.CODE):             # as fpl_refresh does at each table
                        return
                    (case.work / "table.txt").write_text(self.name, encoding="utf-8")
        except OSError:
            pass


if __name__ == "__main__":
    unittest.main()
