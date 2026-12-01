$ErrorActionPreference = 'Stop'
$taskRepo = Split-Path -Parent $PSScriptRoot
$taskData = Join-Path $taskRepo 'data\open_meteo'
New-Item -ItemType Directory -Path $taskData -Force | Out-Null
[System.IO.File]::WriteAllText((Join-Path $taskData 'STOP'), '')
if (Get-Command docker -ErrorAction SilentlyContinue) {
    & docker compose --profile collector stop -t 90 collect-noaa-gfs collect-jma
}
Write-Output 'Open-Meteo stop requested; the current response will finish saving first.'
