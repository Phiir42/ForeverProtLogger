# Run from anywhere with powershell -File tools\deploy.ps1, then reload the game UI.
param(
    [string]$Destination,
    [string]$ScoreData,
    [string]$RotationData,
    [string]$AdviceData,
    [string]$RunReviewData,
    # The folder with the generated tables: an installed version of the code keeps them elsewhere (pipeline\locations.py).
    [string]$Inputs
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot

# Whether the file exists. Test-Path also says no when Windows fails to answer; this throws then, because that must not
# decide who may write or which tables are installed.
function Test-There([string]$path) {
    $full = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($path)
    try { $null = [IO.File]::GetAttributes($full); return $true }
    catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] { return $false }
}
# The rules of pipeline\destinations.py, by the written paths: an installed version writes only where its installation
# was set up to write, and no other code writes into the game of the PC's real installation.
function Read-Json([string]$path) {
    if (-not (Test-There $path)) { return }
    $data = Get-Content -Raw -Encoding UTF8 -LiteralPath $path | ConvertFrom-Json
    if (-not $data) { throw "$path is empty." }
    $data
}
function Get-Full([string]$path) { [IO.Path]::GetFullPath($path).TrimEnd('\', '/') }
function Test-Inside([string]$path, [string]$folder) {
    $slash = [IO.Path]::DirectorySeparatorChar
    return ((Get-Full $path) + $slash).StartsWith((Get-Full $folder) + $slash, [StringComparison]::OrdinalIgnoreCase)
}
$homeFile = Join-Path $repo '.data-home'
$dataHome = $repo
if (Test-There $homeFile) {
    if (-not $Destination) { throw 'An installed version needs -Destination.' }
    $dataHome = [IO.File]::ReadAllText($homeFile).Trim()
} elseif (-not $Destination) {
    $Destination = 'C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns\ForeverProtLogger'
}
$record = Read-Json (Join-Path $dataHome 'inputs/auto/installation.json')
if (($record -or $dataHome -ne $repo) -and -not $record.addon -and -not $record.within) {
    throw "No record of where the installation in $dataHome may write."
}
if ($record) {
    if ($record.PSObject.Properties.Name -notcontains 'within') { throw 'Missing trial folder limits.' }
    if ($null -ne $record.within) {
        if ($record.within -isnot [array] -or $record.within.Count -eq 0) { throw 'Invalid trial folder list.' }
        foreach ($folder in $record.within) {
            if ($folder -isnot [string] -or -not [IO.Path]::IsPathRooted($folder) -or
                (Get-Full $folder) -eq (Get-Full ([IO.Path]::GetPathRoot($folder)))) {
                throw 'Invalid trial folder.'
            }
        }
        # A path under the test folder can still enter the real game through a junction.
        $parent = [IO.DirectoryInfo]::new([IO.Path]::GetFullPath($Destination))
        while ($parent) {
            if ((Test-There $parent.FullName) -and
                ([IO.File]::GetAttributes($parent.FullName) -band [IO.FileAttributes]::ReparsePoint)) {
                throw 'A trial folder cannot lead through a link.'
            }
            $parent = $parent.Parent
        }
    }
    if ($record.addon -and (Get-Full $record.addon) -ne (Get-Full $Destination)) {
        throw "This installation was set up for $($record.addon), not $Destination."
    }
    if ($record.within -and -not @($record.within | Where-Object { Test-Inside $Destination $_ })) {
        throw "$Destination is outside this trial installation."
    }
}
$live = if ($env:USERPROFILE) { Read-Json (Join-Path $env:USERPROFILE 'CharacterExport-files/service/settings.json') }
if ($live -and (Get-Full $live.home) -ne (Get-Full $dataHome)) {
    $liveRecord = Read-Json (Join-Path $live.home 'inputs/auto/installation.json')
    if (-not $liveRecord.addon) { throw "The PC's real installation has no record of its addon folder." }
    $game = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $liveRecord.addon))
    if (Test-Inside $Destination $game) { throw "$Destination belongs to the PC's real installation in $($live.home)." }
}
# The rule of pipeline\ownership.py: hold publish.lock and check who may publish while the installed files are replaced.
# The service that started this script can be gone by then, and another version can have taken over. Only a folder that
# belongs to an installation has an owner.
$owned = $record -or $dataHome -ne $repo -or ($live -and (Get-Full $live.home) -eq (Get-Full $dataHome))
function Lock-Results {
    $file = [IO.File]::Open((Join-Path $dataHome 'inputs/auto/publish.lock'), 'OpenOrCreate', 'ReadWrite', 'ReadWrite, Delete')
    for ($i = 0; ; $i++) {
        try { $file.Lock(1024, 1); break } catch {
            if ($i -ge 300) { $file.Dispose(); throw 'Another process has been publishing for 30 s. Nothing was copied.' }
        }
        Start-Sleep -Milliseconds 100
    }
    $text = [Text.Encoding]::ASCII.GetBytes("$PID".PadRight(20))
    $file.Write($text, 0, $text.Length)
    $file.Flush()
    return $file
}
function Test-Owner {
    $auto = Join-Path $dataHome 'inputs/auto'
    $stopped = Test-There (Join-Path $auto 'versions-stopped')
    $named = Join-Path $auto 'publisher'
    if ($dataHome -eq $repo) { return $stopped -or -not (Test-There $named) }
    if ($stopped -or -not (Test-There $named)) { return $false }
    return [IO.File]::ReadAllText($named).Trim() -eq (Split-Path -Leaf (Split-Path -Parent $repo))
}

