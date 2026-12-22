# Registers a Windows scheduled task, for the current user only, that runs the PC service hidden from logon. The service
# keeps pipeline\fpl_refresh.py --watch running, which rebuilds the gear scores, rotation orders and advice after each
# game save (/reload or logout) and installs them for the next /reload. It installs each new commit of this checkout's
# branch as a separate version, tests it there and only then runs it (docs\tools\refresh.md).
#
# pipeline\version_setup.py first makes and tests a version from this checkout's commit while the present service goes on.
# An existing task keeps its triggers, settings and account; only its action changes. If the new service doesn't come up,
# the previous task comes back and is started. Run this again after a change to pipeline\service_launcher.py or version_marks.py.
#   -NoUpdate   keep the watcher but install no new commits
#   -Rollback   put back the task from before the versions were first installed
#   -Remove     delete the task
# A trial needs its own -Name, -Repo and -ServiceDir, and -Within: the folder that the checkout, the service folder and
# the game folder in the checkout's config\local.yaml must all lie in. Nothing of a trial can then write elsewhere.
param([switch]$Remove, [switch]$NoUpdate, [switch]$Rollback, [string]$Name = 'ForeverProtLogger refresh',
      [string]$Repo = (Split-Path -Parent $PSScriptRoot),
      # Not under AppData: a program installed as a Windows app package can be given a private copy of that folder.
      [string]$ServiceDir = (Join-Path $env:USERPROFILE 'CharacterExport-files\service'), [int]$WaitSeconds = 700,
      [string]$Within,
      [int]$SteadySeconds = 10, [int]$LockSeconds = 20)
$ErrorActionPreference = 'Stop'
function Get-Full([string]$path) { [IO.Path]::GetFullPath($path).TrimEnd('\', '/') }
$liveDir = if ($env:USERPROFILE) { Join-Path $env:USERPROFILE 'CharacterExport-files\service' } else { '' }
$liveName = 'ForeverProtLogger refresh'
$isLive = $liveDir -and (Get-Full $ServiceDir) -eq (Get-Full $liveDir)
if ($isLive -ne ($Name -eq $liveName) -or $isLive -eq [bool]$Within) {
    throw 'A trial needs its own -Name and -ServiceDir, and -Within. The real installation takes none of them. Nothing was changed.'
}
if ($Within) {
    $slash = [IO.Path]::DirectorySeparatorChar
    foreach ($path in $Repo, $ServiceDir) {
        if (-not ((Get-Full $path) + $slash).StartsWith((Get-Full $Within) + $slash, [StringComparison]::OrdinalIgnoreCase)) {
            throw "$path is outside $Within. Nothing was changed."
        }
    }
}
$previousFile = Join-Path $ServiceDir 'previous-task.xml'
$work = Join-Path $Repo 'inputs\auto'
$pidFile = Join-Path $work 'service.pid'

# Locks byte 0 of the file that pipeline\checkout_lock.py locks, so no table build runs or begins while the service
# changes. The running service takes it for a few seconds at each check. Disposing of the returned file ends the lock.
function Lock-Checkout {
    $null = New-Item -ItemType Directory -Force -Path $work
    $file = [IO.File]::Open((Join-Path $work 'refresh.lock'), 'OpenOrCreate', 'ReadWrite', 'ReadWrite, Delete')
    for ($i = 0; ; $i++) {
        try { $file.Lock(0, 1); return $file } catch {
            if ($i -ge $LockSeconds) {
                $file.Dispose()
                throw 'A table build or a code update is running. The task was not changed; try again later.'
            }
        }
        Start-Sleep -Seconds 1
    }
}

# Stops the task and the service and watcher it started, which ending a task leaves running. Returns a sentence about a
# process that could not be ended, else nothing.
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
        if ($env:OS -eq 'Windows_NT') { try { taskkill.exe /PID $id /T /F 2>&1 | Out-Null } catch { } }
        else { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }
        for ($i = 0; $i -lt 20 -and (Get-Process -Id $id -ErrorAction SilentlyContinue); $i++) { Start-Sleep -Milliseconds 500 }
        if (Get-Process -Id $id -ErrorAction SilentlyContinue) { "The process $id from $left could not be ended." }
    }
}

