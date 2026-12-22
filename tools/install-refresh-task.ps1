# Registers a Windows scheduled task, for the current user only, that runs the PC service hidden from logon. The service
# keeps pipeline\fpl_refresh.py --watch running, which rebuilds the gear scores, rotation orders and advice after each
# game save (/reload or logout) and installs them for the next /reload. Every minute it also pulls new commits of this
# checkout's branch, runs the fast tests, deploys the addon when the installed copy differs, and rebuilds the tables on
# the new code; the next /reload loads them.
#
# The task runs tools\service_launcher.py from a copy outside the checkout, with pipeline\service_start.py beside it, so a
# failed update can't break the files that undo it. Run this again after either changes. An existing task keeps its
# triggers, settings and account; only its action changes. If the service doesn't start, the previous task comes back
# and is started.
#   -NoUpdate   keep the watcher but leave the code and the installed addon alone
#   -Rollback   put back the task from before the launcher was first installed
#   -Remove     delete the task
# The other parameters are for trying this on a separate task and checkout.
param([switch]$Remove, [switch]$NoUpdate, [switch]$Rollback, [string]$Name = 'ForeverProtLogger refresh',
      [string]$Repo = (Split-Path -Parent $PSScriptRoot),
      # Not under AppData: a program installed as a Windows app package can be given a private copy of that folder.
      [string]$LauncherDir = (Join-Path $env:USERPROFILE 'CharacterExport-files\service'), [int]$WaitSeconds = 120,
      [int]$SteadySeconds = 10)
$ErrorActionPreference = 'Stop'
$previousFile = Join-Path $LauncherDir 'previous-task.xml'
$work = Join-Path $Repo 'inputs\auto'
$pidFile = Join-Path $work 'service.pid'

# Restarts the task and returns whether a new service process came up and stayed. The service writes its number to
# service.pid once it has loaded its modules, and ends the service and watcher the stopped task left.
function Restart-Service {
    Stop-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
    # IgnoreNew drops a start while the old instance is still ending.
    for ($i = 0; $i -lt 30 -and (Get-ScheduledTask -TaskName $Name).State -eq 'Running'; $i++) { Start-Sleep -Seconds 1 }
    $from = (Get-Date).ToUniversalTime()
    Start-ScheduledTask -TaskName $Name
    $end = $from.AddSeconds($WaitSeconds)
    $seen = $null
    while ((Get-Date).ToUniversalTime() -lt $end) {
        Start-Sleep -Seconds 1
        $file = Get-Item -LiteralPath $pidFile -ErrorAction SilentlyContinue
        if (-not $file -or $file.LastWriteTimeUtc -lt $from) { continue }
        $id = Get-Content -LiteralPath $pidFile -ErrorAction SilentlyContinue
        if ($id -notmatch '^\d+$' -or -not (Get-Process -Id $id -ErrorAction SilentlyContinue)) { $seen = $null; continue }
        if ((Get-ScheduledTask -TaskName $Name).State -ne 'Running') { $seen = $null; continue }
        if ($seen -ne $id) { $seen = $id; $since = Get-Date }
        elseif (((Get-Date) - $since).TotalSeconds -ge $SteadySeconds) { return $true }
    }
    return $false
}

$existing = Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
if ($Remove) {
    Stop-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $Name -Confirm:$false
    Write-Output "Removed the scheduled task '$Name'."
    return
}
if (Test-Path -LiteralPath (Join-Path $work 'update-undo.json')) {
    throw 'A code update is under way. Nothing was changed; try again when inputs\auto\last-update.md shows its result.'
}
if ($Rollback) {
    if (-not (Test-Path -LiteralPath $previousFile)) { throw "No earlier task is saved at $previousFile. Nothing was changed." }
    Register-ScheduledTask -TaskName $Name -Xml ([IO.File]::ReadAllText($previousFile)) -Force | Out-Null
    if (-not (Restart-Service)) { throw "The earlier task is back, but its service did not start. See $work\service.log." }
    Write-Output "Put back the earlier task '$Name' and started it."
    return
}

$pythonw = Join-Path $Repo '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonw)) { throw "No virtual environment Python at $pythonw (see tests\README.md)" }
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw 'git is not on PATH; the service needs it to update the checkout.' }

# Copy the launcher's two files into a folder named by their contents, so a new version never overwrites the one a task
# uses, and try it with the service's --help before the task changes.
$sources = @((Join-Path $Repo 'tools\service_launcher.py'), (Join-Path $Repo 'pipeline\service_start.py'))
# .NET's hash, because Windows PowerShell can't load Get-FileHash when PowerShell 7 started it.
$sha = [Security.Cryptography.SHA256]::Create()
$version = ($sources | ForEach-Object {
    [BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($_))).Replace('-', '').Substring(0, 8).ToLower()
}) -join '-'
$folder = Join-Path $LauncherDir $version
$null = New-Item -ItemType Directory -Force -Path $folder
foreach ($source in $sources) { Copy-Item -LiteralPath $source -Destination $folder -Force }
$launcher = Join-Path $folder 'service_launcher.py'
& (Join-Path $Repo '.venv\Scripts\python.exe') -I $launcher $Repo --help | Out-Null
if ($LASTEXITCODE -ne 0) { throw "The launcher can't load the service (exit code $LASTEXITCODE). The task was not changed." }

$arguments = '-I "' + $launcher + '" "' + $Repo + '"'
if ($NoUpdate) { $arguments += ' --no-update' }
$action = New-ScheduledTaskAction -Execute $pythonw -Argument $arguments -WorkingDirectory $Repo
$oldXml = $null
if ($existing) {
    $oldXml = Export-ScheduledTask -TaskName $Name
    if ($oldXml -notmatch 'service_launcher\.py') { [IO.File]::WriteAllText($previousFile, $oldXml, [Text.Encoding]::Unicode) }
}
$started = $false
$problem = 'its service did not start'
try {
    if ($existing) {
        Set-ScheduledTask -TaskName $Name -Action $action | Out-Null
    } else {
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
        # Priority 7 is below normal, so builds yield the CPU to the game. A service that crashes is started again.
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -Priority 7 `
            -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 5) -StartWhenAvailable
        Register-ScheduledTask -TaskName $Name -Action $action -Trigger $trigger -Settings $settings `
            -Description 'Keeps the FPL refresh running and the checkout and addon up to date.' | Out-Null
    }
    $started = Restart-Service
} catch {
    $problem = "$_"
}
if (-not $started) {
    if (-not $existing) { throw "The task '$Name' is not working: $problem. See $work\service.log." }
    Register-ScheduledTask -TaskName $Name -Xml $oldXml -Force | Out-Null
    $back = if (Restart-Service) { 'is running again' } else { 'is registered again but its service did not start' }
    throw "The new task did not work ($problem). The previous task $back. See $work\service.log."
}
Write-Output "Started '$Name' through $launcher."
if (Test-Path -LiteralPath $previousFile) { Write-Output "The task from before the launcher is saved; -Rollback puts it back." }
Write-Output 'Events: inputs\auto\service.log. Tables: inputs\auto\last-refresh.md. Code updates: inputs\auto\last-update.md.'
