"""Explain fresh chronological OOF errors without changing the benchmark."""
import hashlib
import json

import numpy as np
import pandas as pd

from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT, REPORT, read
from scripts.solar_validation import macro_wape


def main():
    choice = read(REPORT/"variety_ml_selection.json")["selected"][0]
    spec = choice["spec"]
    key = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:14]
    source = read(REPORT/"variety_ml_protocol.json")["source_signature"]
    chunks = [np.load(ROOT/"variety_ml"/f"{key}_2026Q{q}.npz") for q in (1, 2, 3, 4)]
    if any(str(c["source"]) != source for c in chunks):
        raise ValueError("Stale OOF source signature")
    indices = np.concatenate([c["indices"] for c in chunks])
    values = np.concatenate([c["predictions"] for c in chunks])
    frame = pd.read_parquet(ROOT/"snapshot/dataset.parquet", columns=["scope_id", "target_start", "generation_raw"])
    targets = frame.iloc[indices].reset_index(drop=True)
    targets["prediction"] = values
    weather_names = ["jma1_cloud_cover", "gfs1_cloud_cover", "gfs1_shortwave_radiation"]
    weather = pd.read_parquet(ROOT/"features.parquet", columns=weather_names).iloc[indices].reset_index(drop=True)
    for name in weather_names:
        targets[name+"_available"] = weather[name].notna()
    del weather
    reference = pd.read_parquet(ROOT/"benchmark_reference.parquet", columns=["scope_id", "target_start", "evaluation_eligible"])
    targets = targets.merge(reference, on=["scope_id", "target_start"], how="inner", validate="one_to_one")
    targets = targets.loc[targets.evaluation_eligible].reset_index(drop=True)
    if len(targets) != read(ROOT/"data_ready.json")["scored_rows"]:
        raise ValueError("Changed primary evaluation population")
    result = macro_wape(targets.scope_id, targets.generation_raw, targets.prediction, targets.target_start)
    rows = pd.DataFrame(result["per_plant"])
    inventory = pd.read_csv("docs/reports/generation_quality_v10/plant_inventory.csv")
    rows = rows.merge(inventory[["scope_id", "name", "first_actual", "last_actual"]], on="scope_id", validate="one_to_one")
    targets["zero_output_error"] = np.where(targets.generation_raw == 0, targets.prediction, 0.)
    targets["positive_output_error"] = np.where(targets.generation_raw > 0, abs(targets.prediction-targets.generation_raw), 0.)
    split = targets.groupby("scope_id")[["zero_output_error", "positive_output_error"]].sum().reset_index()
    rows = rows.merge(split, on="scope_id", validate="one_to_one")
    targets["scored_day"] = targets.target_start.dt.tz_convert("Asia/Seoul").dt.date
    coverage = targets.groupby("scope_id").agg(scored_days=("scored_day", "nunique"),
        first_scored=("target_start", "min"), last_scored=("target_start", "max"),
        **{name+"_coverage": (name+"_available", "mean") for name in weather_names}).reset_index()
    rows = rows.merge(coverage, on="scope_id", validate="one_to_one")
    rows["zero_output_wape_points"] = 100*rows.zero_output_error/rows.denominator.where(rows.denominator > 0)
    rows["positive_output_wape_points"] = 100*rows.positive_output_error/rows.denominator.where(rows.denominator > 0)
    rows["contribution_to_macro_points"] = rows.wape_pct/result["defined_wape_plants"]
    rows = rows.sort_values("wape_pct", ascending=False, na_position="last")
    rows.to_csv(REPORT/"strict_candidate_error_diagnostics.csv", index=False, encoding="utf-8-sig")
    save_json(REPORT/"strict_candidate_error_diagnostics.json", dict(
        model=spec, state="individual OOF diagnostic, not a finished final model", source_signature=source,
        scored_rows=len(targets), macro_wape_pct=result["macro_plant_wape_pct"],
        macro_zero_output_wape_points=rows.zero_output_wape_points.mean(),
        macro_positive_output_wape_points=rows.positive_output_wape_points.mean(),
        per_plant=rows.replace({np.nan: None}).to_dict(orient="records")))
    print(json.dumps(dict(model=spec["name"], macro_wape_pct=result["macro_plant_wape_pct"],
        zero_output_wape_points=rows.zero_output_wape_points.mean(),
        positive_output_wape_points=rows.positive_output_wape_points.mean(),
        largest_errors=rows[["name", "wape_pct", "bias_pct"]].head(8).to_dict(orient="records")), ensure_ascii=False))


if __name__ == "__main__":
    main()
