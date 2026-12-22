# What Windows PowerShell's ScheduledTasks commands do when they are refused, find nothing or can't ask (scheduler-probe.yml).
$ErrorActionPreference = 'Continue'
$folder = New-Item -ItemType Directory -Force -Path 'C:\probe'
function Say($what, $value) { "## $what`n$(($value | Out-String).Trim())" }
function Describe($e) { "$($e.CategoryInfo.Category) | $($e.FullyQualifiedErrorId) | $($e.Exception.GetType().FullName) | $($e.Exception.Message.Trim())" }
function Ask($what, [scriptblock]$do) {
    try { $got = & $do; Say $what "returned $(@($got).Count) object(s), last: $(@($got)[-1])" }
    catch { Say $what "THREW $(Describe $_)" }
}

Say 'machine' "$env:COMPUTERNAME, $((Get-CimInstance Win32_OperatingSystem).Caption), PowerShell $($PSVersionTable.PSVersion), $(whoami), interactive: $([Environment]::UserInteractive)"
Say 'sessions' (query session 2>&1)
foreach ($path in 'C:\CharacterExport', 'C:\Program Files (x86)\World of Warcraft', "$env:USERPROFILE\CharacterExport-files", "$env:USERPROFILE\OneDrive") {
    Say "exists: $path" (Test-Path -LiteralPath $path)
}

Ask 'Get, no such task, Stop' { Get-ScheduledTask -TaskName 'no such task' -ErrorAction Stop }
Ask 'Get, no such task, Continue' { Get-ScheduledTask -TaskName 'no such task' 2>&1 | ForEach-Object { Describe $_ } }

# The installer's own situation: a script file that sets the preference at its top.
[IO.File]::WriteAllText('C:\probe\preference.ps1', @'
$ErrorActionPreference = 'Stop'
Get-ScheduledTask -TaskName 'no such task' | Out-Null
'the script went on after a refused command'
'@)
[IO.File]::WriteAllText('C:\probe\default.ps1', @'
$ErrorActionPreference = 'Stop'
$PSDefaultParameterValues = @{ '*-ScheduledTask*:ErrorAction' = 'Stop' }
Get-ScheduledTask -TaskName 'no such task' | Out-Null
'the script went on after a refused command'
'@)
foreach ($name in 'preference', 'default') {
    Say "a script with ${name}" (powershell -NoProfile -ExecutionPolicy Bypass -File "C:\probe\$name.ps1" 2>&1 | Out-String -Width 300)
    Say "its exit code" $LASTEXITCODE
}

$task = 'FPL probe'
$action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument '/c "whoami > C:\probe\who.txt & query session > C:\probe\session.txt & ping -n 20 127.0.0.1 > nul"' -WorkingDirectory 'C:\probe'
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -MultipleInstances IgnoreNew -Priority 7 -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 5) -StartWhenAvailable
Ask 'Register, first' { Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Settings $settings -ErrorAction Stop }
Ask 'Register again, Stop' { Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Settings $settings -ErrorAction Stop }
Ask 'Register again, Continue' { Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Settings $settings 2>&1 | ForEach-Object { Describe $_ } }
Say 'principal' ((Get-ScheduledTask -TaskName $task).Principal | Select-Object UserId, LogonType, RunLevel | Format-List)
Ask 'Start' { Start-ScheduledTask -TaskName $task -ErrorAction Stop }
for ($i = 0; $i -lt 10; $i++) { Start-Sleep -Seconds 1; $states += "$((Get-ScheduledTask -TaskName $task).State) " }
Say 'states, one a second' $states
Say 'the task says' (Get-Content C:\probe\who.txt, C:\probe\session.txt -ErrorAction SilentlyContinue)
Say 'last result' (Get-ScheduledTaskInfo -TaskName $task | Select-Object LastRunTime, LastTaskResult | Format-List)
Ask 'Stop' { Stop-ScheduledTask -TaskName $task -ErrorAction Stop }
$after = ''
for ($i = 0; $i -lt 5; $i++) { $after += "$((Get-ScheduledTask -TaskName $task).State) "; Start-Sleep -Milliseconds 300 }
Say 'states after the stop' $after
Say 'its processes after the stop' (Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'PING.EXE' -or $_.CommandLine -match 'who.txt' } | Select-Object ProcessId, ParentProcessId, CommandLine | Format-List)
Ask 'Export' { Export-ScheduledTask -TaskName $task -ErrorAction Stop }

# A question that can't be answered: the service that the commands ask is switched off.
Set-Service winmgmt -StartupType Disabled
Stop-Service winmgmt -Force -ErrorAction Continue
Say 'WMI' (Get-Service winmgmt).Status
Ask 'Get, the task exists, no answer, Stop' { Get-ScheduledTask -TaskName $task -ErrorAction Stop }
Ask 'Get, the task exists, no answer, SilentlyContinue' { Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue }
Ask 'Get, no such task, no answer, Stop' { Get-ScheduledTask -TaskName 'no such task' -ErrorAction Stop }
Ask 'Export, no answer' { Export-ScheduledTask -TaskName $task -ErrorAction Stop }
Set-Service winmgmt -StartupType Automatic
Start-Service winmgmt
Ask 'Get, afterwards' { Get-ScheduledTask -TaskName $task -ErrorAction Stop }

foreach ($command in 'Export-ScheduledTask', 'Start-ScheduledTask', 'Stop-ScheduledTask') {
    Ask "$command, no such task" { & $command -TaskName 'no such task' -ErrorAction Stop }
}
Ask 'Set, no such task' { Set-ScheduledTask -TaskName 'no such task' -Action $action -ErrorAction Stop }
Ask 'Unregister, no such task' { Unregister-ScheduledTask -TaskName 'no such task' -Confirm:$false -ErrorAction Stop }
Ask 'Unregister' { Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction Stop }
Ask 'Get, afterwards' { Get-ScheduledTask -TaskName $task -ErrorAction Stop }

# Files: missing, locked by another handle and denied.
[IO.File]::WriteAllText('C:\probe\locked.txt', 'x')
$handle = [IO.File]::Open('C:\probe\locked.txt', 'Open', 'ReadWrite', 'None')
New-Item -ItemType Directory -Force 'C:\probe\denied' | Out-Null
[IO.File]::WriteAllText('C:\probe\denied\file.txt', 'x')
icacls 'C:\probe\denied' /inheritance:r /deny "$(whoami):(OI)(CI)(F)" | Out-Null
foreach ($path in 'C:\probe\none.txt', 'C:\probe\no folder\none.txt', 'C:\probe\locked.txt', 'C:\probe\denied\file.txt') {
    try { [IO.File]::ReadAllText($path) | Out-Null; $read = 'read' }
    catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] { $read = 'caught as missing' }
    catch { $read = "other: $($_.Exception.InnerException.GetType().FullName)" }
    try { $attributes = [IO.File]::GetAttributes($path) }
    catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] { $attributes = 'caught as missing' }
    catch { $attributes = "other: $($_.Exception.InnerException.GetType().FullName)" }
    $there = try { Test-Path -LiteralPath $path -ErrorAction Stop } catch { "THREW $(Describe $_)" }
    Say $path "ReadAllText: $read; GetAttributes: $attributes; Test-Path: $there; File.Exists: $([IO.File]::Exists($path))"
}
$handle.Dispose()
exit 0
