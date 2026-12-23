"""tools/install-refresh-task.ps1: the move of the service's scheduled task to the installed versions and back.

The ScheduledTasks commands are replaced by functions that keep one task in a JSON file and start its real command, so
no test touches the computer's own tasks. The checkout is a temporary one whose old service, launcher and
version_setup.py are stand-ins, except that the launcher takes the PC back with the real service_launcher.claim;
tests/test_versions.py and test_version_service.py cover the real ones."""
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
from pipeline import service_launcher, version_marks

ROOT = Path(__file__).resolve().parents[1]
SHELL = shutil.which("powershell") or shutil.which("pwsh")
# Both services take the place of the one before and record their process number, as the real ones do, and then wait. The
# checkout's one ends when a version owns the PC.
END = f"""import sys, time, os, json
from pathlib import Path
sys.path.insert(0, {str(ROOT)!r})
from pipeline.child_process import alone

def serve(work, ready):
    with alone(work / "service.lock"):
        (work / "service.pid").write_text(str(os.getpid()))
        with (work / "started.txt").open("a") as out:
            out.write(f"{{os.getpid()}} {{time.time()}}\\n")
        ready()
        time.sleep(60)
"""
SERVICE = END + """
if "--help" in sys.argv:
    sys.exit()
work = Path(__file__).resolve().parents[1] / "inputs" / "auto"
if (work / "fails").exists():
    sys.exit(1)
if (work / "publisher").exists() and not (work / "versions-stopped").exists():
    sys.exit(4)
serve(work, lambda: None)
"""
LAUNCHER = END + """
from pipeline import service_launcher
base = Path(sys.argv[1])
work = Path(json.loads((base / "settings.json").read_text())["home"]) / "inputs" / "auto"
service_launcher.claim(base, service_launcher.returned(base))
def ready():
    (work / "publisher").write_text("0001-x")
    (base / "up").write_text(str(os.getpid()))
while (base / "unconfirmed").exists():      # its version fails, and it says so and goes on trying
    (work / "service-problem.md").write_text("no version works")
    time.sleep(1)
serve(work, (lambda: None) if (base / "hangs").exists() else ready)
"""
SETUP = """import argparse, json, shutil, sys
from pathlib import Path
ap = argparse.ArgumentParser()
ap.add_argument("--home", type=Path)
ap.add_argument("--base", type=Path)
ap.add_argument("--no-update", action="store_true")
ap.add_argument("--within")
ap.add_argument("--may-return", action="store_true")
args = ap.parse_args()
if args.may_return:
    sys.exit("CI failed on abc" if (args.home / "failed-checks").exists() else 0)
if (args.home / "broken-commit").exists():
    sys.exit("The tests failed")
launcher = args.base / "launcher" / "x" / "service_launcher.py"
launcher.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile(Path(__file__).with_name("launcher.py"), launcher)
(args.base / "next").mkdir(exist_ok=True)
(args.base / "next" / "settings.json").write_text(json.dumps({"home": str(args.home), "update": not args.no_update}))
(args.base / "next" / "installation.json").write_text(json.dumps({"addon": (args.home / "game.txt").read_text()}))
print("Installed 0001-x.")
print(json.dumps({"python": sys.executable, "launcher": str(launcher.resolve()), "base": str(args.base.resolve()), "version": "0001-x"}))
"""
# A real task has triggers, settings and an account; "keep" stands for everything an action change must not touch.
# As in Windows, the commands lie in a module: an error of theirs ends the caller's command only when the caller asks for
# that, whatever $ErrorActionPreference it has set. The errors are those that Windows Server 2025 gave on 22 December 2026.
SCHEDULER = """
$null = New-Module -Name Tasks -ScriptBlock {
$store, $until, $silent = $env:FPL_TEST_TASK, [datetime]0, $false
function Read-Task { if (Test-Path -LiteralPath $store) { Get-Content -Raw -LiteralPath $store | ConvertFrom-Json } }
function Write-Task($t) { $t | ConvertTo-Json | Set-Content -LiteralPath $store }
function Find-Task($name) {
    $t = Read-Task
    if ($t) { return $t }
    Write-Error 'The system cannot find the file specified.' -Category ObjectNotFound -ErrorId 'HRESULT 0x80070002'
}
# FPL_TEST_FAULT is "<number>:<kind>": the command with that number is refused, the installer is ended just before or after
# it, or the program that the command ended is still "ending" for some seconds: Windows goes on listing it as running and
# drops a start. "unanswered" is the same, and the first question after the command gets no answer.
function Step($name, [scriptblock]$do) {
    Add-Content -LiteralPath "$store.steps" -Value $name
    $n, $kind = "$env:FPL_TEST_FAULT" -split ':'
    $now = "$(@(Get-Content -LiteralPath "$store.steps").Count)" -eq $n
    if ($now -and $kind -eq 'refused') {
        return Write-Error "refused: $name" -Category PermissionDenied -ErrorId 'HRESULT 0x80070005'
    }
    if ($now -and $kind -eq 'before') { [Environment]::Exit(99) }
    & $do
    if ($now -and $kind -eq 'after') { [Environment]::Exit(99) }
    if ($now -and $kind -in 'ending', 'unanswered') { $script:until = (Get-Date).AddSeconds(4); $script:silent = $kind -eq 'unanswered' }
}
function Test-Running($t) { (Get-Date) -lt $until -or ($t.id -and (Get-Process -Id $t.id -ErrorAction SilentlyContinue)) }
function Get-ScheduledTask { [CmdletBinding()] param($TaskName)
    if ($silent) { $script:silent = $false; return Write-Error 'The operation has timed out.' -Category OperationTimeout }
    if ($env:FPL_TEST_FAULT -eq 'denied') {
        return Write-Error 'Access is denied.' -Category PermissionDenied -ErrorId 'HRESULT 0x80070005'
    }
    if ($env:FPL_TEST_FAULT -eq 'silent') { throw 'Cannot connect to CIM server. The service is disabled.' }
    if ($env:FPL_TEST_FAULT -eq 'file') {           # of the same category as the answer that there is no such task
        return Write-Error 'The system cannot find the file specified.' -Category ObjectNotFound -ErrorId 'HRESULT 0x80070002'
    }
    $t = Read-Task
    if (-not $t) {
        return Write-Error "No MSFT_ScheduledTask objects found with property 'TaskName' equal to '$TaskName'." `
            -Category ObjectNotFound -ErrorId 'CmdletizationQuery_NotFound_TaskName'
    }
    [pscustomobject]@{ TaskName = $TaskName; Actions = @([pscustomobject]@{ Arguments = $t.argument })
                       State = $(if ((Test-Running $t) -or $env:FPL_TEST_FAULT -eq 'listed') { 'Running' } else { 'Ready' }) }
}
function New-ScheduledTaskAction { [CmdletBinding()] param($Execute, $Argument, $WorkingDirectory)
    [pscustomobject]@{ execute = $Execute; argument = $Argument } }
function New-ScheduledTaskTrigger { [CmdletBinding()] param([switch]$AtLogOn, $User) 'trigger' }
function New-ScheduledTaskSettingsSet { [CmdletBinding()] param([switch]$AllowStartIfOnBatteries,
    [switch]$DontStopIfGoingOnBatteries, $ExecutionTimeLimit, $MultipleInstances, $Priority, $RestartCount,
    $RestartInterval, [switch]$StartWhenAvailable)
    'new settings' }
function Export-ScheduledTask { [CmdletBinding()] param($TaskName)
    $t = Find-Task $TaskName
    if ($t) { $t.id = $null; $t | ConvertTo-Json } }
function Set-ScheduledTask { [CmdletBinding()] param($TaskName, $Action)
    $t = Find-Task $TaskName
    if ($t) { Step 'set' { $t.execute = $Action.execute; $t.argument = $Action.argument; Write-Task $t } } }
function Register-ScheduledTask { [CmdletBinding()] param($TaskName, $Xml, $Action, $Trigger, $Settings, $Description,
    [switch]$Force)
    if (-not $Force -and (Read-Task)) {
        return Write-Error 'Cannot create a file when that file already exists.' -Category ResourceExists -ErrorId 'HRESULT 0x800700b7'
    }
    Step 'register' {
        if ($env:FPL_TEST_WATCH) { & $env:FPL_TEST_PYTHON $env:FPL_TEST_WATCH }
        if ($Xml) { Write-Task ($Xml | ConvertFrom-Json) }
        else { Write-Task ([pscustomobject]@{ execute = $Action.execute; argument = $Action.argument; keep = $Settings; id = $null }) } } }
function Stop-ScheduledTask { [CmdletBinding()] param($TaskName)
    $t = Find-Task $TaskName
    if ($t) { Step 'stop' {
        if ($t.id) { Stop-Process -Id $t.id -Force -ErrorAction SilentlyContinue; $t.id = $null; Write-Task $t } } } }
function Unregister-ScheduledTask { [CmdletBinding(SupportsShouldProcess)] param($TaskName)
    $t = Find-Task $TaskName
    if ($t) { Step 'unregister' { Remove-Item -LiteralPath $store } } }
function Start-ScheduledTask { [CmdletBinding()] param($TaskName)
    $t = Find-Task $TaskName
    if (-not $t -or $env:FPL_TEST_BREAK -and $t.argument -match 'service_launcher') { return }
    Step 'start' {
        if (Test-Running $t) { return }
        $t.id = (Start-Process -FilePath $t.execute -ArgumentList $t.argument -PassThru).Id
        Write-Task $t
        if ($env:FPL_TEST_KEEP -eq 'started' -and $t.argument -match 'service_launcher') { Lock-Processes } } }
Export-ModuleMember -Function *-ScheduledTask*
}
# Which processes can't be ended: 'all', or the ones there once the new service is 'started'.
function global:Lock-Processes {
    function global:Stop-Process { param($Id, [switch]$Force) }
    function global:taskkill.exe { }
}
if ($env:FPL_TEST_KEEP -eq 'all') { Lock-Processes }
if ($env:FPL_TEST_KEEP -eq 'unknown') {
    function global:Get-Process { param($Id, $ErrorAction)
        if ("$Id" -eq '4242') { throw 'Access is denied' }
        Microsoft.PowerShell.Management\\Get-Process -Id $Id -ErrorAction $ErrorAction }
}
# The service ends by itself once Windows has said when it began, which it says no second time (22 December 2026).
if ($env:FPL_TEST_KEEP -eq 'ends') {
    function global:Get-Process { param($Id, $ErrorAction)
        $process = Microsoft.PowerShell.Management\\Get-Process -Id $Id -ErrorAction $ErrorAction
        Add-Member -InputObject $process -Force ScriptProperty StartTime {
            if ($global:ended) { return }
            $global:ended = $true
            $this.PSBase.StartTime
            $this.PSBase.Kill()
        }
        $process }
}
"""


