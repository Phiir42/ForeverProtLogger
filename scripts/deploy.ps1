# Copies the addon from this repo into the Forever client's AddOns folder.
# Run from anywhere:  powershell -File scripts\deploy.ps1
# Then /reload in game. If a new addon or file is not picked up, restart the client.
$repo = Split-Path -Parent $PSScriptRoot
$dest = "C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns\ForeverProtLogger"
New-Item -ItemType Directory -Force $dest | Out-Null
Copy-Item "$repo\ForeverProtLogger\*" $dest -Force
Get-ChildItem $dest | Select-Object Name, Length, LastWriteTime
