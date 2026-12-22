"""tools/install-refresh-task.ps1: the move of the service's scheduled task to the launcher and back.

The ScheduledTasks commands are replaced by functions that keep one task in a JSON file and start its real command, so
no test touches the computer's own tasks. The checkout is a temporary one whose service writes its process number, as
fpl_service.py does, and then waits."""
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import venv

ROOT = Path(__file__).resolve().parents[1]
SHELL = shutil.which("powershell") or shutil.which("pwsh")
SERVICE = """import sys, time, os
from pathlib import Path
if "--help" in sys.argv:
    for name in ("refresh.lock", "update.lock"):
        with (Path(__file__).resolve().parents[1] / "inputs" / "auto" / name).open("r+b") as lock:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.lockf(lock, fcntl.LOCK_EX | fcntl.LOCK_NB, 1)
                sys.exit("the installer must hold both locks here")
            except OSError:
                pass
else:
    work = Path(__file__).resolve().parents[1] / "inputs" / "auto"
    (work / "service.pid").write_text(str(os.getpid()))
    with (work / "started.txt").open("a") as out:
        out.write(str(os.getpid()) + "\\n")
    time.sleep(60)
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
        [pscustomobject]@{ TaskName = $TaskName; State = $(if ($alive) { 'Running' } else { 'Ready' }) }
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
    $t = Read-Task; $t.execute = $Action.execute; $t.argument = $Action.argument; Write-Task $t }
function Register-ScheduledTask { param($TaskName, $Xml, $Action, $Trigger, $Settings, $Description, [switch]$Force)
    if ($Xml) { Write-Task ($Xml | ConvertFrom-Json) }
    else { Write-Task ([pscustomobject]@{ execute = $Action.execute; argument = $Action.argument; keep = $Settings; id = $null }) } }
function Stop-ScheduledTask { param($TaskName)
    $t = Read-Task
    if ($t.id) { Stop-Process -Id $t.id -Force -ErrorAction SilentlyContinue; $t.id = $null; Write-Task $t } }
function Start-ScheduledTask { param($TaskName)
    $t = Read-Task
    if ($env:FPL_TEST_BREAK -and $t.argument -match 'service_launcher') { return }
    $t.id = (Start-Process -FilePath $t.execute -ArgumentList $t.argument -PassThru).Id
    Write-Task $t }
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
        self.repo, self.launchers = self.tmp / "checkout", self.tmp / "service"
        self.work = self.repo / "inputs" / "auto"
        self.work.mkdir(parents=True)
        (self.repo / "pipeline").mkdir()
        (self.repo / "tools").mkdir()
        for name in ("pipeline/service_start.py", "pipeline/checkout_lock.py", "tools/service_launcher.py"):
            shutil.copyfile(ROOT / name, self.repo / name)
        self.service = self.repo / "pipeline" / "fpl_service.py"
        self.service.write_text(SERVICE, encoding="utf-8")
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

    def install(self, *args, broken=False):
        script = self.tmp / "run.ps1"
        script.write_text(f"{SCHEDULER}\n& '{ROOT / 'tools' / 'install-refresh-task.ps1'}' -Repo '{self.repo}' "
                          f"-LauncherDir '{self.launchers}' -WaitSeconds {4 if broken else 30} -SteadySeconds 1 "
                          f"{' '.join(args)}\n", encoding="utf-8")
        env = {**os.environ, "FPL_TEST_TASK": str(self.task), "FPL_TEST_BREAK": "1" if broken else ""}
        with (self.tmp / "out.txt").open("w+", encoding="utf-8", errors="replace") as out:  # no pipe a service holds
            code = subprocess.run([SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                                  stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=env, timeout=120).returncode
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
        [launcher] = self.launchers.glob("*/service_launcher.py")
        self.assertEqual(self.running(), {**self.old, "argument": f'-I "{launcher}" "{self.repo}"'})
        self.assertTrue((launcher.parent / "service_start.py").is_file())
        code, said = self.install()                     # again: the saved task stays the one before the launcher
        self.assertEqual(code, 0, said)
        code, said = self.install("-Rollback")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.running(), self.old)

    def test_the_move_ends_a_service_the_stopped_task_left_running(self):
        self.start_old()
        left = subprocess.Popen([sys.executable, str(self.service)])
        self.addCleanup(left.wait, 30)
        self.addCleanup(left.kill)
        for _ in range(100):
            if (self.work / "started.txt").exists():
                break
            time.sleep(0.1)
        code, said = self.install()
        self.assertEqual(code, 0, said)
        self.assertIsNotNone(left.wait(5))
        self.assertNotEqual(self.saved()["id"], left.pid)

    def test_a_launcher_that_starts_no_service_brings_the_old_task_back(self):
        self.start_old()
        code, said = self.install(broken=True)
        self.assertNotEqual(code, 0)
        self.assertIn(plain("is running again"), said)
        self.assertEqual(self.running(), self.old)

    def test_nothing_changes_when_the_move_cannot_begin(self):
        self.start_old()
        with self.subTest("an update under way"):
            (self.work / "update-undo.json").write_text("{}", encoding="utf-8")
            code, said = self.install()
            self.assertNotEqual(code, 0)
            self.assertIn(plain("update is under way"), said)
            (self.work / "update-undo.json").unlink()
        for name in ("refresh.lock", "update.lock"):
            with self.subTest("a build or an update holds a lock", name=name):
                with (self.work / name).open("a+b") as lock:
                    if os.name == "nt":
                        import msvcrt
                        lock.seek(0)
                        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.lockf(lock, fcntl.LOCK_EX | fcntl.LOCK_NB, 1)      # what .NET's FileStream.Lock uses here
                    code, said = self.install("-LockSeconds 1")
                self.assertNotEqual(code, 0)
                self.assertIn(plain("is running in this checkout"), said)
                self.assertFalse(self.launchers.exists())
        with self.subTest("a service that does not load"):
            self.service.write_text("def (\n", encoding="utf-8")
            code, said = self.install()
            self.assertNotEqual(code, 0)
            self.assertIn(plain("The task was not changed"), said)
        with self.subTest("a rollback with nothing saved"):
            self.assertNotEqual(self.install("-Rollback")[0], 0)
        self.assertEqual(self.saved(), self.old)

    def test_a_first_install_registers_and_starts_the_task(self):
        code, said = self.install("-NoUpdate")
        self.assertEqual(code, 0, said)
        task = self.running()
        self.assertEqual(task["keep"], "new settings")
        self.assertTrue(task["argument"].endswith(" --no-update"), task["argument"])


if __name__ == "__main__":
    unittest.main()
