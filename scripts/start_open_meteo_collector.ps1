$ErrorActionPreference = 'Stop'
$taskRepo = Split-Path -Parent $PSScriptRoot
Push-Location $taskRepo
try {
    & docker compose --profile collector up -d --build collect-noaa-gfs collect-jma
    if ($LASTEXITCODE -ne 0) { throw 'GFS/JMA startup failed.' }
} finally { Pop-Location }
