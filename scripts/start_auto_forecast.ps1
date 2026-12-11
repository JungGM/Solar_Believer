$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
$taskPython = Join-Path $taskRoot '.venv\Scripts\python.exe'
$taskLogs = Join-Path $taskRoot 'data\auto_forecast'
New-Item -ItemType Directory -Force -Path $taskLogs | Out-Null
$env:PYTHONUTF8 = '1'
# Advisory locking in Python makes repeated launches harmless.
$taskProcess = Start-Process -FilePath $taskPython -ArgumentList @('-u','-m','scripts.run_auto_forecast') -WorkingDirectory $taskRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $taskLogs 'worker.log') -RedirectStandardError (Join-Path $taskLogs 'worker-error.log') -PassThru
Write-Output "Automatic forecast worker started: $($taskProcess.Id)"