if (-not $Inputs) { $Inputs = Join-Path $repo 'inputs' }
if ($PSBoundParameters.ContainsKey('ScoreData')) {
    if (-not (Test-Path -LiteralPath $ScoreData -PathType Leaf)) { throw "Score file does not exist: $ScoreData" }
} else {
    $ScoreData = Join-Path $Inputs 'ItemScoreData.lua'
}
if ($PSBoundParameters.ContainsKey('RotationData')) {
    if (-not (Test-Path -LiteralPath $RotationData -PathType Leaf)) { throw "Rotation file does not exist: $RotationData" }
} else {
    $RotationData = Join-Path $Inputs 'RotationData.lua'
}
if ($PSBoundParameters.ContainsKey('AdviceData')) {
    if (-not (Test-Path -LiteralPath $AdviceData -PathType Leaf)) { throw "Advice file does not exist: $AdviceData" }
} else {
    $AdviceData = Join-Path $Inputs 'AdviceData.lua'
}
if ($PSBoundParameters.ContainsKey('RunReviewData')) {
    if (-not (Test-Path -LiteralPath $RunReviewData -PathType Leaf)) { throw "Review file does not exist: $RunReviewData" }
} else {
    $RunReviewData = Join-Path $Inputs 'RunReviewData.lua'
}
# The PC service's health for the game (pipeline/service_health.py); the service and the watcher rewrite it.
$HealthData = Join-Path $Inputs 'ServiceHealthData.lua'
$null = New-Item -ItemType Directory -Force -Path $Destination
$sourceDir = Join-Path (Join-Path $repo 'addon') 'ForeverProtLogger'
$manifestName = 'ForeverProtLogger.toc'
$manifest = [IO.File]::ReadAllText((Join-Path $sourceDir $manifestName))
# Every file the .toc loads (its lines that are not blank and not comments, as table_install.toc_files reads
# them), plus Bindings.xml, which the client loads without a .toc line.
$files = @($manifest -split '\r?\n' | ForEach-Object { $_.Trim() } | Where-Object { $_ -and -not $_.StartsWith('#') })
if (Test-Path -LiteralPath (Join-Path $sourceDir 'Bindings.xml') -PathType Leaf) { $files += 'Bindings.xml' }
# Copy everything into a staging folder beside the installed files first, so a failed copy leaves the installed
# addon as it was. The renames that follow stay on one volume, and the .toc is replaced last: a /reload between
# two renames loads the old .toc's file list.
# The installed .toc names the commit it came from (## X-Build, read by the addon's self-check rows), so two builds
# with the same version can be told apart. "-modified" marks a checkout whose addon folder differs from that commit.
# A failed git call installs no build line rather than stopping the deploy.
$build = $null
$previous = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
try {
    $commit = (& git -C $repo rev-parse --short=12 HEAD 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -eq 0 -and $commit -match '^[0-9a-f]+$') {
        $changed = (& git -C $repo status --porcelain --untracked-files=no -- 'addon/ForeverProtLogger' 2>$null |
                    Out-String).Trim()
        $build = if ($LASTEXITCODE -eq 0 -and -not $changed) { $commit } else { "$commit-modified" }
    }
} catch {
    $build = $null
} finally {
    $ErrorActionPreference = $previous
}
if ($build) {
    $manifest = [regex]::Replace($manifest, '(?m)^## X-Build:.*\r?\n?', '')
    $manifest = [regex]::Replace($manifest, '(?m)^(## Version:[^\r\n]*)', "`$1$([Environment]::NewLine)## X-Build: $build")
}
# Each run has its own staging folder, because one that a stopped service left can still be copying. Another one's folder
# is deleted when Windows says that no such process runs, not when it doesn't answer.
$staging = Join-Path $Destination ".deploy-staging-$PID"
function Test-Ended([string]$id) {
    try { $null = Get-Process -Id $id -ErrorAction Stop } catch { return $_.CategoryInfo.Category -eq 'ObjectNotFound' }
    return $false
}
Get-ChildItem -LiteralPath $Destination -Directory -Force -Filter '.deploy-staging*' | ForEach-Object {
    $id = $_.Name -replace '^\D*', ''
    if ($_.FullName -eq $staging -or -not $id -or (Test-Ended $id)) {
        Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue
    }
}
$null = New-Item -ItemType Directory -Path $staging
try {
    $copies = @()
    foreach ($file in $files) {
        Copy-Item -LiteralPath (Join-Path $sourceDir $file) -Destination (Join-Path $staging $file) -Force
        $copies += $file
    }
    $lock = if ($owned) { Lock-Results }
    try {
        if ($owned -and -not (Test-Owner)) { throw 'Another installed version publishes results now. Nothing was copied.' }
        # Generated tables load after the addon's files; the addon reads them on demand. They are read only now, because a
        # build replaces them in $Inputs and in the game under the same lock.
        # The after-run report (pipeline/run_predictions.py) and the service (pipeline/service_health.py) write their
        # tables into the installed addon later, which needs the .toc to list them already, so a first deploy installs
        # an empty one.
        $later = @('RunReviewData.lua', 'ServiceHealthData.lua')
        foreach ($pair in @(@($ScoreData, 'ItemScoreData.lua'), @($RotationData, 'RotationData.lua'),
                            @($AdviceData, 'AdviceData.lua'), @($RunReviewData, 'RunReviewData.lua'),
                            @($HealthData, 'ServiceHealthData.lua'))) {
            $installed = Test-There (Join-Path $Destination $pair[1])
            if (Test-There $pair[0]) {
                Copy-Item -LiteralPath $pair[0] -Destination (Join-Path $staging $pair[1]) -Force
                $copies += $pair[1]
            } elseif ($later -contains $pair[1] -and -not $installed) {
                [IO.File]::WriteAllText((Join-Path $staging $pair[1]), "-- Nothing reported yet.`n", [Text.UTF8Encoding]::new($false))
                $copies += $pair[1]
            } elseif (-not $installed) { continue }
            $manifest = $manifest.TrimEnd() + [Environment]::NewLine + $pair[1] + [Environment]::NewLine
        }
        [IO.File]::WriteAllText((Join-Path $staging $manifestName), $manifest, [Text.UTF8Encoding]::new($false))
        foreach ($file in $copies + $manifestName) {
            Move-Item -LiteralPath (Join-Path $staging $file) -Destination (Join-Path $Destination $file) -Force
        }
    } finally {
        if ($lock) { $lock.Dispose() }
    }
} finally {
    Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
}
Get-ChildItem -LiteralPath $Destination -File | Select-Object Name, Length, LastWriteTime
