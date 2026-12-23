# Run from anywhere with powershell -File tools\deploy.ps1, then reload the game UI.
param(
    [string]$Destination,
    [string]$ScoreData,
    [string]$RotationData,
    [string]$AdviceData,
    [string]$RunReviewData,
    # The folder with the generated tables (default: this checkout's inputs).
    [string]$Inputs
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot

# Whether the file exists. Test-Path also says no when Windows fails to answer; this throws then, because that must not
# decide which tables are installed.
function Test-There([string]$path) {
    $full = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($path)
    try { $null = [IO.File]::GetAttributes($full); return $true }
    catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] { return $false }
}
if (-not $Destination) {
    $Destination = 'C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns\ForeverProtLogger'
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
    # Generated tables load after the addon's files; the addon reads them on demand.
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
    Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
}
Get-ChildItem -LiteralPath $Destination -File | Select-Object Name, Length, LastWriteTime
