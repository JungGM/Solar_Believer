"""Score causal generation persistence on the unchanged frozen CV population."""
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.solar_dataset import save_json
from scripts.solar_validation import macro_wape


def main():
    directory = Path("artifacts/jma_gfs_history_v5")
    control = Path("artifacts/jma_gfs_research_v4")
    import json
    excluded = json.loads((control/"evaluation.json").read_text(encoding="utf-8"))["quality_exclusions"]
    rows = pd.read_parquet(directory/"snapshot/dataset.parquet",columns=["scope_id","target_start","generation_raw"])
    rows = rows.loc[~rows.scope_id.isin(excluded)].reset_index(drop=True)
    features = pd.read_parquet(directory/"features.parquet",columns=["history_raw_p99",
        "state_history_lag96_shape","state_history_same_hour_median_shape"])
    assert len(rows)==len(features)
    for name,feature in (("same_hour_96h_persistence","state_history_lag96_shape"),
                         ("same_hour_96_to_240h_median","state_history_same_hour_median_shape")):
        rows[name] = features[feature].to_numpy()*features.history_raw_p99.to_numpy()
    frozen = pd.read_parquet(control/"cv_final_predictions.parquet",
        columns=["scope_id","target_start","generation_raw","evaluation_eligible"])
    merged = frozen.merge(rows,on=["scope_id","target_start"],validate="one_to_one",suffixes=("","_source"))
    assert len(merged)==len(frozen)
    assert np.array_equal(merged.generation_raw,merged.generation_raw_source)
    scored = merged.loc[merged.evaluation_eligible]
    result = dict(protocol="Unchanged Ver4 CV keys, actuals and eligibility; >=96h own-history lag",
        scored_rows=len(scored),input_availability="Historical release assumed within 24h after interval end; unverified",
        missing_prediction_policy="predict zero without removing any score row",models={})
    for name in ("same_hour_96h_persistence","same_hour_96_to_240h_median"):
        pred = scored[name]
        result["models"][name] = dict(missing_rows=int(pred.isna().sum()),
            metric=macro_wape(scored.scope_id,scored.generation_raw,pred.fillna(0),scored.target_start))
    save_json(Path("docs/reports/ver5_error_audit/history_persistence_baselines.json"),result)
    print({name:record["metric"]["macro_plant_wape_pct"] for name,record in result["models"].items()})


if __name__=="__main__":
    main()
