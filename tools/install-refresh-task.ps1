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
# The commands for scheduled tasks lie in a module, which doesn't see the line above and goes on after a refusal.
$PSDefaultParameterValues = @{ '*-ScheduledTask*:ErrorAction' = 'Stop' }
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
$noService = 'NO SERVICE RUNS NOW. A registered task starts again at the next logon.'
$previousFile = Join-Path $ServiceDir 'previous-task.xml'
$work = Join-Path $Repo 'inputs\auto'
$pidFile = Join-Path $work 'service.pid'

# The task and the text of a file, or nothing when there is none. Both throw when Windows doesn't say: that is no answer. Its
# error about a file that it doesn't find has the same category as the answer that there is no such task.
function Get-Task {
    try { Get-ScheduledTask -TaskName $Name } catch {
        if ($_.FullyQualifiedErrorId -notlike 'CmdletizationQuery_NotFound*') {
            throw "Windows does not say whether the task '$Name' exists ($_)."
        }
    }
}
function Read-Text([string]$path) {
    try { [IO.File]::ReadAllText($path) } catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] { }
}
function Test-Launcher([string]$xml) { $xml -match 'service_launcher\.py' }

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
function Lock-File([string]$lock, [int]$tries) {
    for ($i = 1; ; $i++) {
        $file = $null
        try {
            $file = [IO.File]::Open((Join-Path $work $lock), 'OpenOrCreate', 'ReadWrite', 'ReadWrite, Delete')
            $file.Lock(1024, 1)
            return $file
        } catch {
            if ($file) { $file.Dispose() }
            if ($i -ge $tries) { throw "A process still holds $lock ($_)." }
        }
        Start-Sleep -Milliseconds 100
    }
}

# Stops the task and the service and watcher it started, which ending a task leaves running. Returns a sentence about each
# process that could not be ended or asked about, else nothing. A service from before the locks is known only by its number.
function Stop-Refresh {
    if (Get-Task) {
        Stop-ScheduledTask -TaskName $Name
        for ($i = 0; ; $i++) {
            $state = try { "$((Get-ScheduledTask -TaskName $Name).State)" } catch { "Running, or does not say ($_)" }
            if ($state -notlike 'Running*') { break }
            if ($i -ge $LockSeconds) { "Windows still lists the task '$Name' as $($state.ToLower())."; break }
            Start-Sleep -Seconds 1
        }
    }
    # A second time for a service that was just starting and had not written its number yet.
    if (Stop-Left) { Stop-Left }
}
function Stop-Left {
    foreach ($left in 'service.pid', 'watcher.pid') {
        $file = Join-Path $work $left
        $id = "$(Read-Text $file)".Trim()
        if ($id -notmatch '^\d+$') { continue }
        $process = $null
        try { $process = Get-Process -Id $id -ErrorAction Stop } catch {
            if ($_.FullyQualifiedErrorId -like 'NoProcessFoundForGivenId*') { continue }
            "Windows does not say whether the process $id from $left still runs ($_)."
            continue
        }
        if ($process.ProcessName -notmatch '^python') { continue }
        # With its handle open the process keeps its number and its start time when it ends by itself meanwhile. Windows can
        # refuse the handle, so the time is read once.
        $null = $process.Handle
        $began = $process.StartTime
        # A process that began later only has the ended one's number.
        if ($began -and $began.ToUniversalTime() -gt [IO.File]::GetLastWriteTimeUtc($file)) { continue }
        if ($env:OS -eq 'Windows_NT') { try { taskkill.exe /PID $id /T /F 2>&1 | Out-Null } catch { } }
        else { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }
        if (-not $process.WaitForExit(10000)) { "The process $id from $left could not be ended." }
    }
    foreach ($lock in 'service.lock', 'watcher.lock') {
        try { (Lock-File $lock 100).Dispose() } catch { "$_" }
    }
}

# Replaces a small file at once, after its data are on the disk. $null deletes it.
function Set-File([string]$path, [byte[]]$bytes) {
    if ($null -eq $bytes) { [IO.File]::Delete($path); return }
    $out = [IO.File]::Create("$path.part")
    try { $out.Write($bytes, 0, $bytes.Length); $out.Flush($true) } finally { $out.Dispose() }
    if (Test-Path -LiteralPath $path) { [IO.File]::Replace("$path.part", $path, [NullString]::Value) }
    else { [IO.File]::Move("$path.part", $path) }
}

# Makes the checkout the owner of the shared results (pipeline\locations.py): from here on no version starts or publishes.
# What a version was writing is finished first. A launcher takes the PC back only when the file still says what it said as
# that launcher began (claim in pipeline\service_launcher.py). So this comes twice around the change that ends the launcher's
# task: before it, so that the task registered at any moment finds a PC it may serve, and after it, when no task can start
# a launcher that knows the new number.
function Set-CheckoutOwner {
    $lock = Lock-File 'publish.lock' 300
    try { Set-File (Join-Path $work 'versions-stopped') ([Text.Encoding]::ASCII.GetBytes("$([guid]::NewGuid())")) }
    finally { $lock.Dispose() }
}
function Register-Saved([string]$xml) {
    $own = -not (Test-Launcher $xml)
    if ($own) { Set-CheckoutOwner }
    $null = Register-ScheduledTask -TaskName $Name -Xml $xml -Force
    if ($own) { Set-CheckoutOwner }
}