# Before a change: when the present service can't be ended, its task goes on and nothing changes, because a second service
# must not run beside it.
function Stop-Present {
    $left = Stop-Refresh
    if ($left) {
        Start-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
        throw "$left The task '$Name' was not changed."
    }
}

# Starts the task and returns whether its service came up and stayed. $signal is the file in which the service writes its
# process number once it runs: a version's service writes "up" in the service folder after the version is confirmed.
function Start-Refresh([string]$signal) {
    $from = (Get-Date).ToUniversalTime()
    Start-ScheduledTask -TaskName $Name
    $end = $from.AddSeconds($WaitSeconds)
    $seen = $null
    while ((Get-Date).ToUniversalTime() -lt $end) {
        Start-Sleep -Seconds 1
        $file = Get-Item -LiteralPath $signal -ErrorAction SilentlyContinue
        if (-not $file -or $file.LastWriteTimeUtc -lt $from) { continue }
        $id = "$(Get-Content -LiteralPath $signal -ErrorAction SilentlyContinue)"
        if ($id -notmatch '^\d+$' -or -not (Get-Process -Id $id -ErrorAction SilentlyContinue)) { $seen = $null; continue }
        if ((Get-ScheduledTask -TaskName $Name).State -ne 'Running') { $seen = $null; continue }
        if ($seen -ne $id) { $seen = $id; $since = Get-Date }
        elseif (((Get-Date) - $since).TotalSeconds -ge $SteadySeconds) { return $true }
    }
    return $false
}

function Get-Signal([string]$xml) {
    if ($xml -match 'service_launcher\.py') { return (Join-Path $ServiceDir 'up') }
    return $pidFile
}

# A checkout's own code may always publish. While the file versions-stopped is there, no version may publish or start
# (pipeline\locations.py), also one whose process could not be ended. Callers hold the lock when they can, so that no
# version takes over meanwhile; when a build holds it, the version stops at its next check of the file.
$stoppedFile = Join-Path $work 'versions-stopped'
function Stop-Versions {
    [IO.File]::WriteAllText($stoppedFile, 'tools/install-refresh-task.ps1 removes this file when the task runs the versions.')
    Remove-Item -LiteralPath (Join-Path $work 'publisher') -Force -ErrorAction SilentlyContinue
}

