"""Common mean-actual normalized display metrics and Ver1 causal CV previews."""
import numpy as np

from scripts.solar_validation import macro_wape


def metric_summary(record):
    def fraction(value):
        return None if value is None else value/100
    plants = {}
    for p in record.get("per_plant",[]):
        count = p["rows"]
        plants[p["scope_id"]] = dict(rows=count,mae=p.get("mae_raw",p["absolute_error"]/count) if count else None,
            rmse=p.get("rmse_raw") if count else None,bias=p.get("signed_error",0)/count if count else None,wape=p.get("wape_pct"),
            normalized_mae=fraction(p.get("nmae_mean_actual_pct")),
            normalized_rmse=fraction(p.get("nrmse_mean_actual_pct")))
    return dict(rows=sum(p["rows"] for p in plants.values()),per_plant=plants,
        normalized_mae=fraction(record.get("macro_nmae_mean_actual_pct")),
        normalized_rmse=fraction(record.get("macro_nrmse_mean_actual_pct")),
        wape=record.get("macro_plant_wape_pct"),wape_plants=record.get("defined_wape_plants",0))


def fixed_preview(definition,weights,directory):
    with np.load(directory/"chronological_cv_predictions.npz",allow_pickle=False) as arrays:
        names = [str(x) for x in arrays["columns"]]
        if set(names)!=set(weights) or set(names)!={e["id"] for e in definition["experts"]}:
            raise ValueError("Expert names differ from saved chronological predictions")
        prediction = arrays["predictions"]@np.array([weights[n] for n in names])
        return {"cv":metric_summary(macro_wape(arrays["plants"],arrays["actual"],prediction))}
