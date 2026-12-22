# Registers a Windows scheduled task, for the current user only, that runs the PC service hidden from logon. The service
# keeps pipeline\fpl_refresh.py --watch running, which rebuilds the gear scores, rotation orders and advice after each
# game save (/reload or logout) and installs them for the next /reload. It installs each new commit of this checkout's
# branch as a separate version, tests it there and only then runs it (docs\tools\refresh.md).
#
# pipeline\version_setup.py first makes and tests a version from this checkout's commit while the present service goes on.
# An existing task keeps its triggers, settings and account; only its action changes. If the new service doesn't come up,
# the previous task, settings and record of where the installation may write come back and the task is started. Run this
# again after a change to pipeline\service_launcher.py or version_marks.py, after moving the game to another folder, and
# when no installed version works any more (inputs\auto\service-problem.md).
#   -NoUpdate   keep the watcher but install no new commits
#   -Rollback   put back the task from before the versions were first installed. The checkout's commit must have passed its
#               GitHub checks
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

# Opens a lock file of pipeline\version_marks.py or ownership.py and locks its byte. Throws when a process holds it to the end.
function Lock-File([string]$name, [int]$tries) {
    for ($i = 1; ; $i++) {
        $file = $null
        try {
            $file = [IO.File]::Open((Join-Path $work $name), 'OpenOrCreate', 'ReadWrite', 'ReadWrite, Delete')
            $file.Lock(1024, 1)
            return $file
        } catch {
            if ($file) { $file.Dispose() }
            if ($i -ge $tries) { throw "A process still holds $name ($_)." }
        }
        Start-Sleep -Milliseconds 100
    }
}

# Stops the task and the service and watcher it started, which ending a task leaves running. Returns a sentence about each
# process that could not be ended or asked about, else nothing. A service from before the locks is known only by its number.
function Stop-Refresh {
    if (Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
        # IgnoreNew drops a start while the old instance is still ending.
        for ($i = 0; $i -lt 30 -and (Get-ScheduledTask -TaskName $Name).State -eq 'Running'; $i++) { Start-Sleep -Seconds 1 }
    }
    # A second time for a service that was just starting and had not written its number yet.
    if (Stop-Left) { Stop-Left }
}
function Stop-Left {
    foreach ($left in 'service.pid', 'watcher.pid') {
        $file = Get-Item -LiteralPath (Join-Path $work $left) -ErrorAction SilentlyContinue
        $id = "$(if ($file) { Get-Content -LiteralPath $file.FullName -ErrorAction SilentlyContinue })"
        if ($id -notmatch '^\d+$') { continue }
        $process = $null
        try { $process = Get-Process -Id $id -ErrorAction Stop } catch {
            if ($_.FullyQualifiedErrorId -like 'NoProcessFoundForGivenId*') { continue }
            "Windows does not say whether the process $id from $left still runs ($_)."
            continue
        }
        if ($process.ProcessName -notmatch '^python') { continue }
        # A process that began later only has the ended one's number.
        if ($process.StartTime -and $process.StartTime.ToUniversalTime() -gt $file.LastWriteTimeUtc) { continue }
        if ($env:OS -eq 'Windows_NT') { try { taskkill.exe /PID $id /T /F 2>&1 | Out-Null } catch { } }
        else { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }
        # The process object keeps a handle, so this asks about that process and not about its number.
        if (-not $process.WaitForExit(10000)) { "The process $id from $left could not be ended." }
    }
    foreach ($lock in 'service.lock', 'watcher.lock') {
        try { (Lock-File $lock 100).Dispose() } catch { "$_" }
    }
}

# Makes the checkout the owner of the shared results (pipeline\locations.py): from here on no version starts or publishes.
# What a version was writing is finished first. The launcher takes the PC back when a task starts it later.
function Set-CheckoutOwner {
    $lock = Lock-File 'publish.lock' 300
    try {
        [IO.File]::WriteAllText((Join-Path $work 'versions-stopped'), "The checkout's own service owns the results.`n")
        Remove-Item -LiteralPath (Join-Path $work 'publisher') -Force -ErrorAction SilentlyContinue
    } finally { $lock.Dispose() }
}

# Replaces a small file at once. $null deletes it.
function Set-File([string]$path, [byte[]]$bytes) {
    if ($null -eq $bytes) { Remove-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue; return }
    [IO.File]::WriteAllBytes("$path.part", $bytes)
    if (Test-Path -LiteralPath $path) { [IO.File]::Replace("$path.part", $path, [NullString]::Value) }
    else { [IO.File]::Move("$path.part", $path) }
}

# The settings and the record that version_setup.py wrote for the new service, by the place where a service reads them.
$planned = [ordered]@{
    (Join-Path $work 'installation.json') = (Join-Path $ServiceDir 'next\installation.json')
    (Join-Path $ServiceDir 'settings.json') = (Join-Path $ServiceDir 'next\settings.json')
}
$before = @{}
function Use-Planned {
    foreach ($path in $planned.Keys) {
        $before[$path] = $null
        if (Test-Path -LiteralPath $path) { $before[$path] = [IO.File]::ReadAllBytes($path) }
    }
    foreach ($path in $planned.Keys) { Set-File $path ([IO.File]::ReadAllBytes($planned[$path])) }
}
function Restore-Files { foreach ($path in @($before.Keys)) { Set-File $path $before[$path] } }

