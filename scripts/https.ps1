param(
    [ValidateSet('Start', 'Status', 'Stop')]
    [string]$Action = 'Status'
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$tunnelCompose = Join-Path $projectRoot 'compose.https.yaml'

if ($Action -eq 'Stop') {
    & docker compose -f $tunnelCompose stop
    if ($LASTEXITCODE -ne 0) { throw 'Could not stop the HTTPS tunnel.' }
    return
}

if ($Action -eq 'Start') {
    # Start existing containers without rebuilding, migrating or replacing the DB.
    & docker start solar-db-postgres solar-web-backend solar-web-frontend
    if ($LASTEXITCODE -ne 0) { throw 'Start Docker Desktop and set up the local application first; see docs/DOCKER.md.' }
    & docker compose -f $tunnelCompose up -d
    if ($LASTEXITCODE -ne 0) { throw 'Could not start the HTTPS tunnel.' }
}

$attempts = if ($Action -eq 'Start') { 30 } else { 1 }
$connectionError = $null
for ($attempt = 0; $attempt -lt $attempts; $attempt++) {
    $startedAt = & docker inspect --format '{{.State.StartedAt}}' solar-https-tunnel 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'HTTPS tunnel not found. Run this script with -Action Start.' }
    $running = & docker inspect --format '{{.State.Running}}' solar-https-tunnel
    if ($running -ne 'true') { throw 'HTTPS tunnel is stopped. Run this script with -Action Start.' }
    $tunnelLogs = (& docker logs --since $startedAt solar-https-tunnel 2>&1 | Out-String)
    $urls = [regex]::Matches($tunnelLogs, 'https://[a-z0-9-]+\.trycloudflare\.com')
    if ($urls.Count -gt 0) {
        $address = $urls[$urls.Count - 1].Value
        try {
            $readiness = Invoke-RestMethod -Uri "$address/health/ready" -TimeoutSec 10
            if ($readiness.status -ne 'ready') { throw 'API/database is not ready.' }
            Write-Output $address
            return
        } catch {
            $connectionError = $_.Exception.Message
        }
    }
    if ($Action -eq 'Start') { Start-Sleep -Seconds 2 }
}
if ($connectionError) { throw "The HTTPS address exists, but API/database readiness failed: $connectionError" }
throw 'HTTPS address is not ready yet. Check docker logs solar-https-tunnel and try -Action Status again.'