# The settings and the record that version_setup.py wrote for the new service, by the place where a service reads them.
$planned = [ordered]@{
    (Join-Path $work 'installation.json') = (Join-Path $ServiceDir 'next\installation.json')
    (Join-Path $ServiceDir 'settings.json') = (Join-Path $ServiceDir 'next\settings.json')
}
$before = @{}       # what a file held, or $null when there was none. A file that could not be read is not in it.
function Use-Planned {
    foreach ($path in $planned.Keys) {
        $bytes = $null
        try { $bytes = [IO.File]::ReadAllBytes($path) } catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] { }
        $before[$path] = $bytes
    }
    foreach ($path in $planned.Keys) { Set-File $path ([IO.File]::ReadAllBytes($planned[$path])) }
}
function Restore-Files { foreach ($path in @($before.Keys)) { Set-File $path $before[$path] } }

# Before a change: when the present service can't be ended, its task goes on and nothing changes, because a second service
# must not run beside it.
function Stop-Present {
    $left = try { Stop-Refresh } catch { "The present service could not be stopped ($_)." }
    if ($left) {
        $stays = try { Invoke-Again { Start-Refresh '' $LockSeconds } } catch { $false }
        throw "$left The task '$Name' was not changed.$(if (-not $stays) { " $noService" })"
    }
}

# Starts the task and returns whether its service came up and stayed for $steady seconds. $signal is the file in which the
# service writes its process number once it runs: a version's service writes "up" in the service folder after the version is
# confirmed. Without $signal it is enough that Windows lists the task as running. Windows drops a start while the program
# that it stopped is still ending (IgnoreNew), so a task that isn't running is started again.
function Start-Refresh([string]$signal, [int]$steady = $SteadySeconds) {
    $from = (Get-Date).ToUniversalTime()
    Start-ScheduledTask -TaskName $Name
    $asked = $from
    $end = $from.AddSeconds($WaitSeconds)
    $seen = $null
    while (($now = (Get-Date).ToUniversalTime()) -lt $end) {
        Start-Sleep -Seconds 1
        $id = $null
        try {
            if ((Get-ScheduledTask -TaskName $Name).State -eq 'Running') {
                $id = if ($signal) { "$(Read-Text $signal)".Trim() } else { 'listed' }
                if ($signal -and ($id -notmatch '^\d+$' -or [IO.File]::GetLastWriteTimeUtc($signal) -lt $from -or
                        -not (Get-Process -Id $id -ErrorAction Stop))) { $id = $null }
            } elseif (($now - $asked).TotalSeconds -ge 5) {
                $asked = $now
                Start-ScheduledTask -TaskName $Name
            }
        } catch { $id = $null }         # not there, or Windows doesn't say: it is asked again
        if (-not $id -or $seen -ne $id) { $seen = $id; $since = $now }
        elseif (($now - $since).TotalSeconds -ge $steady) { return $true }
    }
    return $false
}

function Get-Signal([string]$xml) {
    if (Test-Launcher $xml) { return (Join-Path $ServiceDir 'up') }
    return $pidFile
}

# Gives a refused command again, because a refusal can pass and no service runs until one is accepted.
function Invoke-Again([scriptblock]$command) {
    for ($try = 1; ; $try++) {
        try { return & $command } catch { if ($try -ge 3) { throw } }
        Start-Sleep -Seconds 2
    }
}

# Registers the task in $xml again and starts it, whatever happened before. Without $xml it starts the task that is
# registered. Returns a sentence that says whether a service runs.
function Restore-Service([string]$xml) {
    $said = ''
    if ($xml) {
        try { Invoke-Again { Register-Saved $xml } } catch { $said = "The previous task could not be registered again ($_). " }
    }
    try {
        $now = Invoke-Again { Export-ScheduledTask -TaskName $Name }
        # Only now: a task for the new service, which stays when the installer is ended before this, needs the new files.
        if ((Test-Launcher $xml) -or -not (Test-Launcher $now)) {
            try { Restore-Files } catch { $said += "The earlier settings could not be put back ($_). " }
        }
        if (Invoke-Again { Start-Refresh (Get-Signal $now) }) {
            return $said + $(if ($said) { 'The task that is registered now is running.' } else { 'The previous task is running again.' })
        }
    } catch { $said += "$_ " }
    return "$said$noService"
}

