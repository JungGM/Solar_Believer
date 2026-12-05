"""Re-score saved predictions on explicit source-QC common target keys."""
import re
import json
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.solar_validation import macro_wape


FOLDERS=("jma_ver1_chronological","jma_macro_v2","jma_gfs_macro_v3",
    "jma_gfs_research_v4","jma_gfs_history_v5","jma_gfs_wape_v6",
    "jma_gfs_direct_v8","jma_gfs_neural_v9","jma_gfs_latest_v10","jma_gfs_physics_v11")


def score_saved_predictions(path,reference):
    old=pd.read_parquet(path)
    versions=[c for c in old if re.fullmatch(r"Ver\d+_\d+",c)]
    keys=["scope_id","target_start"]
    target=reference.loc[reference.evaluation_eligible,keys+["generation_raw"]]
    joined=target.merge(old[keys+["generation_raw"]+versions],on=keys,how="left",
        suffixes=("_reference","_saved"),validate="one_to_one")
    if joined.generation_raw_saved.isna().any():
        raise ValueError(f"Saved prediction file does not cover every common target: {path}")
    np.testing.assert_allclose(joined.generation_raw_reference,joined.generation_raw_saved,rtol=1e-12,atol=1e-9)
    return {v:macro_wape(joined.scope_id,joined.generation_raw_reference,joined[v],joined.target_start)
        for v in versions}


def comparisons(root):
    root=Path(root)
    reference=pd.read_parquet(root/"benchmark_reference.parquet")
    november_reference=root/"forward_validation/matched_predictions.parquet"
    november=pd.read_parquet(november_reference) if november_reference.exists() else None
    rows=[]
    for folder in FOLDERS:
        base=Path("artifacts")/folder
        path=base/"cv_final_predictions.parquet"
        if not path.exists():
            continue
        cv=score_saved_predictions(path,reference)
        forward=base/"forward_validation/matched_predictions.parquet"
        nov=score_saved_predictions(forward,november) if november is not None and forward.exists() else {}
        report=Path("docs/reports")/folder/"evaluation.json"
        metadata=json.loads(report.read_text(encoding="utf8")) if report.exists() else {}
        for version,metric in cv.items():
            rows.append(dict(version=version,cv_wape_pct=metric["macro_plant_wape_pct"],
                november_wape_pct=nov.get(version,{}).get("macro_plant_wape_pct"),
                cv_scored_rows=int(reference.evaluation_eligible.sum()),
                cv_defined_plants=metric["defined_wape_plants"],
                cv_per_plant=metric["per_plant"],source_prediction_file=str(path),
                november_available=version in nov))
            rows[-1]["training_rows"]=metadata.get("final_training_rows")
    return rows
