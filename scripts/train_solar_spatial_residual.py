"""Ver7 development: many new all-input/topic/spatial OOF-error experts.

Settings are selected on 2025 only. 2026 is a known retrospective comparison,
not a new blind test. Source rows, quality exclusions and scoring cohort stay
identical to Ver6. Failed candidates are excluded from the final pool, but the
experiment evidence is retained rather than deleted.
"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from threadpoolctl import threadpool_limits

from scripts.solar_dataset import save_json
from scripts.solar_evaluation_cohort import evaluation_cohort
from scripts.solar_spatial_residual import SpatialResidualExpert
from scripts.solar_validation import quarter_windows, macro_wape, past_unit_scales

SOURCE = Path("artifacts/jma_gfs_history_v5")
OUT = Path("artifacts/jma_gfs_spatial_v7")
REPORT = Path("docs/reports/jma_gfs_spatial_v7")


def specs():
    result = []
    for topic, title in [("all", "전체입력"), ("radiation", "일사물리"),
                         ("thermal", "온도바람효율"), ("history", "발전상태"),
                         ("disagreement", "예보불일치")]:
        for leaves in (15, 31):
            result.append(dict(name=f"{title}_오차보정_LightGBM_L{leaves}",
                family="lightgbm", topic=topic, sharing="global", leaves=leaves))
    for family, title in [("xgboost", "XGBoost"), ("catboost", "CatBoost"),
                          ("extra", "ExtraTrees"), ("ridge", "Ridge"), ("mlp", "MLP")]:
        result.append(dict(name=f"전체입력_오차보정_{title}", family=family, topic="all",
            sharing="global", maximum_rows=100000 if family in {"extra", "mlp"} else 220000))
    for topic, title in [("all", "전체입력"), ("history", "발전상태")]:
        result.append(dict(name=f"발전소개별_{title}_오차보정_LightGBM", topic=topic,
            family="lightgbm", sharing="local", leaves=15, min_leaf=40))
    for radius in (50., 150.):
        for correlation in (-2., .3, .6):
            title = "거리만" if correlation < -1 else f"오차상관{correlation}"
            result.append(dict(name=f"지역{radius:g}km_{title}_오차공유_LightGBM",
                family="lightgbm", topic="all", sharing="region", leaves=15,
                max_km=radius, correlation=correlation, min_leaf=70))
    return result


def load():
    plan = json.loads((SOURCE/"plan.json").read_text(encoding="utf8"))
    columns = json.loads(Path("docs/reports/ver5_error_audit/rolling_wape_blend_initial_90.json").read_text(encoding="utf8"))["expert_indices"]
    f = pd.read_parquet(SOURCE/"snapshot/dataset.parquet", columns=["scope_id", "target_start",
        "generation_raw", "latitude", "longitude", "source", "name"])
    f = f.loc[~f.scope_id.isin(plan["source_quality_exclusions"])].reset_index(drop=True)
    eligibility, cohort = evaluation_cohort(f)
    idx = np.concatenate([np.flatnonzero((f.target_start >= a) & (f.target_start < b))
        for a, b in quarter_windows("2024-01-01")])
    P = np.column_stack([np.concatenate([np.load(SOURCE/"cv"/f"expert{i}_fold{k}.npz")["predictions"]
        for k in range(12)]) for i in columns])
    if len(P) != len(idx):
        raise ValueError("OOF rows do not match original chronology")
    P[~np.isfinite(past_unit_scales(f, idx, {}))] = 0.
    # Use every numeric weather/history variable. Plant one-hot is regenerated
    # from supplied past plants by global experts, avoiding unneeded RAM.
    feature_columns = [c for c in pq.read_schema(SOURCE/"features.parquet").names
        if not c.startswith("plant_")]
    X = pd.read_parquet(SOURCE/"features.parquet", columns=feature_columns).iloc[idx].reset_index(drop=True)
    sites = f.groupby("scope_id").agg(name=("name", "first"), source=("source", "first"),
        actual_start=("target_start", "min"), actual_end=("target_start", "max"),
        observed_hours=("target_start", "size"))
    sites.to_csv(REPORT/"plant_training_periods.csv", encoding="utf-8-sig")
    inventory = json.loads((SOURCE/"quality_inventory.json").read_text(encoding="utf8"))
    excluded = {d["scope_id"] for d in inventory if d["excluded"]}
    if excluded != set(plan["source_quality_exclusions"]):
        raise ValueError("QC exclusion list differs from frozen experiment")
    # Verify actual cached expert train/validation boundaries, not only plan text.
    boundary_checks = []
    for i in columns:
        for k in range(12):
            d = json.loads((SOURCE/"cv"/f"expert{i}_fold{k}.json").read_text(encoding="utf8"))
            gap = (pd.Timestamp(d["validation_start"])-pd.Timestamp(d["train_end"])).total_seconds()/3600
            if gap < 48:
                raise ValueError("Base expert training enters validation embargo")
            boundary_checks.append(gap)
    save_json(REPORT/"data_audit.json", dict(source_plants=len(inventory), excluded_plants=len(excluded),
        excluded_reasons=dict(Counter(d["reason"] for d in inventory if d["excluded"])),
        retained_plants=f.scope_id.nunique(), retained_rows=len(f),
        requested_start="2022-01-01", requested_end_inclusive="2026-10-31",
        observed_first=str(f.target_start.min()), observed_last=str(f.target_start.max()),
        cached_base_boundary_checks=len(boundary_checks), minimum_base_embargo_hours=min(boundary_checks),
        residual_label_embargo_hours=96, original_cohort_unchanged=True,
        feature_count=len(feature_columns), snapshot_sha256=json.loads((SOURCE/"snapshot/snapshot.json").read_text(encoding="utf8"))["sha256"]))
    save_json(REPORT/"evaluation_cohort.json", cohort)
    return f.iloc[idx].reset_index(drop=True), X, P, eligibility[idx], columns, plan


def score(frame, predictions, eligible, rows):
    accepted = rows[eligible[rows]]
    return macro_wape(frame.scope_id.to_numpy()[accepted], frame.generation_raw.to_numpy()[accepted],
        predictions[accepted], frame.target_start.iloc[accepted])


def train_period(frame, start, days):
    cutoff = pd.Timestamp(start)-pd.Timedelta(hours=96)
    return np.flatnonzero((frame.target_start < cutoff) &
        (frame.target_start >= cutoff-pd.Timedelta(days=days)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection-only", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    REPORT.mkdir(parents=True, exist_ok=True)
    configurations = specs()
    # Predeclare every search setting before reading comparison-year outcomes.
    source_digest = hashlib.sha256((Path(__file__).read_bytes()+
        Path("scripts/solar_spatial_residual.py").read_bytes()+
        (SOURCE/"snapshot/snapshot.json").read_bytes()+
        (SOURCE/"cv/expert13_fold11.json").read_bytes()+
        json.dumps(configurations, sort_keys=True).encode())).hexdigest()
    save_json(REPORT/"experiment_protocol.json", dict(family="Ver7", configurations=configurations,
        correction_strengths=[0., .25, .5, 1.], rolling_training_days=[365, 730],
        settings_selection_year=2025, retrospective_comparison_year=2026,
        unchanged_target_less_than_wape_pct=10., source_signature=source_digest,
        fresh_blind_test=False, spatial_membership_uses_only_past_OOF_errors=True,
        full_base_training="Reuse 10 frozen base experts fitted on all 2022-01-01 through 2026-10-31 retained rows",
        final_residual_training="OOF rows only; never in-sample fitted-base residuals",
        hyperparameter_validation="four chronological 2025 quarters; 96h residual-label embargo",
        deletion_policy="Reject non-improving models from final pool; preserve audit records and existing versions"))
    frame, X, P, eligible, columns, plan = load()
    baseline = P.mean(axis=1)
    y = frame.generation_raw.to_numpy()
    times = frame.target_start
    selection = np.flatnonzero((times >= pd.Timestamp("2025-01-01", tz="Asia/Seoul")) &
        (times < pd.Timestamp("2026-01-01", tz="Asia/Seoul")))
    evaluate = np.flatnonzero(times >= pd.Timestamp("2026-01-01", tz="Asia/Seoul"))
    baseline_selection = score(frame, baseline, eligible, selection)
    baseline_evaluation = score(frame, baseline, eligible, evaluate)
    # An oracle can diagnose whether same-expert convex mixtures are expressive
    # enough. It is deliberately labelled non-deployable; never a model score.
    oracle = np.clip(y, P.min(axis=1), P.max(axis=1))
    save_json(REPORT/"expressiveness_audit.json", dict(equal_mean_cv_2026=baseline_evaluation,
        illegal_target_aware_convex_hull_oracle=score(frame, oracle, eligible, evaluate),
        oracle_is_not_a_model=True, oracle_uses_future_truth=True,
        interpretation="Even an ideal convex mixture cannot predict beyond all base expert outputs. This diagnoses the need for new experts or additive correction, never certifies achievable accuracy."))
    candidates = []
    def fit_fold(spec, start, days):
        key = f"{spec['name']}_{days}_{start.date()}"
        safe = hashlib.sha256(key.encode()).hexdigest()[:20]
        path = OUT/f"fold_{safe}.npz"
        rows = np.flatnonzero((times >= start) & (times < start+pd.DateOffset(months=3)))
        if path.exists():
            cached = np.load(path)
            if str(cached["signature"]) == source_digest and np.array_equal(cached["rows"], rows):
                return rows, cached["delta"]
        train = train_period(frame, start, days)
        if not len(train) or times.iloc[train].max() >= start-pd.Timedelta(hours=96):
            raise ValueError("No causal residual training history")
        model = SpatialResidualExpert(spec).fit(X.iloc[train], P[train], frame.iloc[train])
        delta = model.predict(X.iloc[rows], P[rows], frame.scope_id.to_numpy()[rows])
        np.savez_compressed(path, rows=rows, delta=delta, signature=source_digest)
        save_json(OUT/f"fold_{safe}.json", dict(spec=spec, window_days=days,
            validation_start=str(start), training_end=model.training_end,
            training_rows=model.training_rows, fitted_global_rows=model.fitted_rows_global,
            coherent_regions=model.group_audit, fitted_child_models=len(model.children)))
        print(json.dumps(dict(stage="fold", model=spec["name"], year=start.year,
            quarter=start.quarter, days=days, training_rows=len(train)), ensure_ascii=False), flush=True)
        return rows, delta

    # Broad comparisons use 365d. 730d is compared for the two strongest 2025
    # model families afterwards, without looking at 2026 results.
    def select_spec(spec, days):
        delta = np.zeros(len(frame))
        for start in pd.date_range("2025-01-01", "2025-10-01", freq="QS", tz="Asia/Seoul"):
            rows, values = fit_fold(spec, start, days)
            delta[rows] = values
        trials = []
        for strength in (.25, .5, 1.):
            predicted = np.maximum(baseline+strength*delta, 0.)
            predicted[X.solar_elevation.to_numpy() < -6] = 0.
            metric = score(frame, predicted, eligible, selection)
            trials.append(dict(spec=spec, days=days, strength=strength,
                selection_wape_pct=metric["macro_plant_wape_pct"]))
        best = min(trials, key=lambda item:item["selection_wape_pct"])
        candidates.extend(trials)
        save_json(REPORT/"selection_progress.json", dict(status="selection", candidates=candidates,
            baseline_selection_wape_pct=baseline_selection["macro_plant_wape_pct"]))
        print(json.dumps(dict(stage="candidate", name=spec["name"], days=days,
            best_selection_wape_pct=best["selection_wape_pct"], strength=best["strength"]), ensure_ascii=False), flush=True)
        return best

    with threadpool_limits(limits=4):
        leaders = [select_spec(spec, 365) for spec in configurations]
        leaders.sort(key=lambda item:item["selection_wape_pct"])
        for item in leaders[:2]:
            leaders.append(select_spec(item["spec"], 730))
        leaders.sort(key=lambda item:item["selection_wape_pct"])
        chosen = leaders[:3]
        # Freeze decision before any comparison-year model is trained/scored.
        save_json(REPORT/"selection.json", dict(selected=chosen, candidates=candidates,
            baseline_selection_wape_pct=baseline_selection["macro_plant_wape_pct"],
            rejected_from_final_pool=[s["name"] for s in configurations if s["name"] not in
                {c["spec"]["name"] for c in chosen}], signature=source_digest))
        if args.selection_only:
            return
        records = {}
        table = frame.iloc[evaluate][["scope_id", "target_start", "generation_raw"]].copy()
        table["evaluation_eligible"] = eligible[evaluate]
        for j, config in enumerate(chosen):
            version = f"Ver7_{j+1}"
            delta = np.zeros(len(frame))
            for start in pd.date_range("2026-01-01", "2026-10-01", freq="QS", tz="Asia/Seoul"):
                rows, values = fit_fold(config["spec"], start, config["days"])
                delta[rows] = values
            prediction = np.maximum(baseline+config["strength"]*delta, 0.)
            prediction[X.solar_elevation.to_numpy() < -6] = 0.
            records[version] = dict(config=config, cv=score(frame, prediction, eligible, evaluate))
            table[version] = prediction[evaluate]
            print(json.dumps(dict(stage="comparison", version=version,
                wape=records[version]["cv"]["macro_plant_wape_pct"])), flush=True)
        table.to_parquet(OUT/"cv_predictions.parquet", index=False)
        save_json(REPORT/"evaluation.json", dict(final_models=records,
            equal_mean_baseline=baseline_evaluation, original_best_ver6_2_wape_pct=26.5233156064,
            scored_rows=int(eligible[evaluate].sum()), expert_indices=columns,
            no_new_blind_test=True, primary_metric="arithmetic mean of per-plant WAPE percent",
            target_less_than_pct=10., quality_exclusions=plan["source_quality_exclusions"]))
        save_json(OUT/"progress.json", dict(stage="comparison_completed", model_count=len(configurations),
            selected=chosen, cv={k:v["cv"]["macro_plant_wape_pct"] for k,v in records.items()}))


if __name__ == "__main__":
    main()
