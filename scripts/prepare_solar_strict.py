"""Assemble the audited generation snapshot; reject excluded labels at entry."""
import hashlib
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT,REPORT,BASE,read
from scripts.solar_multinwp_data import multi_features
from scripts.solar_history_models import add_history


def main():
    quality=Path("artifacts/generation_quality_v10")
    audit=read(quality/"audit_complete.json")
    path=quality/"clean_generation.parquet"
    if hashlib.file_digest(path.open("rb"),"sha256").hexdigest()!=audit["clean_generation_sha256"]:
        raise ValueError("QC snapshot checksum changed")
    f=pd.read_parquet(path)
    excluded=set(audit["excluded_scope_ids"])
    if set(f.scope_id)&excluded or not np.isfinite(f.generation_raw).all() or (f.generation_raw<0).any():
        raise ValueError("Excluded or invalid labels reached training assembly")
    weather=pd.read_parquet(ROOT/"forecast_grid.parquet")
    f=f.merge(weather,on=["location_id","target_end"],how="left",validate="many_to_one")
    if f[["jma1_temperature_2m","jma1_cloud_cover"]].isna().all(axis=1).any():
        raise ValueError("QC data lacks primary forecast; do not silently drop labels")
    f=f.sort_values(["target_start","scope_id"]).reset_index(drop=True)
    reference=pd.read_parquet("artifacts/jma_gfs_wape_v6/cv_final_predictions.parquet")
    keys=["scope_id","target_start"]
    joined=reference[keys+["generation_raw","evaluation_eligible"]].merge(f[keys+["generation_raw"]],
        on=keys,how="left",suffixes=("_old","_new"),validate="one_to_one")
    missing=joined.generation_raw_new.isna()
    if (missing & joined.evaluation_eligible & ~joined.scope_id.isin(excluded)).any():
        raise ValueError("Benchmark row disappeared without documented source quarantine")
    retained=~missing & joined.evaluation_eligible
    np.testing.assert_allclose(joined.loc[retained,"generation_raw_old"],
        joined.loc[retained,"generation_raw_new"],rtol=1e-12,atol=1e-9)
    # Record a source-driven cohort revision explicitly; score old and new
    # predictions on the same retained keys. Never compare unlike populations.
    affected_scored=missing & joined.evaluation_eligible
    reference.loc[affected_scored.to_numpy()].to_parquet(ROOT/"quality_excluded_benchmark.parquet",index=False)
    revision=dict(original_scored_rows=int(joined.evaluation_eligible.sum()),
        removed_scored_rows=int(affected_scored.sum()),retained_scored_rows=int(retained.sum()),
        removed_scored_scope_ids=sorted(set(joined.loc[affected_scored,"scope_id"])),
        reason="source-only monthly time-contract quarantine; no prediction errors used",
        primary_population_unchanged=not bool(affected_scored.any()),retained_actuals_unchanged=True)
    save_json(REPORT/"quality_cohort_revision.json",revision)
    reference=reference.loc[~missing.to_numpy()].reset_index(drop=True)
    reference.to_parquet(ROOT/"benchmark_reference.parquet",index=False)
    (ROOT/"snapshot").mkdir(exist_ok=True)
    f.to_parquet(ROOT/"snapshot/dataset.parquet",index=False)
    old=read(BASE/"snapshot/snapshot.json")
    mapping=[v for v in old["mapping"] if v["scope_id"] in set(f.scope_id)]
    manifest=dict(old,created_at=audit["source_snapshot"]["db_snapshot_at"],
        db_snapshot_at=audit["source_snapshot"]["db_snapshot_at"],rows=len(f),plants=f.scope_id.nunique(),mapping=mapping,
        source_quality_exclusions=sorted(excluded),strict_generation_qc=audit,
        sha256=hashlib.file_digest((ROOT/"snapshot/dataset.parquet").open("rb"),"sha256").hexdigest(),
        generation_qc_code_sha256=hashlib.file_digest(Path("scripts/solar_generation_qc.py").open("rb"),"sha256").hexdigest(),
        frozen_benchmark_rows=len(reference),original_scored_rows=int(reference.evaluation_eligible.sum()),
        original_scored_targets_identical=not bool(affected_scored.any()),
        retained_scored_targets_identical=True,quality_cohort_revision=revision,
        removed_unscored_rows=int((missing & ~joined.evaluation_eligible).sum()))
    save_json(ROOT/"snapshot/snapshot.json",manifest)
    save_json(REPORT/"input_snapshot_manifest.json",manifest)
    print(dict(stage="strict_feature_engineering",rows=len(f),plants=f.scope_id.nunique(),excluded=len(excluded)),flush=True)
    X=add_history(f,multi_features(f),f)
    X.to_parquet(ROOT/"features.parquet",index=False)
    save_json(ROOT/"data_ready.json",dict(rows=len(f),plants=f.scope_id.nunique(),snapshot_sha256=manifest["sha256"],
        excluded_scope_ids=sorted(excluded),strict_generation_qc_passed=True,feature_columns=list(X.columns),
        original_scored_targets_identical=not bool(affected_scored.any()),retained_scored_targets_identical=True,
        quality_cohort_revision=revision,scored_rows=int(reference.evaluation_eligible.sum())))
    print(dict(stage="strict_data_ready",rows=len(f),plants=f.scope_id.nunique()),flush=True)


if __name__=="__main__":
    main()
