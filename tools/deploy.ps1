# Run from anywhere with powershell -File tools\deploy.ps1, then reload the game UI.
param(
    [string]$Destination = "C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns\ForeverProtLogger",
    [string]$ScoreData,
    [string]$RotationData,
    [string]$AdviceData,
    [string]$RunReviewData
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
if ($PSBoundParameters.ContainsKey('ScoreData')) {
    if (-not (Test-Path -LiteralPath $ScoreData -PathType Leaf)) { throw "Score file does not exist: $ScoreData" }
} else {
    $ScoreData = Join-Path (Join-Path $repo 'inputs') 'ItemScoreData.lua'
}
if ($PSBoundParameters.ContainsKey('RotationData')) {
    if (-not (Test-Path -LiteralPath $RotationData -PathType Leaf)) { throw "Rotation file does not exist: $RotationData" }
} else {
    $RotationData = Join-Path (Join-Path $repo 'inputs') 'RotationData.lua'
}
if ($PSBoundParameters.ContainsKey('AdviceData')) {
    if (-not (Test-Path -LiteralPath $AdviceData -PathType Leaf)) { throw "Advice file does not exist: $AdviceData" }
} else {
    $AdviceData = Join-Path (Join-Path $repo 'inputs') 'AdviceData.lua'
}
if ($PSBoundParameters.ContainsKey('RunReviewData')) {
    if (-not (Test-Path -LiteralPath $RunReviewData -PathType Leaf)) { throw "Review file does not exist: $RunReviewData" }
} else {
    $RunReviewData = Join-Path (Join-Path $repo 'inputs') 'RunReviewData.lua'
}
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
$staging = Join-Path $Destination '.deploy-staging'
if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force }
$null = New-Item -ItemType Directory -Path $staging
try {
    $copies = @()
    foreach ($file in $files) { $copies += , @((Join-Path $sourceDir $file), $file) }
    # Generated tables load after the addon's files; the addon reads them on demand.
    foreach ($pair in @(@($ScoreData, 'ItemScoreData.lua'), @($RotationData, 'RotationData.lua'),
                        @($AdviceData, 'AdviceData.lua'), @($RunReviewData, 'RunReviewData.lua'))) {
        if (Test-Path -LiteralPath $pair[0] -PathType Leaf) { $copies += , @($pair[0], $pair[1]) }
        elseif ($pair[1] -eq 'RunReviewData.lua' -and
                -not (Test-Path -LiteralPath (Join-Path $Destination $pair[1]) -PathType Leaf)) {
            # The after-run report installs the review into the addon later (pipeline/run_predictions.py), which
            # needs the .toc to list it already, so a first deploy installs an empty one.
            $stub = Join-Path $staging '.review-stub.lua'
            [IO.File]::WriteAllText($stub, "-- No dungeon run reviewed yet.`n", [Text.UTF8Encoding]::new($false))
            $copies += , @($stub, $pair[1])
        }
        if ((Test-Path -LiteralPath $pair[0] -PathType Leaf) -or ($pair[1] -eq 'RunReviewData.lua') -or
            (Test-Path -LiteralPath (Join-Path $Destination $pair[1]) -PathType Leaf)) {
            $manifest = $manifest.TrimEnd() + [Environment]::NewLine + $pair[1] + [Environment]::NewLine
        }
    }
    foreach ($copy in $copies) { Copy-Item -LiteralPath $copy[0] -Destination (Join-Path $staging $copy[1]) -Force }
    [IO.File]::WriteAllText((Join-Path $staging $manifestName), $manifest, [Text.UTF8Encoding]::new($false))
    foreach ($copy in $copies) {
        Move-Item -LiteralPath (Join-Path $staging $copy[1]) -Destination (Join-Path $Destination $copy[1]) -Force
    }
    Move-Item -LiteralPath (Join-Path $staging $manifestName) -Destination (Join-Path $Destination $manifestName) -Force
} finally {
    Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
}
Get-ChildItem -LiteralPath $Destination -File | Select-Object Name, Length, LastWriteTime
