"""Report completed individual 2026 OOF folds, without touching training choices."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.solar_validation import macro_wape


def main():
    source = Path("artifacts/jma_gfs_history_v5")
    plan = json.loads((source/"plan.json").read_text(encoding="utf8"))
    f = pd.read_parquet(source/"snapshot/dataset.parquet", columns=["scope_id", "target_start", "generation_raw"])
    f = f.loc[~f.scope_id.isin(plan["source_quality_exclusions"])].reset_index(drop=True)
    reference = pd.read_parquet("artifacts/jma_gfs_wape_v6/cv_final_predictions.parquet",
        columns=["scope_id", "target_start", "generation_raw", "evaluation_eligible"])
    keys = ["scope_id", "target_start", "generation_raw"]
    for folder in ("jma_gfs_direct_v8", "jma_gfs_neural_v9"):
        root, report = Path("artifacts")/folder, Path("docs/reports")/folder
        choice = report/"selection.json"
        if not choice.exists():
            continue
        selected = json.loads(choice.read_text(encoding="utf8"))["selected"]
        results = {}
        for candidate in selected:
            name = candidate["spec"]["name"]
            paths = [root/f"{name}_fold{k}.npz" for k in range(8,12)]
            if not all(p.exists() for p in paths):
                continue
            try:
                chunks = [np.load(p) for p in paths]
                indices = np.concatenate([c["indices"] for c in chunks])
                prediction = np.concatenate([c["predictions"] for c in chunks])
            except (ValueError, OSError):
                continue  # A producer may still be closing its archive.
            matched = f.iloc[indices][keys].reset_index(drop=True)
            pd.testing.assert_frame_equal(matched, reference[keys].reset_index(drop=True))
            mask = reference.evaluation_eligible.to_numpy()
            metric = macro_wape(matched.scope_id[mask], matched.generation_raw[mask], prediction[mask], matched.target_start[mask])
            results[name] = metric
        if results:
            data = dict(status="individual_cv_diagnostic_final_ensemble_pending", models=results,
                primary_metric="unchanged equal-plant WAPE percent", scored_rows=int(reference.evaluation_eligible.sum()),
                paired_targets_and_eligibility_identical=True, used_to_refit_or_select_models=False)
            path = report/"interim_individual_cv.json"
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
            print(json.dumps(dict(family=folder, individual_cv={k:v["macro_plant_wape_pct"] for k,v in results.items()}), ensure_ascii=False))


if __name__ == "__main__":
    main()
