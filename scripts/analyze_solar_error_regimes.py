"""Describe existing errors without changing observations or evaluation eligibility."""
from pathlib import Path
import json

import numpy as np
import pandas as pd

from scripts.solar_dataset import save_json


def main():
    root = Path("artifacts/jma_gfs_research_v4")
    dest = Path("docs/reports/ver5_error_audit")
    names = {p["scope_id"]:p["name"] for p in json.loads((root/"quality_inventory.json").read_text(encoding="utf-8"))}
    result = {}
    for period,file in (("cv_2026","cv_final_predictions.parquet"),("november","forward_validation/matched_predictions.parquet")):
        f = pd.read_parquet(root/file)
        f = f.loc[f.evaluation_eligible].copy()
        f["error"] = f.Ver4_2-f.generation_raw
        f["absolute_error"] = abs(f.error)
        f["zero_actual_error"] = f.absolute_error.where(f.generation_raw==0,0)
        grouped = f.groupby("scope_id").agg(rows=("error","size"),actual=("generation_raw","sum"),
            absolute_error=("absolute_error","sum"),signed_error=("error","sum"),zero_actual_error=("zero_actual_error","sum"))
        grouped["wape_pct"] = 100*grouped.absolute_error/grouped.actual.where(grouped.actual>0)
        grouped["bias_pct"] = 100*grouped.signed_error/grouped.actual.where(grouped.actual>0)
        grouped["zero_actual_error_wape_points"] = 100*grouped.zero_actual_error/grouped.actual.where(grouped.actual>0)
        grouped["name"] = grouped.index.map(names)
        grouped = grouped.sort_values("wape_pct",ascending=False)
        rows = grouped.reset_index().replace({np.nan:None}).to_dict(orient="records")
        result[period] = dict(equal_plant_wape_pct=float(grouped.wape_pct.mean()),
            macro_zero_actual_error_wape_points=float(grouped.zero_actual_error_wape_points.mean()),
            per_plant=rows,eligibility_changed=False,observation_values_changed=False,
            interpretation="Zero-output errors can reflect clouds, outages or source issues; this audit does not identify the cause or authorize accuracy-based exclusions.")
    save_json(dest/"error_regimes.json",result)
    print(json.dumps({k:{n:v for n,v in p.items() if n!="per_plant"} for k,p in result.items()},ensure_ascii=False))


if __name__=="__main__":
    main()
