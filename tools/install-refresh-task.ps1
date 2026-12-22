# Registers a Windows scheduled task, for the current user only, that runs the PC service hidden from logon. The service
# keeps pipeline\fpl_refresh.py --watch running, which rebuilds the gear scores, rotation orders and advice after each
# game save (/reload or logout) and installs them for the next /reload. Every minute it also pulls new commits of this
# checkout's branch, runs the fast tests, deploys the addon when the installed copy differs, and rebuilds the tables on
# the new code; the next /reload loads them.
#
# The task runs tools\service_launcher.py from a copy outside the checkout, with pipeline\service_start.py and
# pipeline\checkout_lock.py beside it, so a failed update can't break the files that undo it. Run this again after one of
# them changes. An existing task keeps its triggers, settings and account; only its action changes. If the service
# doesn't start, the previous task comes back and is started.
#   -NoUpdate   keep the watcher but leave the code and the installed addon alone
#   -Rollback   put back the task from before the launcher was first installed
#   -Remove     delete the task
# The other parameters are for trying this on a separate task and checkout.
param([switch]$Remove, [switch]$NoUpdate, [switch]$Rollback, [string]$Name = 'ForeverProtLogger refresh',
      [string]$Repo = (Split-Path -Parent $PSScriptRoot),
      # Not under AppData: a program installed as a Windows app package can be given a private copy of that folder.
      [string]$LauncherDir = (Join-Path $env:USERPROFILE 'CharacterExport-files\service'), [int]$WaitSeconds = 120,
      [int]$SteadySeconds = 10, [int]$LockSeconds = 20)
$ErrorActionPreference = 'Stop'
$previousFile = Join-Path $LauncherDir 'previous-task.xml'
$work = Join-Path $Repo 'inputs\auto'
$pidFile = Join-Path $work 'service.pid'

# Locks byte 0 of both files that pipeline\checkout_lock.py locks. While they are held no code update (update.lock) and no
# table build (refresh.lock) runs or begins. The running service takes them for a few seconds at each check, so this
# waits up to LockSeconds for each. Returns the open files; disposing of them ends the locks.
function Lock-Checkout {
    $null = New-Item -ItemType Directory -Force -Path $work
    $files = @()
    foreach ($name in 'update.lock', 'refresh.lock') {
        $file = [IO.File]::Open((Join-Path $work $name), 'OpenOrCreate', 'ReadWrite', 'ReadWrite, Delete')
        $files += $file
        for ($i = 0; ; $i++) {
            try { $file.Lock(0, 1); break } catch {
                if ($i -ge $LockSeconds) {
                    $files | ForEach-Object { $_.Dispose() }
                    throw 'A table build or a code update is running in this checkout. Nothing was changed; try again later.'
                }
            }
            Start-Sleep -Seconds 1
        }
    }
    return $files
}

# Stops the task and the service and watcher it started, which ending a task leaves running.
function Stop-Refresh {
    if (Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
        # IgnoreNew drops a start while the old instance is still ending.
        for ($i = 0; $i -lt 30 -and (Get-ScheduledTask -TaskName $Name).State -eq 'Running'; $i++) { Start-Sleep -Seconds 1 }
    }
    foreach ($left in 'service.pid', 'watcher.pid') {
        $id = "$(Get-Content -LiteralPath (Join-Path $work $left) -ErrorAction SilentlyContinue)"     # "" with no file
        if ($id -notmatch '^\d+$') { continue }
        $process = Get-Process -Id $id -ErrorAction SilentlyContinue
        if (-not $process -or $process.ProcessName -notmatch '^python') { continue }
        if ($env:OS -eq 'Windows_NT') { taskkill.exe /PID $id /T /F | Out-Null } else { Stop-Process -Id $id -Force }
    }
}

# Starts the task and returns whether a new service process came up and stayed. The service writes its number to
# service.pid once it has loaded its modules.
function Start-Refresh {
    $from = (Get-Date).ToUniversalTime()
    Start-ScheduledTask -TaskName $Name
    $end = $from.AddSeconds($WaitSeconds)
    $seen = $null
    while ((Get-Date).ToUniversalTime() -lt $end) {
        Start-Sleep -Seconds 1
        $file = Get-Item -LiteralPath $pidFile -ErrorAction SilentlyContinue
        if (-not $file -or $file.LastWriteTimeUtc -lt $from) { continue }
        $id = "$(Get-Content -LiteralPath $pidFile -ErrorAction SilentlyContinue)"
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
# Held until the old service has ended, so no update runs while the launcher is copied or is cut short by the change.
$locks = Lock-Checkout
try {
    if (Test-Path -LiteralPath (Join-Path $work 'update-undo.json')) {
        throw 'A code update is under way. Nothing was changed; try again when inputs\auto\last-update.md shows its result.'
    }
    if ($Rollback) {
        if (-not (Test-Path -LiteralPath $previousFile)) { throw "No earlier task is saved at $previousFile. Nothing was changed." }
        $change = { Register-ScheduledTask -TaskName $Name -Xml ([IO.File]::ReadAllText($previousFile)) -Force }
        $done = "Put back the earlier task '$Name' and started it."
    } else {
        $pythonw = Join-Path $Repo '.venv\Scripts\pythonw.exe'
        if (-not (Test-Path -LiteralPath $pythonw)) { throw "No virtual environment Python at $pythonw (see tests\README.md)" }
        if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw 'git is not on PATH; the service needs it to update the checkout.' }

        # Copy the launcher's files into a folder named by their contents, so a new version never overwrites the one a
        # task uses, and try it with the service's --help before the task changes.
        $sources = 'tools\service_launcher.py', 'pipeline\service_start.py', 'pipeline\checkout_lock.py' |
            ForEach-Object { Join-Path $Repo $_ }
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
        $change = {
            if ($existing) { return Set-ScheduledTask -TaskName $Name -Action $action }
            $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
            # Priority 7 is below normal, so builds yield the CPU to the game. A service that crashes is started again.
            $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
                -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -Priority 7 `
                -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 5) -StartWhenAvailable
            Register-ScheduledTask -TaskName $Name -Action $action -Trigger $trigger -Settings $settings `
                -Description 'Keeps the FPL refresh running and the checkout and addon up to date.'
        }
        $done = "Started '$Name' through $launcher."
    }
    $oldXml = if ($existing) { Export-ScheduledTask -TaskName $Name } else { $null }
    if ($oldXml -and -not $Rollback -and $oldXml -notmatch 'service_launcher\.py') {
        [IO.File]::WriteAllText($previousFile, $oldXml, [Text.Encoding]::Unicode)
    }
    Stop-Refresh
} finally {
    $locks | ForEach-Object { $_.Dispose() }
}

$started = $false
$problem = 'its service did not start'
try {
    & $change | Out-Null
    $started = Start-Refresh
} catch {
    $problem = "$_"
}
if (-not $started) {
    if (-not $existing) { throw "The task '$Name' is not working: $problem. See $work\service.log." }
    Stop-Refresh
    Register-ScheduledTask -TaskName $Name -Xml $oldXml -Force | Out-Null
    $back = if (Start-Refresh) { 'is running again' } else { 'is registered again but its service did not start' }
    throw "The new task did not work ($problem). The previous task $back. See $work\service.log."
}
Write-Output $done
if (-not $Rollback -and (Test-Path -LiteralPath $previousFile)) {
    Write-Output 'The task from before the launcher is saved; -Rollback puts it back.'
}
Write-Output 'Events: inputs\auto\service.log. Tables: inputs\auto\last-refresh.md. Code updates: inputs\auto\last-update.md.'
