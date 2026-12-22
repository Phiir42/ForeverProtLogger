"""tools/install-refresh-task.ps1: the move of the service's scheduled task to the installed versions and back.

The ScheduledTasks commands are replaced by functions that keep one task in a JSON file and start its real command, so
no test touches the computer's own tasks. The checkout is a temporary one whose old service, launcher and
version_setup.py are stand-ins; tests/test_versions.py and test_version_service.py cover the real ones."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import venv

import checkout_paths  # noqa: F401
from pipeline import child_process

ROOT = Path(__file__).resolve().parents[1]
SHELL = shutil.which("powershell") or shutil.which("pwsh")
# Both services end the one before, claim the PC and record their process number, as the real ones do, and then wait.
END = f"""import os, signal, subprocess, sys, time
from pathlib import Path
sys.path.append({str(ROOT / "pipeline")!r})
from child_process import began
""" + """
def end(work):
    try:
        written = (work / "service.pid").stat().st_mtime
        pid = int((work / "service.pid").read_text())
        # Windows gives an ended process's number to a new one, which end_stale() in pc_service.py leaves alone too.
        at = began(pid)
        if os.name == "nt":
            if at is not None and at <= written:
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        else:
            os.kill(pid, signal.SIGKILL)
        (work / "service.pid").unlink()
    except (OSError, ValueError):
        pass
"""
SERVICE = END + """
if "--help" in sys.argv:
    sys.exit()
work = Path(__file__).resolve().parents[1] / "inputs" / "auto"
if (work / "fails").exists():
    sys.exit(1)
end(work)
(work / "versions-stopped").write_text("")
(work / "publisher").unlink(missing_ok=True)
(work / "service.pid").write_text(str(os.getpid()))
with (work / "started.txt").open("a") as out:
    out.write(f"{os.getpid()} {time.time()}\\n")
time.sleep(60)
"""
LAUNCHER = END + """
import json
base = Path(sys.argv[1])
work = Path(json.loads((base / "settings.json").read_text())["home"]) / "inputs" / "auto"
end(work)
(work / "publisher").unlink(missing_ok=True)
(work / "versions-stopped").unlink(missing_ok=True)
if (base / "unconfirmed").exists():     # its version fails, and it goes on with the checkout's service
    time.sleep(1)
    sys.exit(subprocess.run([sys.executable, str(work.parents[1] / "pipeline" / "fpl_service.py")]).returncode)
(work / "service.pid").write_text(str(os.getpid()))
with (work / "started.txt").open("a") as out:
    out.write(f"{os.getpid()} {time.time()}\\n")
(work / "publisher").write_text("0001-x")
(base / "up").write_text(str(os.getpid()))
time.sleep(60)
"""
SETUP = """import argparse, json, shutil, sys
from pathlib import Path
ap = argparse.ArgumentParser()
ap.add_argument("--home", type=Path)
ap.add_argument("--base", type=Path)
ap.add_argument("--no-update", action="store_true")
ap.add_argument("--within")
args = ap.parse_args()
if (args.home / "broken-commit").exists():
    sys.exit("The tests failed")
launcher = args.base / "launcher" / "x" / "service_launcher.py"
launcher.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile(Path(__file__).with_name("launcher.py"), launcher)
(args.base / "settings.json").write_text(json.dumps({"home": str(args.home), "update": not args.no_update}))
print("Installed 0001-x.")
print(json.dumps({"python": sys.executable, "launcher": str(launcher), "version": "0001-x"}))
"""
# A real task has triggers, settings and an account; "keep" stands for everything an action change must not touch.
SCHEDULER = """
$store = $env:FPL_TEST_TASK
function Read-Task { if (Test-Path -LiteralPath $store) { Get-Content -Raw -LiteralPath $store | ConvertFrom-Json } }
function Write-Task($t) { $t | ConvertTo-Json | Set-Content -LiteralPath $store }
# FPL_TEST_FAULT is "<number>:<kind>": the command with that number is refused, or the installer is ended just before or
# after it.
function Step($name, [scriptblock]$do) {
    Add-Content -LiteralPath "$store.steps" -Value $name
    $n, $kind = "$env:FPL_TEST_FAULT" -split ':'
    $now = "$(@(Get-Content -LiteralPath "$store.steps").Count)" -eq $n
    if ($now -and $kind -eq 'refused') { throw "refused: $name" }
    if ($now -and $kind -eq 'before') { [Environment]::Exit(99) }
    & $do
    if ($now -and $kind -eq 'after') { [Environment]::Exit(99) }
}
function Get-ScheduledTask { param($TaskName)
    $t = Read-Task
    if ($t) {
        $alive = $t.id -and (Get-Process -Id $t.id -ErrorAction SilentlyContinue)
        [pscustomobject]@{ TaskName = $TaskName; State = $(if ($alive) { 'Running' } else { 'Ready' })
                           Actions = @([pscustomobject]@{ Arguments = $t.argument }) }
    }
}
function New-ScheduledTaskAction { param($Execute, $Argument, $WorkingDirectory)
    [pscustomobject]@{ execute = $Execute; argument = $Argument } }
