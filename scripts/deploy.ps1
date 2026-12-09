# Run from anywhere with powershell -File scripts\deploy.ps1, then reload the game UI.
param(
    [string]$Destination = "C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns\ForeverProtLogger",
    [string]$ScoreData
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
if ($PSBoundParameters.ContainsKey('ScoreData')) {
    if (-not (Test-Path -LiteralPath $ScoreData -PathType Leaf)) { throw "Score file does not exist: $ScoreData" }
} else {
    $ScoreData = Join-Path $repo 'inputs\ItemScoreData.lua'
}
$null = New-Item -ItemType Directory -Force -Path $Destination
$sourceDir = Join-Path $repo 'ForeverProtLogger'
$manifestName = 'ForeverProtLogger.toc'
$manifest = [IO.File]::ReadAllText((Join-Path $sourceDir $manifestName))
foreach ($file in ($manifest -split '\r?\n' | Where-Object { $_ -match '\.lua$' })) {
    Copy-Item -LiteralPath (Join-Path $sourceDir $file) -Destination (Join-Path $Destination $file) -Force
}
$installedScores = Join-Path $Destination 'ItemScoreData.lua'
if (Test-Path -LiteralPath $ScoreData -PathType Leaf) {
    Copy-Item -LiteralPath $ScoreData -Destination $installedScores -Force
}
if (Test-Path -LiteralPath $installedScores -PathType Leaf) {
    $manifest = $manifest.TrimEnd() + [Environment]::NewLine + 'ItemScoreData.lua' + [Environment]::NewLine
}
[IO.File]::WriteAllText((Join-Path $Destination $manifestName), $manifest, [Text.UTF8Encoding]::new($false))
Get-ChildItem -LiteralPath $Destination -File | Select-Object Name, Length, LastWriteTime
