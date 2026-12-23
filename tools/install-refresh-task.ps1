# Registers (or with -Remove, deletes) a Windows scheduled task, for the current user only, that runs
# pipeline\fpl_service.py hidden from logon. The service keeps pipeline\fpl_refresh.py --watch running, which
# rebuilds the gear scores, rotation orders and advice after each game save (/reload or logout) and installs them
# for the next /reload. Every minute it also takes new commits of this checkout's branch (release), runs their install tests,
# deploys the addon when the installed copy differs, and rebuilds the tables on the new code; the next /reload loads them.
# -NoUpdate keeps the watcher but leaves the code and the installed addon alone.
# Running it again replaces the task and restarts it on this checkout's code.
param([switch]$Remove, [switch]$NoUpdate)
$ErrorActionPreference = 'Stop'
$name = 'ForeverProtLogger refresh'
$repo = Split-Path -Parent $PSScriptRoot
$service = '"' + (Join-Path $repo 'pipeline\fpl_service.py') + '"'
$python = Join-Path $repo '.venv\Scripts\python.exe'
# Stopping the task ends only the process that restarts the service, so the service and its watcher are ended first.
function Stop-Running {
    if (-not (Test-Path -LiteralPath $python)) { return }
    $ended = Start-Process -FilePath $python -ArgumentList $service, '--stop' -Wait -PassThru -NoNewWindow
    if ($ended.ExitCode) { throw 'A table build or an update is running, or the service did not end. The task was not changed; try again later.' }
}
if ($Remove) {
    Stop-Running
    Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    Write-Output "Removed the scheduled task '$name'."
    return
}
$pythonw = Join-Path $repo '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonw)) { throw "No virtual environment Python at $pythonw (see tests\README.md)" }
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw 'git is not on PATH; the service needs it to update the checkout.' }
$arguments = $service
if ($NoUpdate) { $arguments += ' --no-update' }
$action = New-ScheduledTaskAction -Execute $pythonw -Argument $arguments -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
# Priority 7 is below normal, so builds yield the CPU to the game. A service that crashes is started again.
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -Priority 7 `
    -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 5) -StartWhenAvailable
Stop-Running
Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings `
    -Description 'Keeps the FPL refresh running and the checkout and addon up to date.' -Force | Out-Null
Start-ScheduledTask -TaskName $name
Start-Sleep -Seconds 5
$state = (Get-ScheduledTask -TaskName $name).State
Write-Output "Registered and started '$name' (state: $state)."
Write-Output 'Events: inputs\auto\service.log. Tables: inputs\auto\last-refresh.md. Code updates: inputs\auto\last-update.md.'
