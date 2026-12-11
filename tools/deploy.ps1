# Run from anywhere with powershell -File tools\deploy.ps1, then reload the game UI.
param(
    [string]$Destination = "C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns\ForeverProtLogger",
    [string]$ScoreData,
    [string]$RotationData,
    [string]$AdviceData
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
if ($PSBoundParameters.ContainsKey('ScoreData')) {
    if (-not (Test-Path -LiteralPath $ScoreData -PathType Leaf)) { throw "Score file does not exist: $ScoreData" }
} else {
    $ScoreData = Join-Path $repo 'inputs\ItemScoreData.lua'
}
if ($PSBoundParameters.ContainsKey('RotationData')) {
    if (-not (Test-Path -LiteralPath $RotationData -PathType Leaf)) { throw "Rotation file does not exist: $RotationData" }
} else {
    $RotationData = Join-Path $repo 'inputs\RotationData.lua'
}
if ($PSBoundParameters.ContainsKey('AdviceData')) {
    if (-not (Test-Path -LiteralPath $AdviceData -PathType Leaf)) { throw "Advice file does not exist: $AdviceData" }
} else {
    $AdviceData = Join-Path $repo 'inputs\AdviceData.lua'
}
$null = New-Item -ItemType Directory -Force -Path $Destination
$sourceDir = Join-Path $repo 'addon\ForeverProtLogger'
$manifestName = 'ForeverProtLogger.toc'
$manifest = [IO.File]::ReadAllText((Join-Path $sourceDir $manifestName))
# Every file the .toc loads, plus Bindings.xml, which the client loads without a .toc line.
$files = @($manifest -split '\r?\n' | Where-Object { $_ -match '^[^#\s].*\.(lua|xml)$' })
if (Test-Path -LiteralPath (Join-Path $sourceDir 'Bindings.xml') -PathType Leaf) { $files += 'Bindings.xml' }
foreach ($file in $files) {
    Copy-Item -LiteralPath (Join-Path $sourceDir $file) -Destination (Join-Path $Destination $file) -Force
}
# Generated tables load after the addon's files; the addon reads them on demand.
foreach ($pair in @(@($ScoreData, 'ItemScoreData.lua'), @($RotationData, 'RotationData.lua'),
                    @($AdviceData, 'AdviceData.lua'))) {
    $installed = Join-Path $Destination $pair[1]
    if (Test-Path -LiteralPath $pair[0] -PathType Leaf) {
        Copy-Item -LiteralPath $pair[0] -Destination $installed -Force
    }
    if (Test-Path -LiteralPath $installed -PathType Leaf) {
        $manifest = $manifest.TrimEnd() + [Environment]::NewLine + $pair[1] + [Environment]::NewLine
    }
}
[IO.File]::WriteAllText((Join-Path $Destination $manifestName), $manifest, [Text.UTF8Encoding]::new($false))
Get-ChildItem -LiteralPath $Destination -File | Select-Object Name, Length, LastWriteTime
