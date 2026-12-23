"""Only the code that owns the shared results changes them, checked while each file is replaced (pipeline/ownership.py).

The races run in real processes: a child of version 1 stops just before it commits, version 2 takes over, and the child
goes on."""
import ast
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import generated, locations, ownership, service_launcher, table_install, version_marks

ROOT = Path(__file__).resolve().parents[1]
SHELL = shutil.which("powershell") or shutil.which("pwsh")
ADDON = Path("Interface", "AddOns", "ForeverProtLogger")
# Says that it is ready, waits for the go and then changes the result in the way the argument names.
CHILD = """
import json, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from pipeline import generated, history_files, locations, run_predictions, service_health, step_cache, table_install
kind, sv, folder = sys.argv[2], sys.argv[3], Path(sys.argv[4])
part = locations.WORK / "ItemScoreData.lua"
def table():
    part_folder = locations.WORK / f".build-{locations.CODE.parent.name}"
    part_folder.mkdir()
    (part_folder / "ItemScoreData.lua").write_text("old\\n")
    return [part_folder / "ItemScoreData.lua"]
def tables():
    ok, why = table_install.install_tables(sv, table())
    if not ok:
        raise OSError(why)
def calibration():
    generated.write_atomic(locations.WORK / "run-orders.json", "old")
def history():
    history_files.write_json(locations.WORK / "wisdom.json", {"version": 1, "sessions": {}}, "old")
def review():
    print(run_predictions.install_review({}, {"paths": {"saved_variables": sv}}))
def health():
    generated.write_atomic(locations.INPUTS / "ServiceHealthData.lua", "old")
def step():
    step_cache.write_bytes(locations.WORK / "x_performance.md", b"old")
locations.require_publisher()
(folder / "ready").write_text("")
while not (folder / "go").exists():
    time.sleep(0.02)
locals()[kind]()
"""


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.tmp = Path(os.path.realpath(folder.name))
        self.home = self.tmp / "checkout"
        self.work = self.home / "inputs" / "auto"
        self.work.mkdir(parents=True)
        self.game = self.tmp / "game"
        self.addon = self.game / ADDON
        self.addon.mkdir(parents=True)
        (self.addon / "ForeverProtLogger.toc").write_text("ItemScoreData.lua\nRunReviewData.lua\n", encoding="utf-8")
        self.sv = self.game / "WTF" / "Account" / "A" / "SavedVariables" / "ForeverProtLogger.lua"
        (self.work / "installation.json").write_text(json.dumps(
            {"paths": {}, "addon": str(self.addon), "service": str(self.tmp / "service"), "within": [str(self.tmp)]}), encoding="utf-8")
        self.env = {**os.environ, "USERPROFILE": str(self.tmp / "profile")}

    def version(self, name):
        code = self.tmp / "service" / "versions" / name / "code"
        for part in ("pipeline", "model", "config", "addon", "tools"):
            shutil.copytree(ROOT / part, code / part, ignore=shutil.ignore_patterns("__pycache__", "local.yaml"))
        (code / locations.HOME_FILE).write_text(str(self.home), encoding="utf-8")
        return code

    def owner(self, name):
        (self.work / locations.STOPPED).unlink(missing_ok=True)
        (self.work / locations.PUBLISHER).write_text(name, encoding="utf-8")

    def results(self):
        return {str(p.relative_to(self.tmp)): p.read_bytes() for top in (self.home / "inputs", self.addon) for p in top.rglob("*")
                if p.is_file() and p.name not in (*ownership.OWN, locations.PUBLISHER, locations.STOPPED)
                and not p.parent.name.startswith(".build")}


    def local(self, code=None):
        return mock.patch.multiple(locations, HOME=self.home, INPUTS=self.home / "inputs", WORK=self.work,
                                   CODE=code or self.home)


