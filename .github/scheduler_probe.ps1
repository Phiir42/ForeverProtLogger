# What Windows PowerShell's ScheduledTasks commands do inside a script that is called with & (scheduler-probe.yml).
$ErrorActionPreference = 'Continue'
$null = New-Item -ItemType Directory -Force -Path 'C:\probe'
function Say($what, $value) { "## $what`n$(($value | Out-String).Trim())" }
[IO.File]::WriteAllText('C:\probe\preference.ps1', @'
$ErrorActionPreference = 'Stop'
$got = Get-ScheduledTask -TaskName 'no such task'
"WENT ON after a refused command; got: '$got'; state is Running: $((Get-ScheduledTask -TaskName 'no such task').State -eq 'Running')"
'@)
[IO.File]::WriteAllText('C:\probe\default.ps1', @'
$ErrorActionPreference = 'Stop'
$PSDefaultParameterValues = @{ '*-ScheduledTask*:ErrorAction' = 'Stop' }
function Get-Task {
    try { Get-ScheduledTask -TaskName $args[0] } catch {
        if ($_.CategoryInfo.Category -ne 'ObjectNotFound') { throw "Windows does not say whether the task exists ($_)" }
    }
}
"no such task: '$(Get-Task 'no such task')'"
"a task: '$(@(Get-Task 'FPL probe')[0].TaskName)'"
try { Register-ScheduledTask -TaskName 'FPL probe' -Action (New-ScheduledTaskAction -Execute 'cmd.exe'); 'WENT ON after a refused registration' }
catch { "registration refused: $($_.CategoryInfo.Category)" }
Set-Service winmgmt -StartupType Disabled
Stop-Service winmgmt -Force
try { "no answer: '$(Get-Task 'FPL probe')'" } catch { "stopped: $_" }
Set-Service winmgmt -StartupType Automatic
Start-Service winmgmt
try { Stop-Service Schedule -Force -ErrorAction Stop; 'the scheduler service was stopped' } catch { "the scheduler service can't be stopped: $_" }
try { "no scheduler: '$(Get-Task 'FPL probe')'" } catch { "stopped: $_" }
Export-ScheduledTask -TaskName 'no such task' | Out-Null
'WENT ON after a refused export'
'@)
Register-ScheduledTask -TaskName 'FPL probe' -Action (New-ScheduledTaskAction -Execute 'cmd.exe') | Out-Null
foreach ($name in 'preference', 'default') {
    $out = powershell -NoProfile -ExecutionPolicy Bypass -Command "& 'C:\probe\$name.ps1'" 2>&1
    Say "$name.ps1, called with &" ($out | ForEach-Object { "$_" })
    Say 'its exit code' $LASTEXITCODE
}
exit 0
