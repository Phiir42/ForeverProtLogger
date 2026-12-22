# Shows what this disposable machine at GitHub could reach of the project's two PCs. It runs none of the project's code
# and changes nothing. Ends with 1 when anything here could lead to one of them.
$ErrorActionPreference = 'Stop'
$found = @()
$system = Get-CimInstance Win32_ComputerSystem
Write-Output "Machine: $env:COMPUTERNAME ($($system.Manufacturer) $($system.Model)), $((Get-CimInstance Win32_OperatingSystem).Caption), user $env:USERNAME"

# The folders of the live installations, by the names they have on both PCs.
foreach ($path in 'C:\CharacterExport', 'C:\Program Files (x86)\World of Warcraft', "$env:USERPROFILE\CharacterExport-files",
        "$env:USERPROFILE\OneDrive") {
    $there = Test-Path -LiteralPath $path
    Write-Output "$path exists: $there"
    if ($there) { $found += $path }
}
$tasks = @(Get-ScheduledTask | Where-Object { $_.TaskName -match 'ForeverProt|WoW Forever' })
Write-Output "Scheduled tasks of the project: $($tasks.Count)"
if ($tasks) { $found += 'scheduled tasks' }

# Ways to another computer: network drives, stored logins, a running OneDrive.
$shares = @(Get-PSDrive -PSProvider FileSystem | Where-Object { $_.DisplayRoot -or $_.Root -like '\\*' }) + @(Get-SmbMapping)
Write-Output "Network drives: $($shares.Count)"
if ($shares) { $found += 'network drives' }
$logins = @(cmdkey.exe /list | Select-String 'Target:')
Write-Output "Stored logins: $($logins.Count) $($logins -join '; ')"
$sync = @(Get-Process -Name OneDrive* -ErrorAction SilentlyContinue)
Write-Output "OneDrive processes: $($sync.Count)"
if ($sync) { $found += 'OneDrive' }
Write-Output "Environment names that suggest a secret: $((Get-ChildItem Env: | Where-Object Name -match 'TOKEN|SECRET|PASSWORD|CREDENTIAL').Name -join ', ')"

# The PCs install what is on the repository's master branch, so nothing here may be able to push. The dry run sends nothing;
# GitHub refuses it when it is asked for the right to push. A local repository shows that a permitted one is told apart.
$ErrorActionPreference = 'Continue'
git init --quiet --bare C:\allowed.git
git push --dry-run C:\allowed.git HEAD:refs/heads/isolation-check 2>&1 | ForEach-Object { "  $_" }
$allowed = $LASTEXITCODE
git push --dry-run origin HEAD:refs/heads/isolation-check 2>&1 | ForEach-Object { "  $_" }
$refused = $LASTEXITCODE
Write-Output "Dry run of a push to a local repository: exit code $allowed. To the project's repository: exit code $refused."
if ($allowed -ne 0) { $found += 'a push that should be possible is refused, so this check says nothing' }
if ($refused -eq 0) { $found += 'the right to push' }

if ($found) { Write-Output "NOT ISOLATED: $($found -join ', ')"; exit 1 }
Write-Output 'ISOLATED: no folder, task, drive, login or right to push of either PC is here.'