class Handover(Folder):
    KINDS = ("tables", "calibration", "history", "review", "health", "step")

    def test_work_that_began_before_a_handover_changes_nothing(self):
        """From a version to the next, from a version back to the checkout, and from the checkout to a version."""
        one = self.version("0001-a")
        plain = self.home
        for part in ("pipeline", "model", "config"):
            shutil.copytree(one / part, plain / part)
        cases = [(code, kind, after) for kind in self.KINDS for code, after in ((one, "0002-b"), (one, None), (plain, "0002-b"))]
        for new in (self.work / "run-orders.json", self.work / "wisdom.json", self.work / "x_performance.md",
                    self.home / "inputs" / "RunReviewData.lua", self.home / "inputs" / "ServiceHealthData.lua",
                    self.addon / "ItemScoreData.lua", self.addon / "RunReviewData.lua"):
            new.write_text("new", encoding="utf-8")
        before = self.results()
        for code in (one, plain):
            running = []
            mine = [c for c in cases if c[0] == code]
            for after in {c[2] for c in mine}:
                self.owner("0001-a")
                if code == plain:
                    (self.work / locations.PUBLISHER).unlink()
                for _, kind, _ in (c for c in mine if c[2] == after):
                    folder = Path(tempfile.mkdtemp(dir=self.tmp))
                    running.append((kind, folder, subprocess.Popen(
                        [sys.executable, "-c", CHILD, str(code), kind, str(self.sv), str(folder)], env=self.env,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)))
                for _, folder, process in running:
                    for _ in range(600):
                        if (folder / "ready").exists() or process.poll() is not None:
                            break
                        time.sleep(0.05)
                if after:
                    self.owner(after)
                else:
                    (self.work / locations.STOPPED).write_text("", encoding="utf-8")
                for kind, folder, process in running:
                    with self.subTest(code=code.parent.name, after=after, kind=kind):
                        self.assertTrue((folder / "ready").exists())
                        shutil.rmtree(self.work / f".build-{code.parent.name}", ignore_errors=True)
                        (folder / "go").write_text("")
                        said = process.communicate(timeout=60)[0]
                        self.assertIn("Another installed version publishes", said)
                        self.assertEqual(self.results(), before)
                running.clear()

    def test_the_owner_changes_each_of_them(self):
        one = self.version("0001-a")
        self.owner("0001-a")
        for kind in self.KINDS:
            with self.subTest(kind):
                before = self.results()
                folder = Path(tempfile.mkdtemp(dir=self.tmp))
                (folder / "go").write_text("")
                shutil.rmtree(self.work / ".build-0001-a", ignore_errors=True)
                done = subprocess.run([sys.executable, "-c", CHILD, str(one), kind, str(self.sv), str(folder)],
                                      env=self.env, capture_output=True, text=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertNotEqual(self.results(), before)

    @unittest.skipUnless(SHELL, "needs PowerShell")
    def test_the_addon_copy_checks_the_owner_itself(self):
        one = self.version("0001-a")

        def deploy():
            return subprocess.run([SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                   str(one / "tools" / "deploy.ps1"), "-Inputs", str(self.home / "inputs"), "-Destination",
                                   str(self.addon)], capture_output=True, text=True, timeout=60, env=self.env)
        before = self.results()
        self.owner("0002-b")
        self.assertNotEqual(deploy().returncode, 0)
        self.assertEqual(self.results(), before)
        self.owner("0001-a")
        (self.work / locations.STOPPED).write_text("", encoding="utf-8")
        self.assertNotEqual(deploy().returncode, 0)
        self.assertEqual(self.results(), before)
        self.owner("0001-a")
        script = one / "tools" / "deploy.ps1"
        text = script.read_text(encoding="utf-8")
        for name in (locations.STOPPED, locations.PUBLISHER, locations.RECORD, locations.HOME_FILE, "ItemScoreData.lua"):
            with self.subTest("Windows doesn't say whether the file exists", name=name):
                script.write_text(text.replace("[IO.File]::GetAttributes($full)", f"$(if ($full -like '*{name}') {{ throw 'no answer' }}; "
                                               "[IO.File]::GetAttributes($full))"), encoding="utf-8")
                self.assertNotEqual(deploy().returncode, 0)
                self.assertEqual(self.results(), before)
        script.write_text(text, encoding="utf-8")
        done = deploy()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertGreater(len(self.results()), len(before) + 5)

    @unittest.skipUnless(SHELL and os.name == "nt", "the system calls behind the two locks agree only on Windows")
    def test_the_addon_copy_and_python_wait_for_each_other(self):
        one = self.version("0001-a")
        self.owner("0001-a")
        with self.local():
            with ownership.changing():
                process = subprocess.Popen([SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                            str(one / "tools" / "deploy.ps1"), "-Inputs", str(self.home / "inputs"),
                                            "-Destination", str(self.addon)], stdout=subprocess.DEVNULL,
                                           stderr=subprocess.DEVNULL, env=self.env)
                time.sleep(8)
                self.assertIsNone(process.poll())
                self.owner("0002-b")
            self.assertNotEqual(process.wait(60), 0)
        self.assertFalse((self.addon / "Events.lua").exists())

    @unittest.skipUnless(SHELL, "needs PowerShell")
    def test_the_addon_copy_never_puts_older_tables_over_newer_ones(self):
        """It waits while a build replaces the tables in inputs/ and in the game, and copies them only then."""
        one = self.version("0001-a")
        self.owner("0001-a")
        places = [folder / "ItemScoreData.lua" for folder in (self.home / "inputs", self.addon)]
        for place in places:
            place.write_text("old", encoding="utf-8")
        with (self.work / ownership.LOCK).open("wb") as lock:
            if os.name == "nt":
                ownership._lock(lock.fileno())
            else:                       # the lock that PowerShell sees here
                import fcntl
                fcntl.lockf(lock, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, ownership.AT)
            process = subprocess.Popen([SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                        str(one / "tools" / "deploy.ps1"), "-Inputs", str(self.home / "inputs"),
                                        "-Destination", str(self.addon)], stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, env=self.env)
            self.addCleanup(process.kill)
            for _ in range(600):
                if list(self.addon.glob(".deploy-staging-*/Bindings.xml")):
                    break
                time.sleep(0.05)
            time.sleep(2)
            self.assertIsNone(process.poll())
            for place in places:
                place.write_text("new", encoding="utf-8")
            (self.home / "inputs" / "AdviceData.lua").write_text("the first", encoding="utf-8")
        self.assertEqual(process.wait(60), 0)
        self.assertEqual([place.read_text(encoding="utf-8") for place in places], ["new", "new"])
        listed = (self.addon / "ForeverProtLogger.toc").read_text(encoding="utf-8").split()
        self.assertEqual((self.addon / "AdviceData.lua").exists(), "AdviceData.lua" in listed)
        self.assertIn("AdviceData.lua", listed)


class Lock(Folder):
    def test_loaded_publication_modules_trigger_restart(self):
        from pipeline import pc_service as fpl_service

        loaded = {"pipeline/" + name + ".py" for name in ("ownership", "locations", "version_marks", "destinations")}
        self.assertFalse(loaded - fpl_service.SERVICE_CODE)

    def test_publication_metadata_never_enters_a_build_manifest(self):
        from pipeline.step_trace import Trace

        with self.local(code=locations.CODE):
            trace = Trace(str(self.tmp / "manifest"))
            for name in (locations.PUBLISHER, locations.STOPPED, ownership.LOCK):
                path = self.work / name
                trace.opened(path, None, os.O_RDWR | os.O_CREAT)
                trace.check(path, "missing")
                self.assertIsNone(trace.path(path))
                self.assertIsNotNone(trace.path(self.tmp / name))
            trace.loaded()
            for module in (locations, ownership):
                self.assertIn(trace.path(module.__file__), trace.reads)
            self.assertFalse(trace.writes)
            self.assertFalse(trace.checked)
            self.assertIsNotNone(trace.path(self.work / "installation.json"))

    def test_ownership_is_held_until_the_batch_is_restored(self):
        script = """
from pathlib import Path
import sys
from pipeline import locations, ownership
locations.WORK = Path(sys.argv[1])
ownership.WAIT_S = 0
try:
    with ownership.changing():
        print("free")
except ownership.Busy:
    print("busy")
"""
        def check(expected):
            result = subprocess.run([sys.executable, "-c", script, str(self.work)], check=True,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.stdout.strip(), expected)

        files = [self.tmp / name for name in ("ItemScoreData.lua", "RunReviewData.lua")]
        for file in files:
            file.write_text("new")
            (self.addon / file.name).write_text("old")
        with self.local(), mock.patch.dict(os.environ, self.env):
            with self.assertRaisesRegex(ValueError, "abort"):
                with table_install.publish(files, self.addon, lambda: None):
                    check("busy")
                    raise ValueError("abort")
            check("free")
            self.assertEqual([(self.addon / file.name).read_text() for file in files], ["old", "old"])

    def test_a_stale_writer_cannot_move_or_delete_shared_results(self):
        target = self.work / "advice.json"
        target.write_text("kept")
        self.owner("other")
        with self.local():
            with self.assertRaises(ownership.NotPublisher):
                generated.write_atomic(target, "new")
            with self.assertRaises(ownership.NotPublisher):
                generated.remove(target)
            with self.assertRaises(ownership.NotPublisher):
                generated.replace(target, self.tmp / "moved")
        self.assertEqual(target.read_text(), "kept")

    local = Handover.local

    def test_the_right_to_publish_can_not_pass_on_between_the_check_and_the_change(self):
        """A second process asks for the change while the first is between the two, at every file of a group."""
        change = (f"import sys; sys.path.insert(0, {str(ROOT)!r})\n"
                  "from pathlib import Path\nfrom pipeline import locations, ownership\n"
                  f"locations.WORK = Path({str(self.work)!r})\n"
                  "with ownership.changing(): (locations.WORK / 'publisher').write_text('0002-b')\n")
        started = []
        real = os.replace

        def replace(src, dst):
            if not started:
                started.append(subprocess.Popen([sys.executable, "-c", change]))
            time.sleep(1.5)
            self.assertFalse((self.work / "publisher").exists())
            real(src, dst)
        built = self.tmp / "built"
        built.mkdir()
        files = [built / "ItemScoreData.lua", built / "RunReviewData.lua"]
        for file in files:
            file.write_text("new")
        with self.local(), mock.patch.object(generated.os, "replace", replace):
            with table_install.publish(files, self.addon, lambda: None):
                self.assertFalse((self.work / "publisher").exists())
            self.assertEqual(started[0].wait(30), 0)
            self.assertFalse(locations.publisher(self.home))
            with self.assertRaises(ownership.NotPublisher):
                generated.write_atomic(self.work / "x.json", "late")
            with self.assertRaises(ownership.NotPublisher):
                generated.remove(self.addon / files[0].name)
        self.assertEqual([(self.addon / f.name).read_text() for f in files], ["new", "new"])

    def test_a_process_that_ends_gives_the_lock_back_and_one_that_hangs_is_named(self):
        hold = (f"import sys, time; sys.path.insert(0, {str(ROOT)!r})\n"
                "from pathlib import Path\nfrom pipeline import locations, ownership\n"
                f"locations.WORK = Path({str(self.work)!r})\n"
                "with ownership.changing(): print('held', flush=True); time.sleep(60)\n")
        process = subprocess.Popen([sys.executable, "-c", hold], stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.kill)
        self.assertEqual(process.stdout.readline().strip(), "held")
        with self.local(), mock.patch.object(ownership, "WAIT_S", 0.3):
            with self.assertRaises(ownership.Busy):
                generated.write_atomic(self.work / "x.json", "late")
            named = int((self.work / ownership.LOCK).read_text())
            self.assertEqual(named, process.pid) if os.name != "nt" else self.assertTrue(named)
            process.kill()
            process.wait(30)
            generated.write_atomic(self.work / "x.json", "in time")
        self.assertEqual((self.work / "x.json").read_text(), "in time")

    def test_threads_and_nested_changes(self):
        with self.local():
            with ownership.permit(self.work / "a"), ownership.permit(self.addon / "b"):
                generated.write_atomic(self.work / "a", "1")
            with self.assertRaises(ZeroDivisionError), ownership.changing():
                raise ZeroDivisionError
            self.owner("0002-b")
            with self.assertRaises(ownership.NotPublisher):         # changing() left nothing behind
                generated.write_atomic(self.work / "a", "2")
            (self.work / locations.PUBLISHER).unlink()
            errors = []

            def write(n):
                try:
                    for i in range(20):
                        generated.write_atomic(self.work / f"t{n}", str(i))
                except OSError as exc:
                    errors.append(exc)
            threads = [threading.Thread(target=write, args=(n,)) for n in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(errors, [])
        self.assertEqual([(self.work / f"t{n}").read_text() for n in range(4)], ["19"] * 4)

    def test_which_files_have_an_owner(self):
        with self.local():
            for path, wanted in ((self.work / "wisdom.json", True), (self.work / "save-copy" / "a.xz", True),
                                 (self.home / "inputs" / "RotationData.lua", True), (self.addon / "RotationData.lua", True),
                                 (self.work / "health-update.json", False), (self.work / "version-state.json", False),
                                 (self.home / "inputs" / "local-comparisons" / "x.json", False),
                                 (self.home / "docs" / "facts.md", False), (self.tmp / "report.md", False)):
                self.assertEqual(ownership.shared(path), wanted, path)


class Claims(Folder):
    """The service that the task starts owns the results, also when the installer was ended before it could say so."""
    local = Handover.local

    def test_the_pc_passes_from_the_checkout_to_the_versions(self):
        base = self.tmp / "service"
        base.mkdir()
        self.assertRaises(FileNotFoundError, service_launcher.returned, base)       # no settings, so no answer
        for damaged in (b"", b"{", b"[]", b"{}", bytes(40), b"\xff"):
            (base / "settings.json").write_bytes(damaged)
            with self.subTest(damaged), self.assertRaisesRegex(ValueError, "settings.json"):    # launcher.log names the file
                service_launcher.returned(base)
        (base / "settings.json").write_text(json.dumps({"home": str(self.home)}), encoding="utf-8")
        version = self.tmp / "service" / "versions" / "0001-a" / "code"
        version.mkdir(parents=True)
        (version / locations.HOME_FILE).write_text(str(self.home), encoding="utf-8")

        def owners():
            return locations.publisher(version), locations.publisher(self.home)
        self.owner("0001-a")
        self.assertEqual(owners(), (True, False))
        stopped = self.work / locations.STOPPED
        early = service_launcher.returned(base)
        stopped.write_text("1")                                 # the installer gives the PC to the checkout's own service
        self.assertEqual(owners(), (False, True))
        seen = service_launcher.returned(base)
        stopped.write_text("2")                                 # and does it again, while two launchers wait for their turn
        service_launcher.claim(base, early)
        with self.assertRaisesRegex(service_launcher.Returned, "returned"):
            service_launcher.claim(base, seen)
        self.assertEqual((owners(), stopped.read_text()), ((False, True), "2"))
        service_launcher.claim(base, service_launcher.returned(base))       # the task starts a launcher afterwards
        # No version yet: the one named before has to go through its trial again.
        self.assertFalse((self.work / locations.PUBLISHER).exists() or stopped.exists())
        self.assertEqual(owners(), (False, True))
        self.owner("0001-a")
        service_launcher.claim(base, service_launcher.returned(base))       # a launcher that is started again changes nothing
        self.assertEqual(owners(), (True, False))

    def test_a_launcher_that_can_not_read_whose_the_pc_is_changes_nothing(self):
        """An unreadable return record delays the ownership check. Only the registered launcher can reclaim it."""
        base = self.tmp / "service"
        (base / "versions").mkdir(parents=True)
        (base / "settings.json").write_text(json.dumps({"home": str(self.home)}), encoding="utf-8")
        stopped = self.work / locations.STOPPED
        for claims in (True, False):
            self.owner("0001-a")
            stopped.mkdir()                                     # a file that nobody can read
            looked = []

            def look(_seconds):
                """Between two looks nothing has changed. Before the third the file can be read."""
                self.assertLess(len(looked), 2)
                looked.append((stopped.is_dir(), (self.work / locations.PUBLISHER).exists()))
                if len(looked) == 2:
                    stopped.rmdir()
                    stopped.write_text("1")

            result = None if claims else service_launcher.Returned("checkout")
            with self.subTest(claims=claims), mock.patch.object(sys, "argv", ["x", str(base)]), \
                    mock.patch.object(service_launcher, "check_task", side_effect=result) as task, \
                    mock.patch.object(service_launcher.time, "sleep", look), \
                    mock.patch.object(service_launcher.Launcher, "once", side_effect=KeyboardInterrupt) as once:
                if claims:
                    self.assertRaises(KeyboardInterrupt, service_launcher.main)
                else:
                    service_launcher.main()
                task.assert_called_once_with(base.resolve(), "ForeverProtLogger refresh")
                self.assertEqual((looked, once.call_count), ([(True, True)] * 2, claims))
                self.assertEqual(stopped.exists(), not claims)
            stopped.unlink(missing_ok=True)

    def test_the_pc_can_not_be_returned_between_the_comparison_and_the_change(self):
        """The installer writes the file under publish.lock. A launcher that claims meanwhile compares only afterwards."""
        base = self.tmp / "service"
        base.mkdir()
        (base / "settings.json").write_text(json.dumps({"home": str(self.home)}), encoding="utf-8")
        stopped = self.work / locations.STOPPED
        stopped.write_text("1")
        child = f"""
import sys
from pathlib import Path
sys.path.insert(0, {str(ROOT)!r})
from pipeline import service_launcher
base = Path({str(base)!r})
seen = service_launcher.returned(base)
print("seen", flush=True)
try:
    service_launcher.claim(base, seen)
except service_launcher.Returned as exc:
    print(exc)
"""
        with version_marks.only_one(self.work / "publish.lock", 5):
            launcher = subprocess.Popen([sys.executable, "-c", child], stdout=subprocess.PIPE, text=True, env=self.env)
            self.addCleanup(launcher.kill)
            self.assertEqual(launcher.stdout.readline().strip(), "seen")
            with self.assertRaises(subprocess.TimeoutExpired):
                launcher.wait(1)
            self.assertTrue(stopped.exists())
            stopped.write_text("2")
        self.assertIn("returned", launcher.communicate(timeout=30)[0])
        self.assertEqual(stopped.read_text(), "2")


class Writers(unittest.TestCase):
    # Files that are not shared results, and the two modules that ask for the right themselves.
    OTHERS = {"generated.py", "ownership.py", "service_launcher.py", "version_marks.py", "version_setup.py", "pc_service.py",
              "paired_build.py"}

    def test_every_script_replaces_files_through_the_check(self):
        for path in sorted((ROOT / "pipeline").glob("*.py")):
            if path.name in self.OTHERS:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    owner = node.func.value.id if isinstance(node.func.value, ast.Name) else ""
                    self.assertNotIn((owner, node.func.attr), {("os", "replace"), ("os", "rename"), ("shutil", "move")},
                                     f"{path.name}:{node.lineno}: use generated.replace")


if __name__ == "__main__":
    unittest.main()
