"""Preserve superseded fits, rebuild source-only QC, then resume fresh training."""
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from scripts.solar_dataset import save_json

ROOT=Path("artifacts/jma_gfs_latest_v10")
REPORT=Path("docs/reports/jma_gfs_latest_v10")
QUALITY=Path("artifacts/generation_quality_v10")
QUALITY_REPORT=Path("docs/reports/generation_quality_v10")
ARCHIVE="pre_monthly_contract_qc"


def state(stage,**kwargs):
    record=dict(stage=stage,updated_at=datetime.now(timezone.utc).isoformat(),**kwargs)
    save_json(ROOT/"monthly_qc_rebuild_state.json",record)
    print(record,flush=True)


def archive(directory,keep=()):
    directory=directory.resolve()
    destination=directory/ARCHIVE
    if destination.exists():
        raise RuntimeError(f"Refusing to overwrite a preserved archive: {destination}")
    entries=list(directory.iterdir())
    destination.mkdir()
    for source in entries:
        if source.name in keep:
            continue
        target=destination/source.name
        if not source.resolve().is_relative_to(directory) or not target.resolve().is_relative_to(directory):
            raise RuntimeError("Archive path escaped intended directory")
        shutil.move(str(source),str(target))


def run(module,*args):
    state(module,status="running")
    subprocess.run([sys.executable,"-u","-m",module,*args],check=True)


def main():
    # Only this project's workers matter; collectors and unrelated apps stay up.
    check=subprocess.run(["powershell.exe","-NoProfile","-Command",
        "$p=Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' -and "
        "$_.CommandLine -match 'scripts.(train_solar|run_amd_gpu|finalize_solar|publish_solar)' }; "
        "if($p){$p.ProcessId;exit 2}"],capture_output=True,text=True,creationflags=subprocess.CREATE_NO_WINDOW)
    if check.returncode:
        raise RuntimeError("Training workers still active: "+check.stdout)
    archive(ROOT,keep=("forecast_grid.parquet","weather_bank.joblib","initial_weighting","pre_strict_qc",
        "monthly_qc_rebuild.out.log","monthly_qc_rebuild.err.log","monthly_qc_rebuild_launch.json"))
    archive(REPORT)
    for name in ("cpu_environment.json","directml_environment.json","variety_gpu_verification.json",
                 "patch_gpu_verification.json","weather_context_manifest.json"):
        shutil.copy2(REPORT/ARCHIVE/name,REPORT/name)
    hint=json.loads((ROOT/"monthly_qc_rebuild_launch.json").read_text(encoding="utf8-sig"))
    save_json(ROOT/"durable_launch.json",dict(shell=hint["shell"]))
    archive(QUALITY,keep=("raw_dataset.parquet","all_generation.csv","snapshot.json"))
    archive(QUALITY_REPORT)
    state("previous_artifacts_preserved",status="running",archive=ARCHIVE)
    run("scripts.audit_solar_generation_complete","--reuse-snapshot")
    run("scripts.prepare_solar_strict")
    run("scripts.report_solar_generation_quality")
    from scripts.solar_common_comparison import comparisons
    save_json(REPORT/"legacy_common_cohort_cv.json",dict(models=comparisons(ROOT),
        original_published_scores_preserved=True,uses_prediction_errors_for_qc=False))
    state("normal_snapshot_ready",status="ready_for_new_training")
    subprocess.run([sys.executable,"-m","scripts.start_solar_supervisor"],check=True)
    state("fresh_training_started",status="handed_to_durable_training_supervisor")


if __name__=="__main__":
    try:
        main()
    except Exception as error:
        state("failed",status="failed",error=repr(error))
        raise
