"""Train NEW physical/topic/all-input experts, without any old model outputs.

Same 2026 chronological CV and source cohort as Ver6. All 2022--October 2026
retained rows are used by final fits; sampling is confined to candidate search.
"""
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from threadpoolctl import threadpool_limits

from scripts.solar_dataset import save_json
from scripts.solar_evaluation_cohort import evaluation_cohort
from scripts.solar_physical_experts import PhysicalDirectExpert, LocalPhysicalDirectExpert
from scripts.solar_validation import quarter_windows, macro_wape

SOURCE = Path("artifacts/jma_gfs_history_v5")
OUT = Path("artifacts/jma_gfs_direct_v8")
REPORT = Path("docs/reports/jma_gfs_direct_v8")


def configurations():
    specs = []
    for leaves in (31, 63, 127):
        for response in ("raw", "clear_ratio"):
            specs.append(dict(name=f"전체입력_직접예측_LightGBM_L{leaves}_{response}",
                family="lightgbm", topic="all", leaves=leaves, response=response))
    for topic, title in [("radiation", "일사구름물리"), ("thermal", "온도바람효율"),
                         ("history", "발전상태이력"), ("disagreement", "예보차이변동")]:
        specs.append(dict(name=f"{title}_직접예측_LightGBM", family="lightgbm", topic=topic, leaves=63))
    for topic, title in [("all", "전체입력"), ("radiation", "일사물리"), ("history", "발전이력")]:
        for q in (.35, .65):
            specs.append(dict(name=f"{title}_직접예측_Q{int(q*100)}_LightGBM", family="lightgbm",
                topic=topic, leaves=63, quantile=q))
    for family in ("xgboost", "catboost"):
        specs.append(dict(name=f"전체입력_직접예측_{family}", family=family, topic="all"))
    for response, q in [("raw", None), ("clear_ratio", None), ("raw", .35), ("raw", .65)]:
        spec = dict(name=f"발전소개별_직접예측_{response}_Q{q}_LightGBM", family="lightgbm",
            topic="all", leaves=15, local=True, min_leaf=20, response=response, iterations=400)
        if q is not None:
            spec["quantile"] = q
        specs.append(spec)
    return specs


def load():
    plan = json.loads((SOURCE/"plan.json").read_text(encoding="utf8"))
    f = pd.read_parquet(SOURCE/"snapshot/dataset.parquet", columns=["scope_id", "target_start",
        "generation_raw", "latitude", "longitude"])
    f = f.loc[~f.scope_id.isin(plan["source_quality_exclusions"])].reset_index(drop=True)
    names = [c for c in pq.read_schema(SOURCE/"features.parquet").names if not c.startswith("plant_")]
    X = pd.read_parquet(SOURCE/"features.parquet", columns=names)
    assert len(X) == len(f) == 2110450
    eligible, cohort = evaluation_cohort(f)
    return f, X, eligible, cohort, plan