# Before a change: when the present service can't be ended, its task goes on and nothing changes, because a second service
# must not run beside it.
function Stop-Present {
    $left = try { Stop-Refresh } catch { "The present service could not be stopped ($_)." }
    if ($left) {
        try { Start-ScheduledTask -TaskName $Name -ErrorAction Stop }
        catch { $left += " $(Restore-Service '')" }
        throw "$left The task '$Name' was not changed."
    }
}

# Starts the task and returns whether its service came up and stayed. $signal is the file in which the service writes its
# process number once it runs: a version's service writes "up" in the service folder after the version is confirmed.
function Start-Refresh([string]$signal) {
    $from = (Get-Date).ToUniversalTime()
    Start-ScheduledTask -TaskName $Name -ErrorAction Stop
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

# Starts the task that is registered now, whatever happened before, and returns a sentence that says whether it runs.
function Restore-Service([string]$xml) {
    # A command that is refused is given again, because a refusal can pass and nothing runs until one is accepted.
    for ($try = 1; $try -le 3; $try++) {
        if ($try -gt 1) { Start-Sleep -Seconds 2 }
        $said = ''
        try {
            if ($xml) {
                if ((Get-Signal $xml) -eq $pidFile) { Set-CheckoutOwner }
                try { Register-ScheduledTask -TaskName $Name -Xml $xml -Force -ErrorAction Stop | Out-Null }
                catch {
                    if ($try -lt 3) { continue }
                    $said = "The previous task could not be registered again ($_). "
                }
                # Not before: a task for the new service, which stays when the installer is ended here, needs its files.
                if (-not $said) { Restore-Files }
            }
            $now = Export-ScheduledTask -TaskName $Name -ErrorAction Stop
            if (Start-Refresh (Get-Signal $now)) {
                return $said + $(if ($said) { 'The task that is registered now is running.' } else { 'The previous task is running again.' })
            }
            break
        } catch { $said += "$_ " }
    }
    return "$($said)NO SERVICE RUNS NOW. The task '$Name' starts again at the next logon."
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
    try { Unregister-ScheduledTask -TaskName $Name -Confirm:$false -ErrorAction Stop }
    catch { throw "The task '$Name' could not be removed ($_). $(Restore-Service '')" }
    Set-CheckoutOwner
    Write-Output "Removed the scheduled task '$Name'."
    return
}
if ($Rollback) {
    if (-not (Test-Path -LiteralPath $previousFile)) { throw "No earlier task is saved at $previousFile. Nothing was changed." }
    $newXml = [IO.File]::ReadAllText($previousFile)
    # The checkout's service must at least load before the versions stop: its code or packages may have changed since.
    if ((Get-Signal $newXml) -eq $pidFile) {
        try { $said = & (Join-Path $Repo '.venv\Scripts\python.exe') (Join-Path $Repo 'pipeline\fpl_service.py') --help 2>&1; $code = $LASTEXITCODE }
        catch { $said = "$_"; $code = 1 }
        if ($code -ne 0) { throw "The checkout's own service can't run: $($said | Select-Object -Last 1). Nothing was changed." }
        # It would publish what the checkout holds now, so that must be a commit that passed its GitHub checks.
        try {
            $said = & (Join-Path $Repo '.venv\Scripts\python.exe') (Join-Path $Repo 'pipeline\version_setup.py') '--home' $Repo '--base' $ServiceDir '--may-return' 2>&1
            $code = $LASTEXITCODE
        } catch { $said = "$_"; $code = 1 }
        if ($code -ne 0) { throw "The checkout can't take the PC back: $($said -join ' ') Nothing was changed." }
    }
    $change = {
        if ((Get-Signal $newXml) -eq $pidFile) { Set-CheckoutOwner }
        Register-ScheduledTask -TaskName $Name -Xml $newXml -Force -ErrorAction Stop
    }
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
        Use-Planned
        if ($existing) { return Set-ScheduledTask -TaskName $Name -Action $action -ErrorAction Stop }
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
} finally {
    $lock.Dispose()
}

# From here on no service runs until a task is started, so every failure ends in Restore-Service. The PC can also go off
# between any two lines. The checkout becomes the owner before its task is registered, and the launcher takes the PC when
# its task starts it (claim in pipeline\service_launcher.py), so the registered task always finds a PC it may serve. The
# planned settings and record were checked with the version that the launcher starts, and name the folders that the
# checkout's service resolves too.
$started = $false
$problem = 'its service did not start'
try {
    & $change | Out-Null
    $started = Start-Refresh $signal
} catch {
    $problem = "$_"
}
if (-not $started) {
    if (-not $existing) { throw "The task '$Name' is not working: $problem. See $work\service.log." }
    # The services of two versions exclude each other by service.lock.
    $left = try { Stop-Refresh } catch { "Its processes could not be stopped ($_)." }
    throw "The new task did not work ($problem). $left $(Restore-Service $oldXml) See $work\service.log."
}
Write-Output $done
if (-not $Rollback -and (Test-Path -LiteralPath $previousFile)) {
    Write-Output 'The task from before the versions is saved; -Rollback puts it back.'
}
Write-Output 'Events: inputs\auto\service.log. Tables: inputs\auto\last-refresh.md. Code updates: inputs\auto\last-update.md.'
