$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
$taskPython = Join-Path $taskRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $taskPython)) { throw 'Install the model environment first: requirements-models.txt' }
$taskLogs = Join-Path $taskRoot 'data\prediction_lab'
New-Item -ItemType Directory -Force -Path $taskLogs | Out-Null
$env:PYTHONUTF8 = '1'
$taskProcess = Start-Process -FilePath $taskPython -ArgumentList @('-u','-m','scripts.run_prediction_lab') -WorkingDirectory $taskRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $taskLogs 'worker.log') -RedirectStandardError (Join-Path $taskLogs 'worker-error.log') -PassThru
Write-Output "Prediction worker started: $($taskProcess.Id). The database lock prevents duplicate workers."
