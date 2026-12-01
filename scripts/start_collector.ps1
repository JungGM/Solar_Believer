param([double]$IntervalMinutes = 5, [switch]$GenerationOnly)
$ErrorActionPreference = 'Stop'
$taskRepo = Split-Path -Parent $PSScriptRoot
$taskServices = @('collect-koen','collect-kospo','collect-komipo','collect-iwest','collect-ewp','collect-kpx-smp')
if (-not $GenerationOnly) { $taskServices += @('collect-noaa-gfs','collect-jma','sync-locations') }
Push-Location $taskRepo
try {
    & docker compose --profile collector up -d --build @taskServices
    if ($LASTEXITCODE -ne 0) { throw 'Provider collector startup failed.' }
} finally { Pop-Location }