$existing = Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
# Run from another checkout, the script would move the task to that one's data.
if ($existing) {
    $served = if ((Export-ScheduledTask -TaskName $Name) -match 'service_launcher\.py') {
        (Get-Content -Raw -LiteralPath (Join-Path $ServiceDir 'settings.json') | ConvertFrom-Json).home
    } else {
        "$(@((Get-ScheduledTask -TaskName $Name).Actions)[0].Arguments)" -replace '^.*?"?([^"]*)[\\/]pipeline[\\/]fpl_\w+\.py.*$', '$1'
    }
    if (-not $served -or (Get-Full $served) -ne (Get-Full $Repo)) {
        throw "The task '$Name' serves $served, not $Repo. Nothing was changed."
    }
}
if ($Remove) {
    Stop-Present
    Unregister-ScheduledTask -TaskName $Name -Confirm:$false
    Stop-Versions
    Write-Output "Removed the scheduled task '$Name'."
    return
}
if ($Rollback) {
    if (-not (Test-Path -LiteralPath $previousFile)) { throw "No earlier task is saved at $previousFile. Nothing was changed." }
    $newXml = [IO.File]::ReadAllText($previousFile)
    $change = { Register-ScheduledTask -TaskName $Name -Xml $newXml -Force }
    $signal = Get-Signal $newXml
    $done = "Put back the earlier task '$Name' and started it."
} else {
    $python = Join-Path $Repo '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) { throw "No virtual environment Python at $python (see tests\README.md)" }
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw 'git is not on PATH; the service needs it.' }
    $setup = @((Join-Path $Repo 'pipeline\version_setup.py'), '--home', $Repo, '--base', $ServiceDir)
    if ($NoUpdate) { $setup += '--no-update' }
    if ($Within) { $setup += '--within', $Within }
    $said = @(& $python @setup)
    if ($LASTEXITCODE -ne 0) { throw 'No version could be prepared. The task was not changed.' }
    $ready = $said[-1] | ConvertFrom-Json
    $said | Select-Object -SkipLast 1
    $action = New-ScheduledTaskAction -Execute $ready.python -Argument ('-E -s "' + $ready.launcher + '" "' + $ServiceDir + '"') `
        -WorkingDirectory $ServiceDir
    $change = {
        if ($existing) { return Set-ScheduledTask -TaskName $Name -Action $action }
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
        # Priority 7 is below normal, so builds yield the CPU to the game. A service that crashes is started again.
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -Priority 7 `
            -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 5) -StartWhenAvailable
        Register-ScheduledTask -TaskName $Name -Action $action -Trigger $trigger -Settings $settings `
            -Description 'Keeps the FPL refresh running and the installed version and addon up to date.'
    }
    $signal = Join-Path $ServiceDir 'up'
    $done = "Started '$Name' with version $($ready.version)."
}
# Held until the old service has ended, so no build is cut short by the change.
$lock = Lock-Checkout
try {
    $state = Get-Content -Raw -LiteralPath (Join-Path $work 'update-state.json') -ErrorAction SilentlyContinue
    if (-not $Rollback -and $state -match '"move_back_to"') {
        throw 'The present service could not undo a failed update. The task was not changed; see inputs\auto\last-update.md.'
    }
    $oldXml = if ($existing) { Export-ScheduledTask -TaskName $Name } else { $null }
    if ($oldXml -and -not $Rollback -and $oldXml -notmatch 'service_launcher\.py') {
        [IO.File]::WriteAllText($previousFile, $oldXml, [Text.Encoding]::Unicode)
    }
    Stop-Present
    # The PC can go off between any two of these lines, and the task that is registered then must be able to run: the
    # versions are stopped only after their task was replaced, and allowed before it is registered.
    if ($Rollback) { & $change | Out-Null; Stop-Versions } else { Remove-Item -LiteralPath $stoppedFile -Force -ErrorAction SilentlyContinue }
} finally {
    $lock.Dispose()
}

$started = $false
$problem = 'its service did not start'
try {
    if (-not $Rollback) { & $change | Out-Null }
    $started = Start-Refresh $signal
} catch {
    $problem = "$_"
}
if (-not $started) {
    if (-not $existing) { throw "The task '$Name' is not working: $problem. See $work\service.log." }
    # Whatever is left of the failed service, the previous task comes back. The services of two versions exclude each
    # other by service.lock.
    $left = Stop-Refresh
    $versions = "$oldXml" -match 'service_launcher\.py'
    if ($versions) { Remove-Item -LiteralPath $stoppedFile -Force -ErrorAction SilentlyContinue }
    Register-ScheduledTask -TaskName $Name -Xml $oldXml -Force | Out-Null
    if (-not $versions) {
        $lock = try { Lock-Checkout } catch { $null }
        try { Stop-Versions } finally { if ($lock) { $lock.Dispose() } }
    }
    $back = if (Start-Refresh (Get-Signal $oldXml)) { 'is running again' } else { 'is registered again but its service did not start' }
    throw "The new task did not work ($problem). $left The previous task $back. See $work\service.log."
}
Write-Output $done
if (-not $Rollback -and (Test-Path -LiteralPath $previousFile)) {
    Write-Output 'The task from before the versions is saved; -Rollback puts it back.'
}
Write-Output 'Events: inputs\auto\service.log. Tables: inputs\auto\last-refresh.md. Code updates: inputs\auto\last-update.md.'
