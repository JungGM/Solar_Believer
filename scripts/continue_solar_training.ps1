param([int]$AdoptDlPid=0,[switch]$SkipParallelLocals=$true)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $repo
$env:POSTGRES_PORT = '5433'
$env:PYTHONUTF8 = '1'
$env:OPENBLAS_NUM_THREADS = '2'
$env:OMP_NUM_THREADS = '4'
$runRoot = Join-Path $repo 'artifacts/jma_gfs_latest_v10'
$report = Join-Path $repo 'docs/reports/jma_gfs_latest_v10'
$runId = Get-Date -Format 'yyyyMMdd_HHmmss'
$logs = Join-Path $runRoot "runner_logs/$runId"
New-Item -ItemType Directory -Path $logs -Force | Out-Null
$cpu = Join-Path $repo '.venv/Scripts/python.exe'
$dl = Join-Path $repo 'artifacts/amd_dml/env/Scripts/python.exe'
$expectedRows = (Get-Content (Join-Path $runRoot 'data_ready.json') -Raw | ConvertFrom-Json).rows
$state = [ordered]@{ status='running'; phase='starting'; supervisor_pid=$PID; run_id=$runId; logs=$logs; children=@{} }
$previousPath=Join-Path $runRoot 'durable_state.json'
$previous=if (Test-Path -LiteralPath $previousPath) { Get-Content -LiteralPath $previousPath -Raw -Encoding utf8 | ConvertFrom-Json } else { $null }

function Save-State {
    $state.updated_at = [DateTimeOffset]::Now.ToString('o')
    $tmp = Join-Path $runRoot 'durable_state.tmp.json'
    $dest = Join-Path $runRoot 'durable_state.json'
    [IO.File]::WriteAllText($tmp, ($state | ConvertTo-Json -Depth 10), [Text.UTF8Encoding]::new($false))
    Move-Item -LiteralPath $tmp -Destination $dest -Force
}
function Ready([string]$relative) {
    $path = Join-Path $runRoot $relative
    if (-not (Test-Path -LiteralPath $path)) { return $false }
    $value = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
    if ($value.full_training_rows -ne $expectedRows) { throw "Wrong training snapshot in $relative" }
    return $true
}
function Start-Worker([string]$name, [string]$python, [string[]]$workerArgs) {
    $stdout = Join-Path $logs "$name.out.log"
    $stderr = Join-Path $logs "$name.err.log"
    $process = Start-Process -FilePath $python -ArgumentList $workerArgs -WorkingDirectory $repo -WindowStyle Hidden `
        -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
    $null=$process.Handle
    $state.children[$name] = @{ pid=$process.Id; stdout=$stdout; stderr=$stderr; state='running' }
    Save-State
    return $process
}
function Wait-Worker([string]$name, $process) {
    while (-not $process.HasExited) {
        $state.phase = $name
        Save-State
        Start-Sleep -Seconds 15
        $process.Refresh()
    }
    $process.WaitForExit()
    $state.children[$name].exit_code = $process.ExitCode
    $state.children[$name].state = 'exited'
    Save-State
    $successful=$process.ExitCode -eq 0
    if ($null -eq $process.ExitCode -and $state.children[$name].adopted -and
        $name -eq 'dl_variety' -and (Ready 'architectures/experts_complete.json')) {
        $successful=$true
        $state.children[$name].completion_evidence='verified full-row completion marker; adopted process exit code unavailable'
        Save-State
    }
    if (-not $successful) { throw "$name failed, exit=$($process.ExitCode); see $logs" }
}
function Run-Worker([string]$name, [string]$python, [string[]]$workerArgs) {
    $process = Start-Worker $name $python $workerArgs
    Wait-Worker $name $process
}

try {
    Save-State
    if (-not (Ready 'variety_ml/experts_complete.json')) {
        Run-Worker 'ml_variety' $cpu @('-u','-m','scripts.run_solar_bounded_matrix','scripts.train_solar_variety','--kind','ml')
    }
    $local = $null
    if (-not (Ready 'architectures/experts_complete.json')) {
        if ($AdoptDlPid -gt 0) {
            $owned=Get-CimInstance Win32_Process -Filter "ProcessId = $AdoptDlPid"
            if ($owned.CommandLine -notlike '*scripts.train_solar_variety --kind dl*') { throw 'Cannot adopt an unverified DL worker' }
            $neural=Get-Process -Id $AdoptDlPid
            $null=$neural.Handle
            $state.children['dl_variety']=@{pid=$AdoptDlPid;stdout=$previous.children.dl_variety.stdout;stderr=$previous.children.dl_variety.stderr;state='adopted';adopted=$true}
            Save-State
        } else {
            $neural = Start-Worker 'dl_variety' $dl @('-u','-m','scripts.train_solar_variety','--kind','dl')
        }
        Start-Sleep -Seconds 15
        if (-not $SkipParallelLocals -and -not (Ready 'strong_control/locals_complete.json') -and
            ((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory -ge 9MB)) {
            $local = Start-Worker 'local_controls' $cpu @('-u','-m','scripts.train_solar_strong_control','--local-only')
        }
        Wait-Worker 'dl_variety' $neural
    }
    if ($null -eq $local -and -not (Ready 'strong_control/locals_complete.json')) {
        $local=Start-Worker 'local_controls' $cpu @('-u','-m','scripts.train_solar_strong_control','--local-only')
    }
    if (-not (Ready 'trees/experts_complete.json')) {
        Run-Worker 'gpu_trees' $cpu @('-u','-m','scripts.run_amd_gpu','--report-root','jma_gfs_latest_v10','scripts.train_solar_compact_final')
    }
    if ($null -ne $local) { Wait-Worker 'local_controls' $local }
    if (-not (Ready 'strong_control/experts_complete.json')) {
        Run-Worker 'strong_controls' $cpu @('-u','-m','scripts.run_amd_gpu','--report-root','jma_gfs_latest_v10','scripts.train_solar_strong_control')
    }
    if (-not (Ready 'hgb_refined/experts_complete.json')) {
        Run-Worker 'histogram_refinement' $cpu @('-u','-m','scripts.train_solar_hgb_refined')
    }
    if (-not (Ready 'patch/experts_complete.json')) {
        Run-Worker 'patch_transformer' $dl @('-u','-m','scripts.train_solar_patch_final')
    }
    if (-not (Test-Path -LiteralPath (Join-Path $runRoot 'experiment_complete.json'))) {
        Run-Worker 'finalize_ver10' $cpu @('-u','-m','scripts.finalize_solar_feedback')
    }
    if (-not (Test-Path -LiteralPath (Join-Path $report 'db_registration.json'))) {
        Run-Worker 'publish_ver10' $cpu @('-u','-m','scripts.publish_solar_feedback')
    }
    Run-Worker 'ver11_continuation' $cpu @('-u','-m','scripts.run_amd_gpu','--report-root','jma_gfs_physics_v11','scripts.train_solar_v11')
    $state.phase = 'verified_pipeline_finished'
    $state.status = 'pipeline_finished_check_actual_target_metrics'
    Save-State
} catch {
    $state.status = 'failed'
    $state.error = $_.ToString()
    Save-State
    exit 1
}