function New-ScheduledTaskTrigger { param([switch]$AtLogOn, $User) 'trigger' }
function New-ScheduledTaskSettingsSet { param([switch]$AllowStartIfOnBatteries, [switch]$DontStopIfGoingOnBatteries,
    $ExecutionTimeLimit, $MultipleInstances, $Priority, $RestartCount, $RestartInterval, [switch]$StartWhenAvailable)
    'new settings' }
function Export-ScheduledTask { param($TaskName) $t = Read-Task; $t.id = $null; $t | ConvertTo-Json }
function Set-ScheduledTask { param($TaskName, $Action)
    Step 'set' { $t = Read-Task; $t.execute = $Action.execute; $t.argument = $Action.argument; Write-Task $t } }
function Register-ScheduledTask { param($TaskName, $Xml, $Action, $Trigger, $Settings, $Description, [switch]$Force)
    Step 'register' {
        if ($Xml) { Write-Task ($Xml | ConvertFrom-Json) }
        else { Write-Task ([pscustomobject]@{ execute = $Action.execute; argument = $Action.argument; keep = $Settings; id = $null }) } } }
function Stop-ScheduledTask { param($TaskName)
    Step 'stop' {
        $t = Read-Task
        if ($t.id) { Stop-Process -Id $t.id -Force -ErrorAction SilentlyContinue; $t.id = $null; Write-Task $t } } }
function Unregister-ScheduledTask { param($TaskName, [switch]$Confirm)
    Step 'unregister' { Remove-Item -LiteralPath $store } }
# Which processes can't be ended: 'all', or the ones there once the new service is 'started'.
function Lock-Processes {
    function global:Stop-Process { param($Id, [switch]$Force) }
    function global:taskkill.exe { }
}
if ($env:FPL_TEST_KEEP -eq 'all') { Lock-Processes }
function Start-ScheduledTask { param($TaskName)
    $t = Read-Task
    if ($env:FPL_TEST_BREAK -and $t.argument -match 'service_launcher') { return }
    Step 'start' { }
    $t.id = (Start-Process -FilePath $t.execute -ArgumentList $t.argument -PassThru).Id
    Write-Task $t
    if ($env:FPL_TEST_KEEP -eq 'started' -and $t.argument -match 'service_launcher') { Lock-Processes } }
