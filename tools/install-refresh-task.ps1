# Registers (or with -Remove, deletes) a Windows scheduled task that starts the background refresh at logon:
# pipeline\fpl_refresh.py --watch, hidden, for the current user only. It rebuilds the gear scores and the
# rotation orders each time the game saves (/reload or logout) and installs them for the next /reload.
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$name = 'ForeverProtLogger refresh'
if ($Remove) {
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    Write-Output "Removed the scheduled task '$name'."
    return
}
$repo = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $repo '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonw)) { throw "No virtual environment Python at $pythonw (see tests\README.md)" }
# The task's scripts import pipeline\ and model\ modules through pyproject.toml's editable install, which records
# this checkout's paths. Installing here keeps the venv pointed at the checkout the task runs.
$python = Join-Path $repo '.venv\Scripts\python.exe'
& $python -m pip install --quiet -e $repo
if ($LASTEXITCODE -ne 0) { throw "pip install -e $repo failed (exit $LASTEXITCODE)" }
$action = New-ScheduledTaskAction -Execute $pythonw -Argument ('"' + (Join-Path $repo 'pipeline\fpl_refresh.py') + '" --watch') -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Description 'Rebuilds FPL gear scores and rotation after each game save.' -Force | Out-Null
Start-ScheduledTask -TaskName $name
Write-Output "Registered and started '$name'. Results: inputs\auto\last-refresh.md"