$existing = Get-Task
# Run from another checkout, the script would move the task to that one's data.
if ($existing) {
    if (Test-Launcher (Export-ScheduledTask -TaskName $Name)) {
        $text = Read-Text (Join-Path $ServiceDir 'settings.json')
        $served = try { ($text | ConvertFrom-Json).home } catch { }
        # Missing or damaged settings name no checkout. This script repairs them (version_setup.py asks the versions first).
        if ($served -isnot [string] -or -not $served) { $served = $Repo }
    } else {
        $served = "$(@($existing.Actions)[0].Arguments)" -replace '^.*?"?([^"]*)[\\/]pipeline[\\/]fpl_\w+\.py.*$', '$1'
    }
    if (-not $served -or (Get-Full $served) -ne (Get-Full $Repo)) {
        throw "The task '$Name' serves $served, not $Repo. Nothing was changed."
    }
}
if ($Remove) {
    Stop-Present
    try {
        Set-CheckoutOwner
        if (Get-Task) { Unregister-ScheduledTask -TaskName $Name -Confirm:$false }
        Set-CheckoutOwner
    } catch { throw "The task '$Name' could not be removed ($_). $(Restore-Service '')" }
    Write-Output "Removed the scheduled task '$Name'."
    return
}
if ($Rollback) {
    $newXml = Read-Text $previousFile
    if (-not $newXml) { throw "No earlier task is saved at $previousFile. Nothing was changed." }
    # The checkout's service must at least load before the versions stop: its code or packages may have changed since.
    try { $said = & (Join-Path $Repo '.venv\Scripts\python.exe') (Join-Path $Repo 'pipeline\fpl_service.py') --help 2>&1; $code = $LASTEXITCODE }
    catch { $said = "$_"; $code = 1 }
    if ($code -ne 0) { throw "The checkout's own service can't run: $($said | Select-Object -Last 1). Nothing was changed." }
    # It would publish what the checkout holds now, so that must be a commit that passed its GitHub checks.
    try {
        $said = & (Join-Path $Repo '.venv\Scripts\python.exe') (Join-Path $Repo 'pipeline\version_setup.py') '--home' $Repo '--base' $ServiceDir '--may-return' 2>&1
        $code = $LASTEXITCODE
    } catch { $said = "$_"; $code = 1 }
    if ($code -ne 0) { throw "The checkout can't take the PC back: $($said -join ' ') Nothing was changed." }
    $change = { Register-Saved $newXml }
    $signal = $pidFile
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
    # The launcher checks this exact action before clearing a rollback. Use the same paths it resolves.
    $action = New-ScheduledTaskAction -Execute $ready.python -Argument ('-E -s "' + $ready.launcher + '" "' + $ready.base + '" "' + $Name + '"') `
        -WorkingDirectory $ready.base
    $change = {
        Use-Planned
        if ($existing) { return Set-ScheduledTask -TaskName $Name -Action $action }
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
        # Priority 7 is below normal, so builds yield the CPU to the game. The restarts are for a start that fails: a program
        # that ended was not started again (Windows Server 2025, 22 December 2026), so the launcher goes on by itself.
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
    if (-not $Rollback -and ((Test-Path -LiteralPath (Join-Path $work 'checkout-before') -ErrorAction Stop) -or
            (Read-Text (Join-Path $work 'update-state.json')) -match '"move_back_to"')) {
        throw 'The present service could not undo a failed update. The task was not changed; see inputs\auto\last-update.md.'
    }
    $oldXml = if ($existing) { Export-ScheduledTask -TaskName $Name } else { $null }
    if ($oldXml -and -not $Rollback -and -not (Test-Launcher $oldXml)) {
        $unicode = [Text.Encoding]::Unicode
        Set-File $previousFile ($unicode.GetPreamble() + $unicode.GetBytes($oldXml))
    }
    Stop-Present
} finally {
    $lock.Dispose()
}

# From here on no service runs until a task is started, so every failure ends in Restore-Service. The PC can also go off
# between any two lines: the task that is registered then starts at the next logon and finds a PC it may serve. The planned
# settings and record were checked with the version that the launcher starts, and name the folders that the checkout's
# service resolves too.
$started = $false
$problem = 'its service did not start'
try {
    & $change | Out-Null
    $started = Start-Refresh $signal
} catch {
    $problem = "$_"
}
if (-not $started) {
    if (-not $existing) {
        $left = try { if (Get-Task) { 'The task stays and goes on trying.' } else { Restore-Files; 'There is no task.' } } catch { "$_" }
        throw "The task '$Name' is not working: $problem. $left See $work\service.log."
    }
    # The services of two versions exclude each other by service.lock.
    $left = try { Stop-Refresh } catch { "Its processes could not be stopped ($_)." }
    throw "The new task did not work ($problem). $left $(Restore-Service $oldXml) See $work\service.log."
}
Write-Output $done
if (-not $Rollback -and (Test-Path -LiteralPath $previousFile)) {
    Write-Output 'The task from before the versions is saved; -Rollback puts it back.'
}
Write-Output 'Events: inputs\auto\service.log. Tables: inputs\auto\last-refresh.md. Code updates: inputs\auto\last-update.md.'