def began(pid: int) -> float | None:
    """When the process with this number began on Windows, as a time stamp. None when no process has it (and on other
    systems), 0 when Windows doesn't say."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    times = [wintypes.FILETIME() for _ in range(4)]
    handle = wintypes.HANDLE(kernel.OpenProcess(0x1000, False, pid))        # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return 0.0 if ctypes.get_last_error() == 5 else None        # ERROR_ACCESS_DENIED: it exists
    try:
        if not kernel.GetProcessTimes(handle, *map(ctypes.byref, times)):
            return 0.0
    finally:
        kernel.CloseHandle(handle)
    # 100 ns steps since 1601, 11644473600 s before the time stamps' zero
    return ((times[0].dwHighDateTime << 32) + times[0].dwLowDateTime) / 1e7 - 11644473600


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
        (self.repo / "game.txt").write_text("first game")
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
        rows = [(int(pid), began(int(pid)), float(at)) for pid, at in rows]
        return [pid for pid, first, at in rows if first is not None and first <= at]

    def end_services(self):
        for pid in self.started():
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass

    def saved(self):
        return json.loads(self.task.read_text(encoding="utf-8-sig"))

    def owner(self):
        """Who may publish, as pipeline/locations.py reads it."""
        returned = (self.work / "versions-stopped").exists() or not (self.work / "publisher").exists()
        return "checkout" if returned else "versions"

    def install(self, *args, broken=False, wait=30, trial=True, keep="", fault="", watch=""):
        where = f"-ServiceDir '{self.base.as_posix()}' -Name trial -Within '{self.tmp}'" if trial else ""
        script = self.tmp / "run.ps1"
        script.write_text(f"{SCHEDULER}\n& '{ROOT / 'tools' / 'install-refresh-task.ps1'}' -Repo '{self.repo}' "
                          f"{where} -WaitSeconds {wait} -SteadySeconds 1 "
                          f"{' '.join(args)}\n", encoding="utf-8")
        # Without this folder Windows PowerShell writes its cache into the working folder.
        (self.tmp / "profile" / "AppData" / "Local").mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "USERPROFILE": str(self.tmp / "profile"), "FPL_TEST_TASK": str(self.task),
               "FPL_TEST_KEEP": keep, "FPL_TEST_FAULT": fault, "FPL_TEST_PYTHON": sys.executable, "FPL_TEST_WATCH": watch,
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
        expected = f'-E -s "{launcher.resolve()}" "{self.base.resolve()}" "trial"'
        self.assertEqual((new["argument"], new["keep"]), (expected, self.old["keep"]))
        self.assertEqual(self.owner(), "versions")
        code, said = self.install()                     # again: the saved task stays the one before the versions
        self.assertEqual(code, 0, said)
        code, said = self.install("-Rollback")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.running(), self.old)
        self.assertEqual(self.owner(), "checkout", "a version's build could still publish")

    def test_a_return_needs_a_commit_that_passed_its_checks(self):
        self.start_old()
        self.assertEqual(self.install()[0], 0)
        (self.repo / "failed-checks").write_text("")
        running = self.saved()
        code, said = self.install("-Rollback")
        self.assertNotEqual(code, 0)
        self.assertIn(plain("CI failed on abc"), said)
        self.assertIn(plain("Nothing was changed"), said)
        self.assertEqual(self.saved(), running)
        self.assertEqual(self.owner(), "versions")

    def test_a_new_game_folder_is_used_only_once_its_service_runs(self):
        """The version that worked in the old folder still can after each kind of failure, and after the settings are put back."""
        files = [self.work / "installation.json", self.base / "settings.json"]
        self.start_old()
        self.assertEqual(self.install()[0], 0)
        old = [f.read_bytes() for f in files]
        self.assertIn(b"first game", old[0])
        (self.repo / "game.txt").write_text("second game")
        for failure in ("setup", "service", "register"):
            with self.subTest(failure):
                (self.repo / "broken-commit").write_text("") if failure == "setup" else None
                (self.base / "unconfirmed").write_text("") if failure == "service" else None
                Path(f"{self.task}.steps").unlink(missing_ok=True)
                if failure == "service":        # the version that worked comes back when the new launcher is ended
                    threading.Timer(12 if os.name == "nt" else 4, (self.base / "unconfirmed").unlink).start()
                code, said = self.install("-NoUpdate", wait=8 if os.name == "nt" else 2,
                                          fault="2:refused" if failure == "register" else "")
                self.assertNotEqual(code, 0, said)
                self.assertEqual([f.read_bytes() for f in files], old)
                (self.repo / "broken-commit").unlink(missing_ok=True)
                self.one_service(failure)
        code, said = self.install()
        self.assertEqual(code, 0, said)
        self.assertIn(b"second game", files[0].read_bytes())

    def test_a_process_that_began_after_the_file_was_written_is_left_alone(self):
        self.start_old()
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(other.wait, 30)
        self.addCleanup(other.kill)
        file = self.work / "service.pid"
        file.write_text(str(other.pid))
        os.utime(file, (time.time() - 3600,) * 2)       # the number of a service that ended an hour ago
        code, said = self.install()
        self.assertEqual(code, 0, said)
        self.assertIsNone(other.poll())

    def test_a_process_that_windows_does_not_describe_counts_as_running(self):
        self.start_old()
        (self.work / "service.pid").write_text("4242")
        code, said = self.install(keep="unknown")
        self.assertNotEqual(code, 0)
        self.assertIn(plain("does not say whether the process 4242"), said)
        self.assertEqual(self.running(), self.old)

    def test_a_service_that_ends_by_itself_meanwhile_does_not_hold_back_the_move(self):
        self.start_old()
        left = subprocess.Popen([sys.executable, str(self.service)])
        self.addCleanup(left.wait, 30)
        self.addCleanup(left.kill)
        threading.Thread(target=left.wait, daemon=True).start()
        for _ in range(100):
            if (self.work / "started.txt").exists():
                break
            time.sleep(0.1)
        code, said = self.install(keep="ends")
        self.assertEqual(code, 0, said)
        self.one_service(said)

    def test_a_service_that_holds_its_lock_counts_as_running_whatever_its_number_says(self):
        self.start_old()
        with version_marks.only_one(self.work / "watcher.lock"):
            code, said = self.install()
        self.assertNotEqual(code, 0)
        self.assertIn(plain("still holds watcher.lock"), said)
        self.assertEqual(self.running(), self.old)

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
                    (self.base / ("hangs" if keep else "unconfirmed")).write_text("")
                code, said = self.install(wait=20 if os.name == "nt" or keep else 6, broken=confirmed, keep=keep)
                self.assertNotEqual(code, 0)
                self.assertIn(plain("is running again"), said)
                self.assertEqual(plain("could not be ended") in said, bool(keep), said)
                self.assertEqual(self.running(), self.old)
                self.assertEqual(self.owner(), "checkout")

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
        self.assertEqual(self.owner(), "versions")

    def alive(self):
        """The numbers of the service processes that still run."""
        found = self.started()
        if os.name == "nt":
            listed = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, check=True).stdout
            return [pid for pid in found if f'","{pid}","' in listed]
        return [pid for pid in found if Path(f"/proc/{pid}/stat").exists()
                and Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"]

    def one_service(self, note):
        """Exactly one service runs and goes on, and it owns the results: the one of the task that is registered. A new
        service ends the one before a moment after it started, so one look can still see that one."""
        wanted = "versions" if "service_launcher" in self.saved()["argument"] else "checkout"
        good, since, end = None, 0.0, time.monotonic() + 40
        while True:
            alive, owner = self.alive(), self.owner()
            now = time.monotonic()
            if len(alive) != 1 or owner != wanted:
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
            self.task.write_text(json.dumps({**task, "id": process.pid}), encoding="utf-8")

    def test_one_service_is_left_after_a_fault_at_every_step(self):
        """Each command of the task scheduler is refused once, and the installer is ended before and after it, during a move,
        a move whose service doesn't start, a return, a return to a service that doesn't start and a removal. When the
        installer goes on, a service runs at its end. When it was ended, one runs after the next logon. Then another move
        works, which is also the documented repair when nothing runs. Each case has its own folder, so that a process one case leaves can't take part in another."""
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
                    test.assertEqual((test.alive(), test.owner()), ([], "checkout"), note)
                    return
                if code == 99:
                    test.logon()
                # Ended between the two registrations of a return to a service that doesn't run, the installer leaves that
                # service's task. Nothing publishes, and the next run of the installer mends it.
                # The same holds for a move to versions that don't start: the launcher stays, says so and goes on trying.
                launcher = "service_launcher" in test.saved()["argument"]
                if code == 99 and case == ("failed move" if launcher else "failed return"):
                    test.assertEqual(test.alive(), [], note)
                    if launcher:
                        for _ in range(100):
                            if (test.work / "service-problem.md").exists():
                                break
                            time.sleep(0.1)
                        test.assertTrue((test.work / "service-problem.md").exists(), note)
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
        for name, record in (("update-state.json", '{"move_back_to": "abc"}'), ("checkout-before", "a" * 40)):
            with self.subTest(unfinished=name):
                (self.work / name).write_text(record, encoding="utf-8")
                code, said = self.install()
                self.assertNotEqual(code, 0)
                self.assertIn(plain("could not undo a failed update"), said)
                (self.work / name).unlink()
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

    def test_a_question_that_windows_does_not_answer_changes_nothing(self):
        self.start_old()
        self.assertEqual(self.install()[0], 0)
        running, owner = self.saved(), self.owner()
        files = {f: f.read_bytes() for f in (self.work / "installation.json", self.base / "settings.json")}
        (self.repo / "game.txt").write_text("second game")
        for fault in ("denied", "silent", "file"):
            for action in ("", "-Rollback", "-Remove"):
                with self.subTest(fault=fault, action=action):
                    code, said = self.install(action, fault=fault)
                    self.assertNotEqual(code, 0)
                    self.assertIn(plain("does not say whether the task"), said)
                    self.assertEqual((self.saved(), self.owner(), {f: f.read_bytes() for f in files}), (running, owner, files))
        self.one_service("")

    def test_a_task_that_windows_goes_on_listing_as_running_is_not_replaced(self):
        self.start_old()
        code, said = self.install("-LockSeconds 1", fault="listed")
        self.assertNotEqual(code, 0)
        self.assertIn(plain("as running"), said)
        self.assertIn(plain("was not changed"), said)
        self.assertEqual({**self.saved(), "id": None}, self.old)

    def test_a_start_that_windows_drops_is_given_again(self):
        """It does so while the program that it stopped is still ending. No service would run afterwards."""
        for fault, limit, says in (("1:ending", 3, "was not changed"), ("1:unanswered", 20, ""), ("4:ending", 3, "is running again")):
            with self.subTest(fault):
                self.setUp()
                self.start_old()
                self.base.mkdir(parents=True, exist_ok=True)
                if fault.startswith("4"):                           # the stop of a new service that did not come up
                    (self.base / "unconfirmed").write_text("")
                code, said = self.install(f"-LockSeconds {limit}", fault=fault, wait=30 if os.name == "nt" else 12)
                self.assertEqual(code == 0, not says, said)
                self.assertIn(plain(says), said)
                self.one_service(said)
                self.assertEqual("service_launcher" in self.running()["argument"], not says)

    def test_a_setting_that_can_not_be_read_is_not_taken_for_a_missing_one(self):
        """A folder in a file's place: Windows refuses to read it, as it does for a file that another program holds."""
        self.start_old()
        self.assertEqual(self.install()[0], 0)
        record = self.work / "installation.json"
        record.unlink()
        record.mkdir()
        code, said = self.install()
        self.assertNotEqual(code, 0, said)
        self.assertTrue(record.is_dir(), "the installer deleted what it could not read")
        self.one_service(said)
        with self.subTest("the settings that say whose task it is"):
            settings = self.base / "settings.json"
            settings.unlink()
            settings.mkdir()
            running = self.saved()
            for action in ("", "-Rollback", "-Remove"):
                code, said = self.install(action)
                self.assertNotEqual(code, 0, said)
                self.assertEqual(self.saved(), running)

    def test_damaged_settings_do_not_hold_back_their_repair(self):
        for damaged in (None, "", "{", "[]"):
            with self.subTest(damaged):
                self.setUp()
                self.start_old()
                self.assertEqual(self.install()[0], 0)
                settings = self.base / "settings.json"
                settings.unlink() if damaged is None else settings.write_text(damaged)
                code, said = self.install()
                self.assertEqual(code, 0, said)
                self.assertEqual(json.loads(settings.read_text())["home"], str(self.repo))
                self.one_service("")

    def test_a_launcher_that_is_left_does_not_take_the_pc_back_after_a_return(self):
        """It read the number in versions-stopped while the task was registered, waited for its turn and claims the PC then."""
        self.start_old()
        self.assertEqual(self.install()[0], 0)
        watch, seen = self.tmp / "watch.py", self.tmp / "seen.txt"
        watch.write_text(f"""import sys
from pathlib import Path
sys.path.insert(0, {str(ROOT)!r})
from pipeline import service_launcher
Path({str(seen)!r}).write_text(service_launcher.returned(Path({str(self.base)!r})) or "")
""", encoding="utf-8")
        code, said = self.install("-Rollback", watch=str(watch))
        self.assertEqual(code, 0, said)
        self.assertTrue(seen.read_text(), "the checkout did not own the PC when its task was registered")
        with self.assertRaisesRegex(service_launcher.Returned, "was returned"):
            service_launcher.claim(self.base, seen.read_text())
        self.assertEqual(self.owner(), "checkout")
        self.one_service("")

    def test_a_first_install_that_is_refused_leaves_nothing(self):
        code, said = self.install(fault="1:refused")
        self.assertNotEqual(code, 0)
        self.assertIn(plain("refused: register"), said)
        self.assertIn(plain("There is no task"), said)
        self.assertFalse(self.task.exists())
        self.assertEqual([f.exists() for f in (self.work / "installation.json", self.base / "settings.json")], [False, False])
        with self.subTest("a service that doesn't come up keeps its task and its settings"):
            (self.base / "unconfirmed").write_text("")
            code, said = self.install(wait=8 if os.name == "nt" else 3)
            self.assertNotEqual(code, 0)
            self.assertIn(plain("goes on trying"), said)
            self.assertTrue((self.base / "settings.json").exists())
            (self.base / "unconfirmed").unlink()
            self.one_service(said)

    def test_a_removal_can_be_finished_later(self):
        self.start_old()
        self.assertEqual(self.install()[0], 0)
        Path(f"{self.task}.steps").unlink()
        self.assertEqual(self.install("-Remove", fault="2:after")[0], 99)
        self.assertFalse(self.task.exists())
        code, said = self.install("-Remove")
        self.assertEqual(code, 0, said)
        self.assertEqual((self.alive(), self.owner()), ([], "checkout"))

    def test_every_scheduler_command_reports_its_failure(self):
        """The module's commands go on after a failure unless each is told to stop."""
        text = (ROOT / "tools" / "install-refresh-task.ps1").read_text(encoding="utf-8")
        self.assertIn("$PSDefaultParameterValues = @{ '*-ScheduledTask*:ErrorAction' = 'Stop' }", text)
        self.assertEqual([line for line in text.splitlines() if "-ScheduledTask" in line and "SilentlyContinue" in line], [])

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
