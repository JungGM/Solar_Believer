$ErrorActionPreference = 'Stop'
$taskRepo = Split-Path -Parent $PSScriptRoot
$taskData = Join-Path $taskRepo 'data\continuous_collection'
New-Item -ItemType Directory -Path $taskData -Force | Out-Null
[System.IO.File]::WriteAllText((Join-Path $taskData 'STOP'), '')
$taskKmaData = Join-Path $taskRepo 'data\kma_hub'
New-Item -ItemType Directory -Path $taskKmaData -Force | Out-Null
[System.IO.File]::WriteAllText((Join-Path $taskKmaData 'STOP'), '')
& (Join-Path $PSScriptRoot 'stop_open_meteo_collector.ps1')
Push-Location $taskRepo
try {
    & docker compose --profile collector stop -t 90 collect-koen collect-kospo collect-komipo collect-iwest collect-ewp collect-kpx-smp collect-noaa-gfs collect-jma sync-locations
} finally { Pop-Location }
Write-Output 'Provider collectors stopped; committed PostgreSQL data retained.'
