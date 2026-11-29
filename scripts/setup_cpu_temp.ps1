$ErrorActionPreference = 'Stop'

$script = Join-Path $PSScriptRoot 'cpu_temp.ps1'
if (-not (Test-Path -LiteralPath $script)) {
    throw "cpu_temp.ps1 non trovato in $PSScriptRoot"
}

# The scheduled task runs elevated, so it must not execute a script that the
# logged-in user can edit. Keep the copy in ProgramData with admin-only write.
$installDir = Join-Path $env:ProgramData 'DynamicIsland'
New-Item -ItemType Directory -Force -Path $installDir | Out-Null
$installed = Join-Path $installDir 'cpu_temp.ps1'
Stop-ScheduledTask -TaskName 'DynamicIslandCpuTemp' -ErrorAction SilentlyContinue
Copy-Item -LiteralPath $script -Destination $installed -Force
& icacls.exe $installed /inheritance:r /grant:r `
    '*S-1-5-18:(F)' '*S-1-5-32-544:(F)' '*S-1-5-32-545:(RX)' | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "Impossibile impostare i permessi su $installed"
}

$powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$arguments = '-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "{0}"' -f $installed
$action = New-ScheduledTaskAction -Execute $powershell -Argument $arguments
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero)

Register-ScheduledTask -TaskName 'DynamicIslandCpuTemp' -Action $action -Trigger $trigger -Settings $settings -RunLevel Highest -Force | Out-Null
Start-ScheduledTask -TaskName 'DynamicIslandCpuTemp'