"""


def plain(text):
    """The text without PowerShell's layout: it colours an error and wraps it at the window's width, in some versions
    with a bar before each line and in others inside a word."""
    return re.sub(r"\x1b\[[0-9;]*m|[\s|]", "", text)


@unittest.skipUnless(SHELL, "needs PowerShell")
class InstallRefreshTask(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.template = Path(tmp.name) / "venv"
        venv.create(cls.template)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        # A space in the path, as in many Windows account names.
        self.tmp = Path(tmp.name) / "a b"
        self.repo, self.base = self.tmp / "checkout", self.tmp / "service"
        self.work = self.repo / "inputs" / "auto"
        self.work.mkdir(parents=True)
        (self.repo / "pipeline").mkdir()
        (self.repo / "tools").mkdir()
        self.service = self.repo / "pipeline" / "fpl_service.py"
        self.service.write_text(SERVICE, encoding="utf-8")
        (self.repo / "pipeline" / "version_setup.py").write_text(SETUP, encoding="utf-8")
        (self.repo / "pipeline" / "launcher.py").write_text(LAUNCHER, encoding="utf-8")
        scripts = self.repo / ".venv" / "Scripts"
        if os.name == "nt":
            shutil.copytree(self.template, self.repo / ".venv")
        else:
            scripts.mkdir(parents=True)
            for name in ("python.exe", "pythonw.exe"):
                (scripts / name).symlink_to(sys.executable)
        self.task = self.tmp / "task.json"
        self.old = {"execute": str(scripts / "pythonw.exe"), "argument": f'"{self.service}"',
                    "keep": "Chris's settings", "id": None}
        self.addCleanup(self.end_services)

    def started(self):
        """The numbers of the services that were started. On Windows only those that still have their number."""
        file = self.work / "started.txt"
        rows = [line.split() for line in file.read_text().splitlines()] if file.exists() else []
        if os.name != "nt":
            return [int(pid) for pid, _ in rows]
        began = [(int(pid), child_process.began(int(pid)), float(at)) for pid, at in rows]
        return [pid for pid, first, at in began if first is not None and first <= at]

    def end_services(self):
        for pid in self.started():
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass

    def saved(self):
        return json.loads(self.task.read_text(encoding="utf-8-sig"))

    def install(self, *args, broken=False, wait=30, trial=True, keep="", fault=""):
        where = f"-ServiceDir '{self.base}' -Name trial -Within '{self.tmp}'" if trial else ""
        script = self.tmp / "run.ps1"
        script.write_text(f"{SCHEDULER}\n& '{ROOT / 'tools' / 'install-refresh-task.ps1'}' -Repo '{self.repo}' "
                          f"{where} -WaitSeconds {wait} -SteadySeconds 1 "
                          f"{' '.join(args)}\n", encoding="utf-8")
        # Without this folder Windows PowerShell writes its cache into the working folder.
        (self.tmp / "profile" / "AppData" / "Local").mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "USERPROFILE": str(self.tmp / "profile"), "FPL_TEST_TASK": str(self.task),
               "FPL_TEST_KEEP": keep, "FPL_TEST_FAULT": fault,
               "FPL_TEST_BREAK": "1" if broken else ""}
        with (self.tmp / "out.txt").open("w+", encoding="utf-8", errors="replace") as out:  # no pipe a service holds
            code = subprocess.run([SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                                  stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=env, cwd=self.tmp,
                                  timeout=120).returncode
            out.seek(0)
            return code, plain(out.read())

    def running(self):
        """The task's current state after checking that its service really runs."""
        saved = self.saved()
        os.kill(saved["id"], 0) if os.name != "nt" else self.assertTrue(saved["id"])
        return {**saved, "id": None}

    def start_old(self):
        self.task.write_text(json.dumps(self.old), encoding="utf-8")

    def test_the_move_changes_only_the_action_and_rolls_back(self):
        self.start_old()
        code, said = self.install()
        self.assertEqual(code, 0, said)
        [launcher] = self.base.glob("launcher/*/service_launcher.py")
        new = self.running()
        self.assertEqual((new["argument"], new["keep"]), (f'-E -s "{launcher}" "{self.base}"', self.old["keep"]))
        self.assertTrue((self.work / "publisher").exists())
        self.assertFalse((self.work / "versions-stopped").exists())
        code, said = self.install()                     # again: the saved task stays the one before the versions
        self.assertEqual(code, 0, said)
        code, said = self.install("-Rollback")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.running(), self.old)
        self.assertFalse((self.work / "publisher").exists(), "a version's build could still publish")
        self.assertTrue((self.work / "versions-stopped").exists())

    def test_a_trial_and_the_real_installation_are_kept_apart(self):
        self.start_old()
        live = self.tmp / "profile" / "CharacterExport-files" / "service"
        for args in ("-Name other", f"-ServiceDir '{self.base}'", f"-Within '{self.tmp}'",
                     f"-Name trial -ServiceDir '{self.base}'", f"-Name trial -Within '{self.tmp}'  -ServiceDir '{live}'",
                     f"-Name trial -Within '{self.base}' -ServiceDir '{self.base}'"):
            for more in ("", "-Rollback", "-Remove"):
                with self.subTest(args + more):
                    code, said = self.install(args, more, trial=False)
                    self.assertNotEqual(code, 0)
                    self.assertIn(plain("Nothing was changed"), said)
        self.old["argument"] = '"C:\\elsewhere\\pipeline\\fpl_service.py"'       # the task of another checkout
        self.start_old()
        code, said = self.install(trial=False)
        self.assertNotEqual(code, 0)
        self.assertIn(plain("Nothing was changed"), said)
        self.assertEqual(self.saved(), self.old)

    def test_the_real_installation_uses_the_defaults(self):
        self.start_old()
        code, said = self.install(trial=False)
        self.assertEqual(code, 0, said)
        self.assertTrue((self.tmp / "profile" / "CharacterExport-files" / "service" / "settings.json").exists())

    def test_the_move_ends_a_service_the_stopped_task_left_running(self):
        self.start_old()
        left = subprocess.Popen([sys.executable, str(self.service)])
        self.addCleanup(left.wait, 30)
        self.addCleanup(left.kill)
        for _ in range(100):
            if (self.work / "started.txt").exists():
                break
            time.sleep(0.1)
        threading.Thread(target=left.wait, daemon=True).start()     # else it stays listed after its end on Linux
        code, said = self.install()
        self.assertEqual(code, 0, said)
        self.assertIsNotNone(left.wait(5))
        self.assertNotEqual(self.saved()["id"], left.pid)

    def test_a_service_that_can_not_be_ended_keeps_its_task(self):
        self.start_old()
        left = subprocess.Popen([sys.executable, str(self.service)])
        self.addCleanup(left.wait, 30)
        self.addCleanup(left.kill)
        for _ in range(100):
            if (self.work / "service.pid").exists():
                break
            time.sleep(0.1)
        code, said = self.install(keep="all")
        self.assertNotEqual(code, 0)
        self.assertIn(plain("could not be ended"), said)
        self.assertEqual(self.running(), self.old)
        left.poll()
        self.one_service("")            # the task's own service, which ends one that was left before it starts

    def test_a_launcher_that_does_not_work_brings_the_old_task_back(self):
        for confirmed, keep in ((True, ""), (False, ""), (False, "started")):
            with self.subTest(confirmed=confirmed, keep=keep):
                self.setUp()            # a process that one case leaves must not take part in the next
                self.start_old()
                self.base.mkdir(parents=True, exist_ok=True)
                if not confirmed:
                    (self.base / "unconfirmed").write_text("")
                code, said = self.install(wait=20 if os.name == "nt" else 6, broken=confirmed, keep=keep)
                self.assertNotEqual(code, 0)
                self.assertIn(plain("is running again"), said)
                self.assertEqual(plain("could not be ended") in said, bool(keep), said)
                self.assertEqual(self.running(), self.old)
                self.assertFalse((self.work / "publisher").exists())
                self.assertTrue((self.work / "versions-stopped").exists())

    def test_a_failed_return_leaves_the_versions_running(self):
        self.start_old()
        self.assertEqual(self.install()[0], 0)
        with self.subTest("a service that doesn't load"):
            self.service.write_text("import no_such_module", encoding="utf-8")
            running = self.saved()["id"]
            code, said = self.install("-Rollback")
            self.assertNotEqual(code, 0)
            self.assertIn(plain("Nothing was changed"), said)
            self.assertEqual(self.saved()["id"], running)
        self.service.write_text(SERVICE, encoding="utf-8")
        (self.work / "fails").write_text("")
        code, said = self.install("-Rollback", wait=20 if os.name == "nt" else 6)
        self.assertNotEqual(code, 0)
        self.assertIn(plain("is running again"), said)
        self.assertIn("service_launcher", self.running()["argument"])
        self.assertFalse((self.work / "versions-stopped").exists())
        self.assertTrue((self.work / "publisher").exists())

    def alive(self):
        """The numbers of the service processes that still run."""
        found = self.started()
        if os.name == "nt":
            listed = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout
            return [pid for pid in found if f'","{pid}","' in listed]
        return [pid for pid in found if Path(f"/proc/{pid}/stat").exists()
                and Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"]

    def one_service(self, note):
        """Exactly one service runs and goes on, and it owns the results: the one of the task that is registered. A new
        service ends the one before a moment after it started, so one look can still see that one."""
        versions = "service_launcher" in self.saved()["argument"] and not (self.base / "unconfirmed").exists()
        good, since, end = None, 0.0, time.monotonic() + 40
        while True:
            alive = self.alive()
            owner = (self.work / "publisher").exists(), (self.work / "versions-stopped").exists()
            now = time.monotonic()
            if len(alive) != 1 or owner != (versions, not versions):
                good = None
            elif alive != good:
                good, since = alive, now
            elif now - since >= 5:
                return
            if now > end:
                self.fail(f"{note}: the services {alive} run and the owner is {owner}")
            time.sleep(0.2)

    def logon(self):
        """Start the registered task when it doesn't run, as Windows does at the next logon."""
        task = self.saved()
        if task["id"] not in self.alive():
            import shlex
            args = [a.strip('"') for a in shlex.split(task["argument"], posix=False)]
            process = subprocess.Popen([task["execute"], *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL)
            self.addCleanup(process.wait, 30)
            self.addCleanup(process.kill)
            threading.Thread(target=process.wait, daemon=True).start()

    def test_one_service_is_left_after_a_fault_at_every_step(self):
        """Each command of the task scheduler is refused once, and the installer is ended before and after it, during a move,
        a move whose service doesn't start, a return, a return to a service that doesn't start and a removal. When the
        installer goes on, a service runs at its end. When it was ended, one runs after the next logon. Then another move
        works. Each case has its own folder, so that a process one case leaves can't take part in another."""
        slow = 30 if os.name == "nt" else 8
        cases = {"move": 3, "failed move": 6, "return": 3, "failed return": 6, "removal": 2}
        every = [(case, step, kind) for case, steps in cases.items() for step in range(1, steps + 1)
                 for kind in ("refused", "before", "after")]
        if not os.environ.get("FPL_ALL_FAULTS"):
            every = [e for e in every if e[2] != "before" and (e[0] in ("return", "removal") or e[2] == "refused" and e[1] < 4)]

        def run(case, step, kind):
            test = InstallRefreshTask("start_old")
            test.setUp()
            try:
                test.start_old()
                note = f"{case}, step {step} {kind}"
                if case in ("move", "failed move"):
                    (test.base).mkdir(parents=True, exist_ok=True)
                    first = subprocess.Popen([test.old["execute"], str(test.service)])
                    test.addCleanup(first.wait, 30)
                    test.addCleanup(first.kill)
                    threading.Thread(target=first.wait, daemon=True).start()
                    test.one_service(note)
                    test.task.write_text(json.dumps({**test.old, "id": first.pid}), encoding="utf-8")
                    if case == "failed move":
                        (test.base / "unconfirmed").write_text("")
                else:
                    test.assertEqual(test.install()[0], 0, note)
                    if case == "failed return":
                        (test.work / "fails").write_text("")
                Path(f"{test.task}.steps").unlink(missing_ok=True)
                args = {"return": ["-Rollback"], "failed return": ["-Rollback"], "removal": ["-Remove"]}.get(case, [])
                code, said = test.install(*args, wait=slow, fault=f"{step}:{kind}")
                reached = len(Path(f"{test.task}.steps").read_text(encoding="utf-8-sig").split()) >= step
                test.assertTrue(reached, f"{note}: only {step - 1} steps")
                if case == "removal" and not test.task.exists():
                    test.assertEqual((test.alive(), (test.work / "publisher").exists()), ([], kind != "refused" and code == 99), note)
                    return
                if code == 99:
                    test.logon()
                # Ended between the two registrations of a return to a service that doesn't run, the installer leaves that
                # service's task. Nothing publishes, and the next run of the installer mends it.
                if case == "failed return" and code == 99 and "service_launcher" not in test.saved()["argument"]:
                    test.assertEqual(test.alive(), [], note)
                else:
                    test.one_service(f"{note}: {said}")
                (test.base / "unconfirmed").unlink(missing_ok=True)
                (test.work / "fails").unlink(missing_ok=True)
                again = test.install()
                test.assertEqual(again[0], 0, f"{note}: then {again[1]}")
                test.one_service(note)
            finally:
                test.doCleanups()
        with ThreadPoolExecutor(4) as pool:
            for case, done in [(c, pool.submit(run, *c)) for c in every]:
                with self.subTest(case=case):
                    done.result()

    def test_nothing_changes_when_the_move_cannot_begin(self):
        self.start_old()
        with self.subTest("a failed update that is not undone"):
            (self.work / "update-state.json").write_text('{"move_back_to": "abc"}', encoding="utf-8")
            code, said = self.install()
            self.assertNotEqual(code, 0)
            self.assertIn(plain("could not undo a failed update"), said)
            (self.work / "update-state.json").unlink()
        with self.subTest("a build holds the lock"), (self.work / "refresh.lock").open("a+b") as lock:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.lockf(lock, fcntl.LOCK_EX | fcntl.LOCK_NB, 1)      # what .NET's FileStream.Lock uses here
            code, said = self.install("-LockSeconds 1")
            self.assertNotEqual(code, 0)
            self.assertIn(plain("The task was not changed"), said)
        with self.subTest("no version could be made"):
            (self.repo / "broken-commit").write_text("")
            code, said = self.install()
            self.assertNotEqual(code, 0)
            self.assertIn(plain("The task was not changed"), said)
        with self.subTest("a rollback with nothing saved"):
            self.assertNotEqual(self.install("-Rollback")[0], 0)
        self.assertEqual(self.saved(), self.old)

    def test_a_first_install_registers_and_starts_the_task(self):
        code, said = self.install("-NoUpdate")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.running()["keep"], "new settings")
        self.assertFalse(json.loads((self.base / "settings.json").read_text())["update"])
        code, said = self.install("-Remove")
        self.assertEqual(code, 0, said)
        self.assertFalse(self.task.exists())


if __name__ == "__main__":
    unittest.main()
