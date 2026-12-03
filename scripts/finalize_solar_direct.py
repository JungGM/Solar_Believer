"""Build and verify new-only / mixed conditional ensembles from direct experts."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import shutil
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from threadpoolctl import threadpool_limits

from scripts.solar_context_ensemble import ContextErrorTables, PhysicalEnsembleModel, error_profiles
from scripts.solar_dataset import save_json
from scripts.solar_validation import macro_wape
from scripts.train_solar_direct import SOURCE, OUT, REPORT, load

VERSIONS = ("Ver8_1", "Ver8_2")
CONTROL_ROOT = None


def read(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def json_params(params):
    """Record actual estimator parameters without illegal JSON NaN literals."""
    if isinstance(params, dict):
        return {str(k):json_params(v) for k,v in params.items()}
    if isinstance(params, (list, tuple)):
        return [json_params(v) for v in params]
    if isinstance(params, (float, np.floating)) and not np.isfinite(params):
        return str(params)
    if isinstance(params, np.integer):
        return int(params)
    return params


def prepare():
    f, full_X, eligible, cohort, plan = load()
    raw = np.load(OUT/"selected_oof.npz")
    indices = raw["indices"]
    new_P = raw["predictions"]
    selection = read(REPORT/"selection.json")
    new_names = [item["spec"]["name"] for item in selection["selected"]]
    old_columns = read("docs/reports/ver5_error_audit/rolling_wape_blend_initial_90.json")["expert_indices"]
    old_P = np.column_stack([np.concatenate([np.load(SOURCE/"cv"/f"expert{i}_fold{k}.npz")["predictions"]
        for k in range(12)]) for i in old_columns])
    from scripts.solar_validation import past_unit_scales
    old_P[~np.isfinite(past_unit_scales(f, indices, {}))] = 0.
    old_names = [plan["specs"][i]["name"] for i in old_columns]
    if CONTROL_ROOT is not None:
        previous = np.load(CONTROL_ROOT/"selected_oof.npz")
        if not np.array_equal(previous["indices"], indices):
            raise ValueError("Direct and neural OOF target rows differ")
        previous_selection = read(Path("docs/reports")/CONTROL_ROOT.name/"selection.json")
        previous_names = [item["spec"]["name"] for item in previous_selection["selected"]]
        old_P = np.column_stack([previous["predictions"], old_P])
        old_names = previous_names+old_names
        old_columns = old_names  # Named control positions, not original source indices.
    frame, X = f.iloc[indices].reset_index(drop=True), full_X.iloc[indices].reset_index(drop=True)
    del f, full_X
    y, plants, times = frame.generation_raw.to_numpy(), frame.scope_id.to_numpy(), frame.target_start
    eligible = eligible[indices]
    cv_rows = np.flatnonzero(times >= pd.Timestamp("2026-01-01", tz="Asia/Seoul"))
    selection_rows = np.flatnonzero((times >= pd.Timestamp("2025-01-01", tz="Asia/Seoul")) &
        (times < pd.Timestamp("2026-01-01", tz="Asia/Seoul")))
    configurations = [(mode, shrink) for mode in ("global",)+ContextErrorTables.MODES
        for shrink in ((0.,) if mode == "global" else (100., 500., 2000.))]
    save_json(REPORT/"ensemble_protocol.json", dict(model_families=["new_direct_only", "new_plus_old"],
        meta_settings=configurations, window_days=365, selection_year=2025,
        cv_year=2026, label_embargo_hours=96, quarterly_meta_refresh=True,
        final_weight_origin="2026-11-01", final_weights_frozen=True,
        primary_metric="same equal-plant WAPE, same 2026 evaluation rows as Ver6"))
    table = frame.iloc[cv_rows][["scope_id", "target_start", "generation_raw"]].copy()
    table["evaluation_eligible"] = eligible[cv_rows]
    results, choices = {}, {}
    for version, P, names in [(VERSIONS[0], new_P, new_names),
                             (VERSIONS[1], np.column_stack([new_P, old_P]), new_names+old_names)]:
        def metric(rows, predictions):
            use = eligible[rows]
            return macro_wape(plants[rows][use], y[rows][use], predictions[use], times.iloc[rows[use]])
        def history(start):
            cutoff = pd.Timestamp(start)-pd.Timedelta(hours=96)
            return np.flatnonzero((times < cutoff) & (times >= cutoff-pd.Timedelta(days=365)))
        predicted = {config: np.zeros(len(frame)) for config in configurations}
        for start in pd.date_range("2025-01-01", "2025-10-01", freq="QS", tz="Asia/Seoul"):
            rows = np.flatnonzero((times >= start) & (times < start+pd.DateOffset(months=3)))
            train = history(start)
            tables = ContextErrorTables().fit(P, y, plants, X, train)
            for mode, shrink in configurations:
                predicted[(mode, shrink)][rows] = tables.predict(P[rows], plants[rows], X.iloc[rows], mode, shrink)
        trials = [dict(mode=mode, shrink=shrink,
            wape_pct=metric(selection_rows, predicted[(mode, shrink)][selection_rows])["macro_plant_wape_pct"])
            for mode, shrink in configurations]
        best = min(trials, key=lambda item:item["wape_pct"])
        choices[version] = dict(best=best, candidates=trials, names=names)
        # Freeze selected mode and shrinkage before comparison-year scoring.
        save_json(REPORT/"ensemble_selection.json", choices)
        prediction = np.zeros(len(frame))
        for start in pd.date_range("2026-01-01", "2026-10-01", freq="QS", tz="Asia/Seoul"):
            rows = np.flatnonzero((times >= start) & (times < start+pd.DateOffset(months=3)))
            train = history(start)
            tables = ContextErrorTables().fit(P, y, plants, X, train)
            prediction[rows] = tables.predict(P[rows], plants[rows], X.iloc[rows], best["mode"], best["shrink"])
        results[version] = metric(cv_rows, prediction[cv_rows])
        table[version] = prediction[cv_rows]
        final_rows = history(pd.Timestamp("2026-11-01", tz="Asia/Seoul"))
        final = ContextErrorTables().fit(P, y, plants, X, final_rows, full=True)
        joblib.dump(final, OUT/f"{version}_tables.joblib", compress=3)
        print(json.dumps(dict(stage="meta", version=version, settings=best,
            cv_wape_pct=results[version]["macro_plant_wape_pct"])), flush=True)
    table.to_parquet(OUT/"cv_final_predictions.parquet", index=False)
    # Same actual keys/cohort: never gain a better score by silently dropping rows.
    old = pd.read_parquet("artifacts/jma_gfs_wape_v6/cv_final_predictions.parquet")
    keys = ["scope_id", "target_start", "generation_raw", "evaluation_eligible"]
    pd.testing.assert_frame_equal(old[keys].sort_values(keys[:2]).reset_index(drop=True),
        table[keys].sort_values(keys[:2]).reset_index(drop=True))
    save_json(REPORT/"error_condition_profiles.json", error_profiles(frame.iloc[cv_rows].reset_index(drop=True),
        X.iloc[cv_rows].reset_index(drop=True), np.column_stack([new_P, old_P])[cv_rows], new_names+old_names,
        eligible[cv_rows]))
    evaluation = dict(final_models=results, selected_from_2025_cv=min(choices, key=lambda v:choices[v]["best"]["wape_pct"]),
        final_training_range=["2022-01-01", "2026-10-31"], final_training_rows=2110450,
        retained_plants=88, excluded_plants=26, scored_rows=int(eligible[cv_rows].sum()),
        primary_metric="arithmetic mean of per-plant WAPE percent", target_less_than_pct=10.,
        paired_cv_targets_identical=True, selection_uses_only_2025=True, fresh_blind_test=False,
        final_weight_origin="2026-11-01", monthly_or_quarterly_future_refit_required=True,
        old_best_ver6_2_wape_pct=26.5233156064)
    save_json(REPORT/"evaluation.json", evaluation)
    save_json(OUT/"meta_complete.json", dict(choices=choices, evaluation=evaluation,
        old_columns=old_columns, new_names=new_names, excluded=plan["source_quality_exclusions"],
        feature_names=pq.read_schema(SOURCE/"features.parquet").names))


def assemble():
    meta = read(OUT/"meta_complete.json")
    complete = read(OUT/"experts_complete.json")
    if not complete.get("verified_full_rows", complete.get("full_rows_verified", False)):
        raise ValueError("Final raw experts have not fitted all normal rows")
    count = complete.get("full_expert_count", complete.get("full_experts"))
    new = [joblib.load(OUT/f"full_expert{i}.joblib") for i in range(count)]
    old_path = CONTROL_ROOT/"Ver8_2.joblib" if CONTROL_ROOT is not None else Path("artifacts/jma_gfs_wape_v6/Ver6_2.joblib")
    old = joblib.load(old_path)
    controls = list(old.experts.values()) if isinstance(old.experts, dict) else old.experts
    if any(e.training_rows != 2110450 for e in [*new, *controls]):
        raise ValueError("An expert did not use the full retained historical dataset")
    if len(meta["old_columns"]) != len(controls):
        raise ValueError("Old expert columns misaligned")
    versions = list(VERSIONS)
    architecture_path = Path("docs/reports")/CONTROL_ROOT.name/"fitted_architecture.json" if CONTROL_ROOT is not None else Path("docs/reports/jma_gfs_wape_v6/fitted_architecture.json")
    architecture = read(architecture_path)
    old_arch = next(record for record in architecture if record["version"] == ("Ver8_2" if CONTROL_ROOT is not None else "Ver6_2"))
    records, hashes = [], {}
    for version in versions:
        choice = meta["choices"][version]
        experts = new if version == VERSIONS[0] else [*new, *controls]
        tables = joblib.load(OUT/f"{version}_tables.joblib")
        model = PhysicalEnsembleModel(version, experts, choice["names"], meta["feature_names"],
            meta["excluded"], tables, choice["best"]["mode"], choice["best"]["shrink"])
        path = OUT/f"{version}.joblib"
        joblib.dump(model, path, compress=3)
        hashes[version] = hashlib.sha256(path.read_bytes()).hexdigest()
        descriptions = []
        for i, expert in enumerate(new):
            if hasattr(expert, "weights_numpy"):
                parameters = dict(architecture=expert.spec["architecture"], width=expert.spec["width"],
                    epochs=expert.epochs, static_tensor_features=expert.static_count, sequence_steps=7,
                    sequence_channels=15, plant_embedding=12, optimizer="AdamW basic GPU tensor operations",
                    parameter_count=sum(v.size for v in expert.weights_numpy.values()))
                spec = dict(expert.spec, family=expert.spec["architecture"], topic="all_weather_history_sequence")
            else:
                estimator = next(iter(expert.models.values())).model if hasattr(expert, "models") else expert.model
                parameters, spec = json_params(estimator.get_params()), expert.spec
            item = dict(name=expert.spec["name"], spec=spec, params=parameters,
                training_rows=expert.training_rows, fitted_rows=expert.fitted_rows,
                training_start=expert.training_start, training_end=expert.training_end,
                per_plant_model_count=len(expert.models) if hasattr(expert, "models") else 1,
                old_model_predictions_used_as_inputs=False)
            if hasattr(expert, "columns"):
                item["input_features"] = expert.columns
                if hasattr(expert, "weights_numpy"):
                    item["neural_parameter_shapes"] = {name:list(value.shape) for name,value in expert.weights_numpy.items()}
                    item["preprocessing"] = dict(static_columns=expert.columns,
                        mean=expert.mean.tolist(), std=expert.std.tolist(), own_plant_p99=expert.scales,
                        static_missing_indicators=True, irregular_sequence_missing_indicators=True)
            else:
                item["input_features_by_plant"] = {p:m.columns for p,m in expert.models.items()}
            descriptions.append(item)
        if version == VERSIONS[1]:
            descriptions.extend(old_arch["experts"])
        records.append(dict(version=version, sha256=hashes[version], experts=descriptions,
            meta_weight_method="conditional_error_lad", mode=model.mode, shrink=model.shrink,
            output_equation="max(0, sum(nonnegative conditional expert weight * direct expert prediction)); solar-night=0",
            stack_input_features=["scope_id", "forecast cloud", "solar elevation", "forecast disagreement", "past zero fraction"],
            weight_tables=dict(global_weights=dict(zip(model.names, map(float, tables.global_weights))),
                conditional_tables={key:dict(rows=count, weights=dict(zip(model.names, map(float, w))))
                    for key,(w,count) in tables.tables.get(model.mode, {}).items()},
                final_full_row_refinement=tables.audit)))
    save_json(REPORT/"fitted_architecture.json", records)
    save_json(OUT/"assembled.json", dict(versions=versions, artifact_sha256=hashes))
    (OUT/"snapshot").mkdir(exist_ok=True)
    for name in ("dataset.parquet", "snapshot.json"):
        if not (OUT/"snapshot"/name).exists():
            shutil.copy2(SOURCE/"snapshot"/name, OUT/"snapshot"/name)
    (OUT/"forward_validation").mkdir(exist_ok=True)
    for name in ("history_warmup.parquet", "history_warmup.json"):
        shutil.copy2(SOURCE/"forward_validation"/name, OUT/"forward_validation"/name)


def verify():
    from scripts.solar_forward_validation import score_forward
    previous = read("artifacts/jma_gfs_wape_v6/evaluation.json")["forward_evaluation"]
    frame = pd.read_parquet(SOURCE/"forward_validation/forecasts.parquet")
    actual = pd.read_parquet(SOURCE/"forward_validation/actual.parquet")
    first = pd.Timestamp("2026-11-03", tz="Asia/Seoul")
    last = pd.Timestamp("2026-11-29", tz="Asia/Seoul")
    forward = score_forward(OUT, REPORT, frame, actual,
        (previous["db_snapshot_at"], previous["db_transaction_snapshot"]), first, last,
        tuple(VERSIONS), SOURCE/"forward_validation/actual.parquet")
    old = pd.read_parquet("artifacts/jma_gfs_wape_v6/forward_validation/matched_predictions.parquet")
    new = pd.read_parquet(OUT/"forward_validation/matched_predictions.parquet")
    keys = ["scope_id", "target_start", "generation_raw", "evaluation_eligible"]
    pd.testing.assert_frame_equal(old[keys].sort_values(keys[:2]).reset_index(drop=True),
        new[keys].sort_values(keys[:2]).reset_index(drop=True))
    from scripts.solar_history_models import predict_with_frozen_training_history
    warmup = pd.read_parquet(SOURCE/"forward_validation/history_warmup.parquet")
    history = pd.concat([warmup, actual], ignore_index=True)
    sample = frame.loc[frame.target_start < first+pd.Timedelta(days=1)].reset_index(drop=True)
    profiles = {}
    for version in VERSIONS:
        model = joblib.load(OUT/f"{version}.joblib")
        values, weights = predict_with_frozen_training_history(model, sample, OUT, extra_history=history)
        chosen = np.arange(0, len(sample), 7)
        small, small_w = predict_with_frozen_training_history(model, sample.iloc[chosen].reset_index(drop=True), OUT, extra_history=history)
        np.testing.assert_allclose(values.prediction_raw.to_numpy()[chosen], small.prediction_raw, rtol=1e-5, atol=1e-5)
        np.testing.assert_allclose(weights.to_numpy()[chosen], small_w.to_numpy(), rtol=1e-6, atol=1e-6)
        np.testing.assert_allclose(weights.sum(axis=1), 1., rtol=0, atol=1e-6)
        if not np.isfinite(values.prediction_raw).all() or (values.prediction_raw < 0).any() or (weights.to_numpy() < 0).any():
            raise ValueError("Invalid reloaded final artifact inference")
        daylight = sample.target_start.dt.tz_convert("Asia/Seoul").dt.hour.between(7, 17).to_numpy()
        profiles[version] = dict(forecast_date="2026-11-03", plants=sample.scope_id.nunique(), rows=len(sample),
            daylight_mean_weights=weights.loc[daylight].mean().to_dict(),
            note="07-17 KST sample mean; conditional weights vary by input, not one permanent percentage")
    evaluation = read(REPORT/"evaluation.json")
    evaluation.update(forward_evaluation=forward, paired_november_targets_identical=True)
    save_json(REPORT/"evaluation.json", evaluation)
    save_json(REPORT/"final_artifact_weight_profiles.json", profiles)
    verification = dict(final_artifact_inference_verified=True, reloaded_models_verified=True,
        batch_invariance_verified=True, finite_nonnegative_predictions=True, unit_sum_nonnegative_weights=True,
        paired_cv_targets_identical=True, paired_november_targets_identical=True,
        actual_source_availability_historically_verified=False)
    save_json(REPORT/"verification.json", verification)
    marker = read(OUT/"assembled.json")
    marker.update(verified=True, completed_at=datetime.now(timezone.utc).isoformat())
    save_json(OUT/"experiment_complete.json", marker)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wait", action="store_true")
    args = parser.parse_args()
    if args.wait:
        # The following JSON is created AFTER the compressed OOF archive is
        # closed. Existence of a large archive alone does not mean it is ready.
        while not (REPORT/"individual_evaluation.json").exists():
            time.sleep(15)
    with threadpool_limits(limits=3):
        prepare()
        if args.wait:
            while not (OUT/"experts_complete.json").exists():
                time.sleep(15)
        assemble()
        verify()


if __name__ == "__main__":
    main()
