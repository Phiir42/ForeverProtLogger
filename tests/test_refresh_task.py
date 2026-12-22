"""tools/install-refresh-task.ps1: the move of the service's scheduled task to the installed versions and back.

The ScheduledTasks commands are replaced by functions that keep one task in a JSON file and start its real command, so
no test touches the computer's own tasks. The checkout is a temporary one whose old service, launcher and
version_setup.py are stand-ins; tests/test_versions.py and test_version_service.py cover the real ones."""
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

ROOT = Path(__file__).resolve().parents[1]
SHELL = shutil.which("powershell") or shutil.which("pwsh")
# Both services record their process number, as the real ones do, and then wait.
SERVICE = """import sys, time, os
from pathlib import Path
work = Path(__file__).resolve().parents[1] / "inputs" / "auto"
(work / "service.pid").write_text(str(os.getpid()))
with (work / "started.txt").open("a") as out:
    out.write(str(os.getpid()) + "\\n")
time.sleep(60)
"""
LAUNCHER = """import json, os, sys, time
from pathlib import Path
base = Path(sys.argv[1])
work = Path(json.loads((base / "settings.json").read_text())["home"]) / "inputs" / "auto"
(work / "service.pid").write_text(str(os.getpid()))
with (work / "started.txt").open("a") as out:
    out.write(str(os.getpid()) + "\\n")
if not (base / "unconfirmed").exists():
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
# If the PC went off right after a task was registered, that task must be able to run.
function Test-Order { "$(Test-Path -LiteralPath $env:FPL_TEST_STOPPED)" | Add-Content -LiteralPath "$store.order" }
function Set-ScheduledTask { param($TaskName, $Action)
    Test-Order
    $t = Read-Task; $t.execute = $Action.execute; $t.argument = $Action.argument; Write-Task $t }
function Register-ScheduledTask { param($TaskName, $Xml, $Action, $Trigger, $Settings, $Description, [switch]$Force)
    Test-Order
    if ($Xml) { Write-Task ($Xml | ConvertFrom-Json) }
    else { Write-Task ([pscustomobject]@{ execute = $Action.execute; argument = $Action.argument; keep = $Settings; id = $null }) } }
function Stop-ScheduledTask { param($TaskName)
    $t = Read-Task
    if ($t.id) { Stop-Process -Id $t.id -Force -ErrorAction SilentlyContinue; $t.id = $null; Write-Task $t } }
function Unregister-ScheduledTask { param($TaskName, [switch]$Confirm) Remove-Item -LiteralPath $store }
# Which processes can't be ended: 'all', or the ones there once the new service is 'started'.
function Lock-Processes {
    function global:Stop-Process { param($Id, [switch]$Force) }
    function global:taskkill.exe { }
}
if ($env:FPL_TEST_KEEP -eq 'all') { Lock-Processes }
function Start-ScheduledTask { param($TaskName)
    $t = Read-Task
    if ($env:FPL_TEST_BREAK -and $t.argument -match 'service_launcher') { return }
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

    def end_services(self):
        started = self.work / "started.txt"
        for pid in started.read_text().split() if started.exists() else []:
            try:
                os.kill(int(pid), signal.SIGTERM)
            except OSError:
                pass

    def saved(self):
        return json.loads(self.task.read_text(encoding="utf-8-sig"))

    def install(self, *args, broken=False, wait=30, trial=True, keep=""):
        where = f"-ServiceDir '{self.base}' -Name trial -Within '{self.tmp}'" if trial else ""
        script = self.tmp / "run.ps1"
        script.write_text(f"{SCHEDULER}\n& '{ROOT / 'tools' / 'install-refresh-task.ps1'}' -Repo '{self.repo}' "
                          f"{where} -WaitSeconds {wait} -SteadySeconds 1 "
                          f"{' '.join(args)}\n", encoding="utf-8")
        # Without this folder Windows PowerShell writes its cache into the working folder.
        (self.tmp / "profile" / "AppData" / "Local").mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "USERPROFILE": str(self.tmp / "profile"), "FPL_TEST_TASK": str(self.task),
               "FPL_TEST_STOPPED": str(self.work / "versions-stopped"), "FPL_TEST_KEEP": keep,
               "FPL_TEST_BREAK": "1" if broken else ""}
        with (self.tmp / "out.txt").open("w+", encoding="utf-8", errors="replace") as out:  # no pipe a service holds
            code = subprocess.run([SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                                  stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=env, cwd=self.tmp,
                                  timeout=120).returncode
            out.seek(0)
            order = Path(f"{self.task}.order")
            self.assertNotIn("True", order.read_text(encoding="utf-8-sig") if order.exists() else "")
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
        self.assertIsNone(left.poll())
        self.assertEqual(self.running(), self.old)

    def test_a_launcher_that_does_not_work_brings_the_old_task_back(self):
        for confirmed, keep in ((True, ""), (False, ""), (False, "started")):
            with self.subTest(confirmed=confirmed, keep=keep):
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
        self.service.write_text("raise SystemExit(1)", encoding="utf-8")
        code, said = self.install("-Rollback", wait=20 if os.name == "nt" else 6)
        self.assertNotEqual(code, 0)
        self.assertIn(plain("is running again"), said)
        self.assertIn("service_launcher", self.running()["argument"])
        self.assertFalse((self.work / "versions-stopped").exists())
        self.assertTrue((self.work / "publisher").exists())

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