def model_for(spec, full=False):
    cls = LocalPhysicalDirectExpert if spec.get("local") else PhysicalDirectExpert
    return cls(spec, threads=4, maximum_rows=0 if full or spec.get("local") else 150000)


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    REPORT.mkdir(parents=True, exist_ok=True)
    specs = configurations()
    digest = hashlib.sha256(Path(__file__).read_bytes()+Path("scripts/solar_physical_experts.py").read_bytes()+
        Path("scripts/solar_spatial_residual.py").read_bytes()+(SOURCE/"snapshot/snapshot.json").read_bytes()).hexdigest()
    save_json(REPORT/"protocol.json", dict(configurations=specs, final_training_range=["2022-01-01", "2026-10-31"],
        old_model_predictions_used_as_inputs=False, final_training_row_limit=None,
        tuning_maximum_global_rows=150000, tuning_local_rows="all supplied own-plant rows",
        selection_year=2025, comparison_year=2026, source_signature=digest,
        minimum_label_embargo_hours=96, unchanged_primary_score="equal-plant WAPE percent",
        original_evaluation_population_unchanged=True, fresh_blind_test=False))
    f, X, eligible, cohort, plan = load()
    save_json(REPORT/"evaluation_cohort.json", cohort)
    times = f.target_start
    y, plants = f.generation_raw.to_numpy(), f.scope_id.to_numpy()
    select_rows = np.flatnonzero((times >= pd.Timestamp("2025-01-01", tz="Asia/Seoul")) &
        (times < pd.Timestamp("2026-01-01", tz="Asia/Seoul")))
    def metric(rows, values):
        use = eligible[rows]
        return macro_wape(plants[rows][use], y[rows][use], values[use], times.iloc[rows[use]])
    def fold(spec, k):
        a, b = quarter_windows("2024-01-01")[k]
        path = OUT/f"{spec['name']}_fold{k}.npz"
        valid = np.flatnonzero((times >= a) & (times < b))
        if path.exists():
            cache = np.load(path)
            if str(cache["signature"]) == digest and np.array_equal(cache["indices"], valid):
                return valid, cache["predictions"]
        train = np.flatnonzero(times < a-pd.Timedelta(hours=96))
        model = model_for(spec).fit(X.iloc[train], y[train], plants[train], times.iloc[train])
        values = model.predict(X.iloc[valid], plants[valid])
        if not np.isfinite(values).all() or (values < 0).any():
            raise ValueError("Invalid direct expert forecast")
        np.savez_compressed(path, indices=valid, predictions=values, signature=digest)
        save_json(OUT/f"{spec['name']}_fold{k}.json", dict(spec=spec, training_start=model.training_start,
            training_end=model.training_end, training_rows=model.training_rows,
            fitted_rows=model.fitted_rows, validation_start=str(a), validation_end_exclusive=str(b),
            source_signature=digest))
        print(json.dumps(dict(stage="fold", name=spec["name"], year=a.year, quarter=a.quarter,
            training_rows=len(train), fitted_rows=model.fitted_rows), ensure_ascii=False), flush=True)
        return valid, values
    candidates = []
    with threadpool_limits(limits=4):
        for spec in specs:
            chunks = [fold(spec, k) for k in range(4, 8)]
            rows = np.concatenate([v[0] for v in chunks])
            values = np.concatenate([v[1] for v in chunks])
            if not np.array_equal(rows, select_rows):
                raise ValueError("Selection rows differ between experts")
            result = metric(rows, values)
            candidates.append(dict(spec=spec, selection=result))
            save_json(REPORT/"selection_progress.json", dict(candidates=candidates, completed=len(candidates), total=len(specs)))
            print(json.dumps(dict(stage="candidate", name=spec["name"], selection_wape_pct=result["macro_plant_wape_pct"]), ensure_ascii=False), flush=True)
        candidates.sort(key=lambda item:item["selection"]["macro_plant_wape_pct"])
        # Three strongest general/accuracy candidates plus qualified specialists
        # and both bias directions. All decisions use 2025, before 2026 scoring.
        selected = candidates[:3]
        accuracy_limit = candidates[0]["selection"]["macro_plant_wape_pct"]*1.35
        for predicate in (lambda s:s.get("quantile") == .35, lambda s:s.get("quantile") == .65,
                          lambda s:s.get("local", False), lambda s:s["topic"] != "all"):
            optional = next((item for item in candidates if predicate(item["spec"]) and
                item["selection"]["macro_plant_wape_pct"] <= accuracy_limit), None)
            if optional and optional not in selected:
                selected.append(optional)
        save_json(REPORT/"selection.json", dict(selected=selected, candidates=candidates, signature=digest,
            decision_uses_only_2025=True, rejected_from_final_pool=[v["spec"]["name"] for v in candidates if v not in selected]))
        oof_indices = np.concatenate([np.flatnonzero((times >= a) & (times < b)) for a,b in quarter_windows("2024-01-01")])
        predictions = []
        results = {}
        for item in selected:
            spec = item["spec"]
            chunks = [fold(spec, k) for k in range(12)]
            idx = np.concatenate([v[0] for v in chunks])
            if not np.array_equal(idx, oof_indices):
                raise ValueError("OOF rows misaligned")
            values = np.concatenate([v[1] for v in chunks])
            predictions.append(values)
            valid = times.iloc[idx] >= pd.Timestamp("2026-01-01", tz="Asia/Seoul")
            results[spec["name"]] = metric(idx[valid], values[valid])
            print(json.dumps(dict(stage="cv", name=spec["name"], wape=results[spec["name"]]["macro_plant_wape_pct"]), ensure_ascii=False), flush=True)
        np.savez_compressed(OUT/"selected_oof.npz", indices=oof_indices, predictions=np.column_stack(predictions))
        save_json(REPORT/"individual_evaluation.json", dict(models=results, primary_metric="macro equal-plant WAPE percent",
            selected_using_2025_only=True, source_quality_exclusions=plan["source_quality_exclusions"]))
        # Final experts use every retained row, with no sample limit.
        for j, item in enumerate(selected):
            path = OUT/f"full_expert{j}.joblib"
            receipt = OUT/f"full_expert{j}.json"
            if path.exists() and receipt.exists():
                record = json.loads(receipt.read_text(encoding="utf8"))
                if record.get("signature") == digest and record["training_rows"] == len(f) and record["fitted_rows"] == len(f):
                    continue
            print(json.dumps(dict(stage="full_training", expert=j, name=item["spec"]["name"], rows=len(f))), flush=True)
            model = model_for(item["spec"], full=True).fit(X, y, plants, times)
            if model.training_rows != len(f) or model.fitted_rows != len(f):
                raise ValueError("Final expert did not fit all retained historical rows")
            joblib.dump(model, path, compress=3)
            save_json(receipt, dict(spec=item["spec"], training_rows=model.training_rows, fitted_rows=model.fitted_rows,
                training_start=model.training_start, training_end=model.training_end, signature=digest,
                sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        save_json(OUT/"experts_complete.json", dict(signature=digest, selected=selected,
            final_training_rows=len(f), full_expert_count=len(selected), verified_full_rows=True))


if __name__ == "__main__":
    run()
