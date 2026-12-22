$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
$taskPython = Join-Path $taskRoot '.venv\Scripts\pythonw.exe'
$taskAction = New-ScheduledTaskAction -Execute $taskPython -Argument '-u -m scripts.auto_forecast_service' -WorkingDirectory $taskRoot
$taskTriggers = @(
    (New-ScheduledTaskTrigger -AtLogOn -User ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name)),
    (New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) -RepetitionInterval (New-TimeSpan -Minutes 5))
)
$taskSettings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'SolarBeliever-AutoForecast' -Action $taskAction -Trigger $taskTriggers -Settings $taskSettings -Description 'Infer all registered solar models after weather receipt and preserve forecasts in PostgreSQL.' -Force | Out-Null
Start-ScheduledTask -TaskName 'SolarBeliever-AutoForecast'
Get-ScheduledTask -TaskName 'SolarBeliever-AutoForecast' | Select-Object TaskName,State
