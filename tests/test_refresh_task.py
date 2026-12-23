"""tools/install-refresh-task.ps1. The ScheduledTasks commands are replaced by functions that record their arguments, so no
test touches the computer's own tasks."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "install-refresh-task.ps1"
SHELL = shutil.which("powershell") or shutil.which("pwsh")
STAND_INS = """
$script:calls = @()
function New-ScheduledTaskAction { param($Execute, $Argument, $WorkingDirectory) $PSBoundParameters }
function New-ScheduledTaskTrigger { }
function New-ScheduledTaskSettingsSet { }
function Get-ScheduledTask { @{State = 'Running'} }
function Start-Sleep { }
function Start-Process { param($FilePath, $ArgumentList, [switch]$Wait, [switch]$PassThru, [switch]$NoNewWindow)
    $script:calls += @{end = "$ArgumentList"}; @{ExitCode = $exitCode} }
function Stop-ScheduledTask { $script:calls += @{stop = "$args"} }
function Start-ScheduledTask { $script:calls += @{start = "$args"} }
function Unregister-ScheduledTask { $script:calls += @{unregister = "$args"} }
function Register-ScheduledTask {
    param($TaskName, $Action, $Trigger, $Settings, $Description, [switch]$Force)
    $script:calls += @{register = $TaskName; run = $Action.Execute; argument = $Action.Argument; at = $Action.WorkingDirectory}
}
"""


@unittest.skipUnless(SHELL, "needs PowerShell")
class InstallRefreshTask(unittest.TestCase):
    def calls(self, *switches, python=True, busy=0):
        with tempfile.TemporaryDirectory() as tmp:
            self.repo = Path(tmp).resolve()
            (self.repo / "tools").mkdir()
            shutil.copyfile(SCRIPT, self.repo / "tools" / SCRIPT.name)
            if python:
                (self.repo / ".venv" / "Scripts").mkdir(parents=True)
                for name in ("python.exe", "pythonw.exe"):
                    (self.repo / ".venv" / "Scripts" / name).touch()
            command = (f"$exitCode = {busy}\n{STAND_INS}\n$null = . '{self.repo / 'tools' / SCRIPT.name}' {' '.join(switches)}\n"
                       "ConvertTo-Json -Compress @($script:calls)")
            done = subprocess.run([SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
                                  capture_output=True, text=True)
            return done, json.loads(done.stdout) if done.returncode == 0 else None

    def test_the_task_runs_the_checkouts_service(self):
        for switches, end in (((), "fpl_service.py\""), (("-NoUpdate",), "fpl_service.py\" --no-update")):
            _, calls = self.calls(*switches)
            self.assertEqual([next(iter(set(call) & {"end", "stop", "register", "start"})) for call in calls],
                             ["end", "stop", "register", "start"])
            self.assertTrue(calls[0]["end"].endswith("fpl_service.py\" --stop"), calls[0])
            task = calls[2]
            self.assertTrue(task["run"].endswith("pythonw.exe"), task)
            self.assertTrue(task["argument"].endswith(end), task)

    def test_nothing_changes_without_the_environment(self):
        done, _ = self.calls(python=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("No virtual environment", done.stderr)

    def test_remove(self):
        _, calls = self.calls("-Remove")
        self.assertEqual([sorted(call) for call in calls], [["end"], ["stop"], ["unregister"]])

    def test_a_running_build_keeps_the_task(self):
        for switches in ((), ("-Remove",)):
            done, _ = self.calls(*switches, busy=1)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("A table build", done.stderr)      # PowerShell wraps the rest of the message


if __name__ == "__main__":
    unittest.main()
