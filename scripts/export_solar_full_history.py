"""Publish macro-WAPE experiment evidence, fitted architecture and inference examples."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from scripts.predict_solar_jma import forecast_frame
from scripts.solar_dataset import features, save_json
from scripts.solar_macro_models import SPECS
from scripts.solar_validation import macro_wape, quarter_windows, SEASONS, past_unit_scales
from scripts.solar_error_diversity import error_diversity
from scripts.solar_forward_validation import evaluate_forward
from scripts.solar_capacity_metrics import capacity_contract_audit, macro_capacity_nmae
from scripts.solar_evaluation_cohort import evaluation_cohort


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output")
    parser.add_argument("--destination")
    parser.add_argument("--family", choices=["Ver2", "Ver3", "Ver4", "Ver5", "Ver6"], default="Ver2")
    parser.add_argument("--jma-baseline", default="artifacts/jma_macro_v2")
    args = parser.parse_args()
    specs, versions = SPECS, ("Ver2_1", "Ver2_2")
    feature_builder, forecast_builder = features, forecast_frame
    source_label, folder = "JMA", "jma_macro_v2"
    if args.family in {"Ver3","Ver4","Ver5","Ver6"}:
        from scripts.solar_multinwp_models import MULTI_SPECS
        from scripts.solar_multinwp_data import multi_features, forecast_frame as multi_forecast_frame
        specs, versions = MULTI_SPECS, ("Ver3_1", "Ver3_2")
        feature_builder, forecast_builder = multi_features, multi_forecast_frame
        source_label, folder = "JMA + GFS", "jma_gfs_macro_v3"
        if args.family == "Ver4":
            from scripts.solar_research_models import RESEARCH_SPECS
            specs,versions = RESEARCH_SPECS,("Ver4_1","Ver4_2")
            folder = "jma_gfs_research_v4"
        if args.family in {"Ver5","Ver6"}:
            from scripts.solar_history_models import HISTORY_SPECS
            specs,versions = HISTORY_SPECS,("Ver5_1","Ver5_2")
            source_label,folder = "JMA + GFS + 과거 발전 상태","jma_gfs_history_v5"
    if args.family == "Ver6":
        versions = ("Ver6_1","Ver6_2","Ver6_3")
        source_label,folder = "JMA + GFS + 과거 발전 상태 + WAPE 직접 결합","jma_gfs_wape_v6"
        def frozen_wape_forecasts(first,last,directory):
            frozen = pd.read_parquet("artifacts/jma_gfs_history_v5/forward_validation/forecasts.parquet")
            return frozen.loc[(frozen.target_start>=first)&(frozen.target_start<last)].reset_index(drop=True)
        forecast_builder = frozen_wape_forecasts
    target_pct = 10 if args.family in {"Ver5","Ver6"} else 6
    first_version, second_version = versions[:2]
    period_note = ("JMA 후보는 2023년 최적화 결과를 재사용하고 GFS 신규 후보는 2024년 사계절로 최적화했다. "
        "2024년 OOF는 개발·메타학습 자료이며 독립 평가가 아니다. 2025년 구조 선택, 2026년 1~10월 비교다."
        if args.family in {"Ver3","Ver4","Ver5","Ver6"} else "2023년 네 계절로 최적화, 2024년 OOF로 메타학습, 2025년 구조 선택, 2026년 1~10월 비교다.")
    if args.family == "Ver4":
        period_note = ("기존 24개 모델의 동결 예측·최적화 결과를 비교군으로 재사용하고 신규 16개 후보는 2024년 사계절로 최적화했다. "
            "2024년 OOF 메타학습, 2025년 조합 선택, 2026년 1~10월 및 11월 재평가다. "
            "2026년과 11월 결과는 앞선 개발에서 이미 확인했으므로 새로운 블라인드 시험이 아니다.")
    if args.family in {"Ver5","Ver6"}:
        period_note = ("기존 예보 전용 40개 후보를 보존하고 발전 실적 이력 후보 8개를 2024년 사계절에서 최적화했다. "
            "2024년 OOF 메타학습, 2025년 조합 선택, 2026년 1~10월 및 11월 재평가다. "
            "검증 분기 안에서도 각 목표 시각보다 96시간 이상 오래된 실적만 순차적으로 사용한다. "
            "과거 수집 자료의 실제 당시 입수 시각은 인증되지 않았고 실적이 시간 구간 종료 후 24시간 안에 입수된다는 가정이다. "
            "예보 전용 계열과 입력 조건이 다르며 이미 본 기간이므로 새로운 블라인드 시험이 아니다.")
    if args.family == "Ver6":
        period_note = ("Ver4·Ver5의 전기간 학습 전문가 10개를 재사용하고, 비음수·합 1의 WAPE 직접 최소화 결합을 비교했다. "
            "Ver6_1은 2024년으로 적합·2025년으로 설정 선택 후 2024~2025년 메타 재학습으로 2026년을 검증한다. "
            "Ver6_2는 2025년 월별 검증으로 90/180/365일 창과 축소값을 선택하고, Ver6_3은 30/60일도 추가한 확장 탐색 후보다. 두 월별 후보 모두 2026년에는 각 월 시작 96시간 이전의 OOF와 실측으로만 비중을 갱신한다. "
            "최종 전문가들은 2022~2026-10-31 정상 자료 전 행으로 학습했다. 최종 가중치는 해당 학습 종료 시점의 고정 파일이며 월별 CV 프로토콜을 유지하려면 이후 월의 비중을 다시 학습해야 한다. "
            "기본 모델 입력에는 96시간 이상 지난 발전 이력이 포함된다. 당시 실적 입수 시각은 미인증이고 구간 종료 후 24시간 내 입수를 가정한다. "
            "2026년 및 11월은 이전 개발에서 이미 본 기간의 재평가이며 새로운 블라인드 시험이 아니다.")
    out = Path(args.output or "artifacts/"+folder)
    dest = Path(args.destination or "docs/reports/"+folder)
    review = out / "calibration_review_required.json"
    if review.exists() and not json.loads(review.read_text(encoding="utf-8-sig")).get("resolved"):
        raise RuntimeError("Finish the calibration review before final inference and November evaluation")
    dest.mkdir(parents=True, exist_ok=True)
    report = json.loads((out / "evaluation.json").read_text(encoding="utf-8"))
    plan = json.loads((out / "plan.json").read_text(encoding="utf-8"))
    inventory = json.loads((out / "quality_inventory.json").read_text(encoding="utf-8"))
    excluded = report["quality_exclusions"]
    f = pd.read_parquet(out / "snapshot/dataset.parquet")
    f = f[~f.scope_id.isin(excluded)].reset_index(drop=True)
    score_mask, cohort = evaluation_cohort(f)
    save_json(dest / "evaluation_cohort.json", cohort)
    shutil.copy2(out / "snapshot/snapshot.json",dest / "input_snapshot_manifest.json")
    contracts, capacity_audit = capacity_contract_audit(f.scope_id, out / "capacity_contracts.json")
    save_json(dest / "capacity_unit_audit.json", capacity_audit)
    metric_note = ("WAPE는 실제 발전량 대비 오차이며 논문별 범위/용량 정규화 NMAE와 다르다. "
        "6% 목표 비교에는 용량 NMAE(이용률 10% 이상 시간)를 별도 보고한다. "
        "검증된 설비용량·실측 단위가 없는 발전소를 제외해 목표 달성으로 표시하지 않는다. "
        "단위 확인 전 모델 탐색은 WAPE를 대리 지표로 수행하며, 제도 기준 목표 달성 판정은 보류한다.")
    report["metric_interpretation"] = metric_note
    report["primary_acceptance_metric"] = "equal-plant capacity NMAE at actual utilization >=10%"
    report["selection_metric"] = "equal-plant WAPE proxy until verified capacity/unit contracts are available"
    if args.family in {"Ver5","Ver6"}:
        plan["strict_target_less_than_pct"] = 10
        save_json(out/"plan.json",plan)
        metric_note = ("주 지표는 발전소별 WAPE의 동일 비중 평균이며 목표는 10% 미만이다. "
            "분모·평가 발전소·실측은 기존 비교군과 동일하게 유지한다. 설비용량 NMAE와 구분한다. "
            "96시간 이상 오래된 발전 이력을 쓰므로 예보 전용 계열과 입력 조건이 다르다. "
            "과거 실적의 당시 입수 시각은 미인증이며 시간 구간 종료 후 24시간 내 입수를 가정한다.")
        report["metric_interpretation"] = metric_note
        report["primary_acceptance_metric"] = "equal-plant WAPE <10%; retrospective historical simulation"
        report["selection_metric"] = "equal-plant WAPE"
    assert len(f) == plan["final_training_rows"]
    X = pd.read_parquet(out / "features.parquet")
    coverage = f.assign(year=f.target_start.dt.tz_convert("Asia/Seoul").dt.year).groupby("year").agg(
        rows=("scope_id", "size"), plants=("scope_id", "nunique"))
    observed = f.assign(observed_day=f.target_start.dt.tz_convert("Asia/Seoul").dt.date,
                        observed_season=f.target_start.dt.tz_convert("Asia/Seoul").dt.month.map(SEASONS))
    plant_coverage = observed.groupby("scope_id").agg(name=("name", "first"), rows=("scope_id", "size"),
        distinct_observed_days=("observed_day", "nunique"),
        observed_seasons=("observed_season", lambda s: sorted(set(s))),
        first_observation=("target_start", "min"), last_observation=("target_start", "max"))
    cold_start = []
    for a, b in quarter_windows("2024-01-01"):
        known = set(f.scope_id[f.target_start < a-pd.Timedelta(days=2)])
        future = f.loc[(f.target_start >= a) & (f.target_start < b)]
        novel = sorted(set(future.scope_id)-known)
        cold_start.append(dict(start=a, end_exclusive=b, unseen_plants=novel,
            unseen_plant_count=len(novel), unseen_rows=int(future.scope_id.isin(novel).sum())))
    save_json(dest / "source_coverage.json", dict(years=coverage.reset_index().to_dict(orient="records"),
        gfs_field_coverage=json.loads((out / "snapshot/snapshot.json").read_text(encoding="utf-8")).get("gfs"),
        plants=plant_coverage.reset_index().to_dict(orient="records"),
        causal_cv_cold_start_coverage=cold_start,
        cold_start_note="Primary WAPE retains these plants; this is diagnostic coverage, not an accuracy-based exclusion.",
        weather_models=["jma_gsm", "gfs_global"] if args.family in {"Ver3","Ver4","Ver5","Ver6"} else ["jma_gsm"], forecast_mode="historical_fixed_lead", lead_days=[1, 2],
        coordinate_status_by_plant=f[["scope_id", "coordinate_status"]].drop_duplicates().coordinate_status.value_counts().to_dict(),
        unavailable_radiation_fields=[c for c in (f if args.family=="Ver6" else X) if ("radiation" in c or "irradiance" in c) and (f if args.family=="Ver6" else X)[c].isna().all()]))
    windows = quarter_windows("2024-01-01")
    parts = [np.flatnonzero((f.target_start >= a) & (f.target_start < b)) for a, b in windows]
    idx = np.concatenate(parts)
    P = np.column_stack([np.concatenate([np.load(out / "cv" / f"expert{i}_fold{k}.npz")["predictions"]
                          for k in range(len(windows))]) for i in range(len(specs))])
    if not np.isfinite(P).all():
        raise ValueError("Non-finite CV predictions must not enter an error average")
    operational_scales = past_unit_scales(f, idx, {})
    P[~np.isfinite(operational_scales)] = 0
    selection = json.loads((out / "selection.json").read_text(encoding="utf-8"))
    columns = selection["best"]["columns"]
    test_mask = f.target_start.iloc[idx].dt.tz_convert("Asia/Seoul").dt.year.to_numpy() == 2026
    target = idx[test_mask]
    test_P = P[test_mask][:, columns]
    predictions = f.iloc[target][["scope_id", "target_start", "generation_raw"]].reset_index(drop=True)
    predictions["evaluation_eligible"] = score_mask[target]
    predictions["solar_elevation"] = X.solar_elevation.iloc[target].to_numpy()
    local_times = f.target_start.dt.tz_convert("Asia/Seoul")
    keys = pd.DataFrame({"scope_id": f.scope_id, "month": local_times.dt.month, "hour": local_times.dt.hour})
    baseline_parts = []
    for a, b in windows:
        if a.year != 2026:
            continue
        history_mask = (f.target_start < a-pd.Timedelta(days=2)) & (f.target_start >= a-pd.Timedelta(days=367))
        future = np.flatnonzero((f.target_start >= a) & (f.target_start < b))
        history = keys.loc[history_mask].copy()
        history["y"] = f.generation_raw.loc[history_mask]
        seasonal = history.groupby(["scope_id", "month", "hour"]).y.median()
        hourly = history.groupby(["scope_id", "hour"]).y.median()
        estimate = keys.iloc[future].join(seasonal.rename("seasonal"), on=["scope_id", "month", "hour"])
        estimate = estimate.join(hourly.rename("hourly"), on=["scope_id", "hour"])
        value = estimate.seasonal.fillna(estimate.hourly).fillna(0).to_numpy()
        baseline_parts.append(np.where(X.solar_elevation.iloc[future].to_numpy() < -6, 0, value))
    predictions["seasonal_median"] = np.concatenate(baseline_parts)
    predictions["equal_mean"] = test_P.mean(axis=1)
    scored = predictions[predictions.evaluation_eligible]
    report["baselines"] = {name: macro_wape(scored.scope_id, scored.generation_raw,
        scored[name], scored.target_start) for name in ["seasonal_median", "equal_mean"]}
    save_json(out / "evaluation.json", report)
    prediction_weights = {}
    for version in versions:
        stack = joblib.load(out / f"{version}_cv_stack.joblib")
        unit_scales = past_unit_scales(f, target, stack.scales)
        predictions[version] = stack.predict(test_P, X.iloc[target], f.scope_id.iloc[target].to_numpy(), unit_scales=unit_scales)
        weights, correction = stack.contributions(test_P, X.iloc[target], f.scope_id.iloc[target].to_numpy(), unit_scales=unit_scales)
        predictions[f"{version}_additive_correction_raw"] = correction
        local = f.target_start.iloc[target].dt.tz_convert("Asia/Seoul")
        table = pd.DataFrame(weights, columns=stack.names)
        table["hour"], table["month"] = local.dt.hour.to_numpy(), local.dt.month.to_numpy()
        table["daylight"] = X.solar_elevation.iloc[target].to_numpy() > 0
        table["cloud"] = pd.cut(X.jma1_cloud_cover.iloc[target].to_numpy(), [-np.inf, 30, 70, np.inf],
                                labels=["clear", "mixed", "cloudy"], right=False)
        table = table.loc[score_mask[target]]
        prediction_weights[version] = {key: table.groupby(key, observed=True)[stack.names].mean().reset_index().to_dict(orient="records")
                                      for key in ["hour", "month", "daylight", "cloud"]}
    predictions.to_parquet(out / "cv_final_predictions.parquet", index=False)
    scored = predictions[predictions.evaluation_eligible]
    capacity_scores = {version: macro_capacity_nmae(scored.scope_id, scored.generation_raw,
                       scored[version], contracts) for version in versions}
    report["same_scored_cv_outputs"] = bool(np.allclose(scored[first_version],scored[second_version]))
    save_json(dest / "capacity_nmae_evaluation.json", dict(cv_2026=capacity_scores, policy=metric_note))
    save_json(out / "evaluation.json", report)
    save_json(dest / "conditional_cv_weights.json", prediction_weights)
    for name in ["evaluation.json", "selection.json", "plan.json", "quality_inventory.json"]:
        shutil.copy2(out / name, dest / name)
    save_json(dest / "excluded_source_quality.json", [r for r in inventory if r["excluded"]])
    year_scores = {}
    years = f.target_start.iloc[idx].dt.tz_convert("Asia/Seoul").dt.year.to_numpy()
    for year in (2024, 2025, 2026):
        mask = (years == year) & score_mask[idx]
        year_scores[str(year)] = {s["name"]: macro_wape(f.scope_id.iloc[idx[mask]].to_numpy(),
            f.generation_raw.iloc[idx[mask]].to_numpy(), P[mask, i], f.target_start.iloc[idx[mask]]) for i, s in enumerate(specs)}
    save_json(dest / "individual_models_by_year.json", year_scores)
    diagnostics = {}
    for year in (2024, 2025, 2026):
        mask = (years == year) & score_mask[idx]
        diagnostics[str(year)] = error_diversity(f.scope_id.iloc[idx[mask]],
            f.generation_raw.iloc[idx[mask]], P[mask], [s["name"] for s in specs])
    save_json(dest / "signed_error_diversity.json", diagnostics)
    fitted, inference_profiles = [], {}
    for version in versions:
        path = out / f"{version}.joblib"
        model = joblib.load(path)
        if model.complete_meta_scales(f.generation_raw, f.scope_id):
            temporary = path.with_suffix(".finalizing.joblib")
            joblib.dump(model, temporary, compress=3)
            temporary.replace(path)
        assert set(f.scope_id).issubset(model.stack.scales)
        fit_records = []
        for name, expert in model.experts.items():
            assert expert.training_rows == len(f), "Final model did not fit every retained row"
            record = dict(name=name, spec=expert.spec, params=expert.params, training_rows=expert.training_rows,
                          training_start=expert.training_start, training_end=expert.training_end)
            if hasattr(expert, "models"):
                record["per_plant_model_count"] = len(expert.models)
                record["input_features_by_plant"] = {p: m.columns for p, m in expert.models.items()}
            else:
                record["input_features"] = expert.columns
            if hasattr(expert, "region_members"):
                from scripts.solar_transfer_models import regional_trend_audit
                record.update(region_members=expert.region_members, group_support=expert.group_support,
                              region_members_used_for_prediction=expert.spec.get("expert_kind") == "regional",
                              regional_model_count=len(expert.group_models),
                              group_blend="group_rows/(group_rows+group_shrink_rows)",
                              grouping="bounded geographic diameter" if expert.spec.get("expert_kind") == "regional" else "four cloud regimes plus missing",
                              common_normalization="own-plant positive training p99 shared by group and global models")
                if expert.spec.get("expert_kind") == "regional":
                    record["regional_daylight_trends"] = regional_trend_audit(f,X.solar_elevation,expert)
            if expert.spec.get("expert_kind") == "gru":
                record.update(network=str(expert.model), training_loss=expert.training_loss,
                              forecast_context_offsets_hours=[-3,-1,0], generation_lags_used=False)
            fit_records.append(record)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        fitted.append(dict(version=version, sha256=digest, bytes=path.stat().st_size, experts=fit_records,
                           temperature=model.stack.temperature, correction=model.stack.correction,
                           cancellation_strength=model.stack.cancellation_strength,
                           anchor_strength=model.stack.anchor_strength,
                           anchor_expert=model.stack.names[model.stack.anchor_index],
                           weight_definition="effective expert coefficients after correction-strength interpolation; sum=1",
                           output_equation="clip_to_nonnegative(sum(effective_weight_i * expert_i) + additive_correction_raw); effective weights include anchor shrinkage; solar-night/zero-only/unavailable plant unit forced to 0",
                           stack_depth=model.stack.depth,
                           stack_input_features=model.stack.design(np.zeros((1, len(model.stack.names))), X.iloc[:1]).attrs["source_features"],
                           error_gate_template=model.stack.gates[0].get_params() if model.stack.gates else {},
                           signed_error_gate_template=model.stack.signed_gates[0].get_params() if model.stack.signed_gates else {},
                           error_gate_count=len(model.stack.gates), signed_error_gate_count=len(model.stack.signed_gates),
                           residual_model_params=model.stack.residual.get_params() if model.stack.correction else None,
                           meta_unit_normalization_scales=model.stack.scales,
                           meta_scales_added_from_full_training=model.additional_meta_scale_plants,
                           correction_strength=model.stack.correction_strength))
        if getattr(model.stack,"weight_method",None)=="constrained_lad":
            fitted[-1].update(weight_method="constrained_lad",weight_tables=model.stack.weight_manifest(),
                weight_definition="nonnegative unit-sum coefficients from shrunk LAD weight tables",
                anchor_expert=None,
                output_equation="nonnegative sum of raw expert predictions times nonnegative unit-sum LAD table coefficients; additive correction is zero; base experts enforce their solar-night and own-unit rules",
                meta_training_rows=model.stack.meta_training_rows,
                meta_training_start=model.stack.meta_training_start,meta_training_end=model.stack.meta_training_end)
        # Reuse the common raw-forecast join; the split file is only its resource membership contract.
        known = set().union(*(set(e.scales) for e in model.experts.values()))
        save_json(out / "split.json", {"scales": {p: 1. for p in known}})
        start = pd.Timestamp("2026-11-03", tz="Asia/Seoul")
        frame = forecast_builder(start.to_pydatetime(), (start+pd.Timedelta(days=1)).to_pydatetime(), out)
        from scripts.solar_history_models import predict_with_frozen_training_history
        values, weights = predict_with_frozen_training_history(model,frame,out)
        assert np.isfinite(values.prediction_raw).all() and np.allclose(weights.sum(axis=1), 1)
        assert (values.prediction_raw >= 0).all() and (weights.to_numpy() >= 0).all()
        assert (values.prediction_raw > 0).any(), "Final forecast is identically zero"
        day = feature_builder(frame).solar_elevation.to_numpy() > 0
        daylight_indices = np.flatnonzero(day)
        assert len(daylight_indices), "No daylight forecast rows for inference verification"
        subset = daylight_indices[np.linspace(0, len(daylight_indices)-1, min(50, len(daylight_indices)), dtype=int)]
        subset_values, subset_weights = predict_with_frozen_training_history(model,frame.iloc[subset],out)
        assert subset_values.index.equals(subset_weights.index)
        reference_scale = next(iter(model.experts.values())).scales
        numerical_tolerance = np.array([reference_scale[p] for p in frame.scope_id.iloc[subset]])*1e-5
        assert np.all(np.abs(subset_values.prediction_raw.to_numpy()-values.prediction_raw.iloc[subset].to_numpy()) <= numerical_tolerance)
        profile_dir = out / "predictions"
        profile_dir.mkdir(exist_ok=True)
        pd.concat([values, weights.add_prefix("weight_")], axis=1).to_csv(profile_dir / f"2026-11-03_{version}.csv", index=False, encoding="utf-8-sig")
        inference_profiles[version] = dict(rows=len(values), plants=frame.scope_id.nunique(), actual_generation_used=args.family in {"Ver5","Ver6"},
            current_target_generation_used=False,minimum_generation_lag_hours=96 if args.family in {"Ver5","Ver6"} else None,
            forecast_date="2026-11-03", daylight_mean_weights=weights.loc[day].mean().to_dict())
        del model
    save_json(dest / "fitted_architecture.json", fitted)
    save_json(dest / "final_artifact_weight_profiles.json", inference_profiles)
    baseline_forward = Path(args.jma_baseline) / "forward_validation"
    forward = evaluate_forward(out, dest, versions=versions, forecast_builder=forecast_builder,
        frozen_labels=baseline_forward/"actual.parquet" if args.family in {"Ver3","Ver4","Ver5","Ver6"} else None,
        frozen_forecast_base=baseline_forward/"forecasts.parquet" if args.family in {"Ver3","Ver4","Ver5"} else None)
    if args.family in {"Ver4","Ver5","Ver6"}:
        forward["prior_development_outcomes_already_observed"] = True
        forward["fresh_blind_test"] = False
        save_json(dest/"forward_evaluation_202611.json",forward)
        report["development_disclosure"] = period_note
    forward_rows = pd.read_parquet(out / "forward_validation/matched_predictions.parquet")
    forward_rows = forward_rows[forward_rows.evaluation_eligible]
    report["same_scored_november_outputs"] = bool(np.allclose(forward_rows[first_version],forward_rows[second_version]))
    capacity_forward = {version: macro_capacity_nmae(forward_rows.scope_id, forward_rows.generation_raw,
                        forward_rows[version], contracts) for version in versions}
    save_json(dest / "capacity_nmae_evaluation.json", dict(cv_2026=capacity_scores,
        november=capacity_forward, policy=metric_note))
    report["capacity_nmae_evaluation"] = dict(cv_2026=capacity_scores, november=capacity_forward)
    report["target_compliance"] = {v:dict(capacity_nmae_available=m["available"],
        passes_6pct=m["passes_6pct"],status="evaluated" if m["available"] else "not_evaluable_missing_verified_capacity_or_units")
        for v,m in capacity_scores.items()}
    if args.family in {"Ver5","Ver6"}:
        report["target_compliance"] = {v:dict(metric="equal-plant WAPE",threshold_pct=10.,
            observed_pct=m["macro_plant_wape_pct"],passes=m["macro_plant_wape_pct"]<10.,
            status="retrospective_evaluation",operational_accuracy_certified=False)
            for v,m in report["final_models"].items()}
    report["forward_evaluation"] = forward
    save_json(out / "evaluation.json", report)
    save_json(dest / "evaluation.json", report)
    (dest / "tuning").mkdir(exist_ok=True)
    for i in range(len(specs)):
        shutil.copy2(out / "tuning" / f"expert{i}.json", dest / "tuning" / f"expert{i}.json")
    plt.rcParams.update({"font.family": "Malgun Gothic", "axes.unicode_minus": False, "font.size": 10})
    metrics = {**report["individual_models"], **report["final_models"],
               "계절중앙값_기준": report["baselines"]["seasonal_median"],
               "동일비중_평균": report["baselines"]["equal_mean"]}
    ordered = sorted(metrics, key=lambda n: metrics[n]["macro_plant_wape_pct"], reverse=True)
    fig, ax = plt.subplots(figsize=(12, max(8,.42*len(metrics))), layout="constrained")
    bars = ax.barh(ordered, [metrics[n]["macro_plant_wape_pct"] for n in ordered],
                   color=["#d97732" if n.startswith("Ver") else "#2874a6" for n in ordered])
    ax.bar_label(bars, fmt="%.2f%%", padding=3)
    ax.margins(x=.15)
    ax.set_xlabel("발전소별 WAPE의 동일 비중 평균 (%) — 낮을수록 좋음")
    ax.set_title("사계절을 포함한 2026년 1~10월 과거 전용 교차검증")
    fig.savefig(dest / "model_comparison.png", dpi=180)
    plt.close(fig)
    lines = ["# 전기간 재학습 결과", "", "최종 학습: **2022-01-01~2026-10-31 정상 자료 전 행**.", "",
             f"정상 자료: {len(f):,}행 / {f.scope_id.nunique()}개 발전소. 시간 분포 이상으로 제외한 발전소 {len(excluded)}개.", "",
             "평가: 발전소별 WAPE를 먼저 구하고 단순 평균한다. 발전량 크기로 가중하지 않는다.", "",
             "각 검증 시작 48시간 전까지 하루 18시간 이상 관측된 날이 90일 이상인 발전소만 주 평가에 포함한다. 단기 이력도 최종 학습에는 사용한다.", "",
             metric_note, "",
             f"| 모델 | 발전소 평균 WAPE | WAPE {target_pct}% 미만 |", "|---|---:|---|"]
    for name, metric in metrics.items():
        lines.append(f"| {name} | {metric['macro_plant_wape_pct']:.3f}% | {'충족' if metric['macro_plant_wape_pct']<target_pct else '미달'} |")
    lines += ["", "## 최종 파일의 11월 추가 평가", "",
        f"2026-11-03~11-28 실측과 일치한 {forward['matched_rows']:,}행 / {forward['matched_plants']}개 발전소. "
        f"이 중 과거 이력 자격을 충족한 {forward['scored_rows']:,}행 / {forward['scored_plants']}개 발전소를 평가했다. "
        "모델 파일을 다시 적합하거나 선택에 사용하지 않고 평가했다. 사계절 CV와 별도의 기간이다.", "",
        f"| 최종 모델 | 11월 발전소 평균 WAPE | {target_pct}% 미만 |", "|---|---:|---|"]
    for name, metric in forward["models"].items():
        lines.append(f"| {name} | {metric['macro_plant_wape_pct']:.3f}% | {'충족' if metric['macro_plant_wape_pct']<target_pct else '미달'} |")
    lines += ["", "![모델 비교](model_comparison.png)", "", "## 기간 사용", "",
        "모든 기간은 최종 학습에 사용한다. 최적화·비교 중에만 과거 전용 임시 교차검증을 수행했다. "
        +period_note+" "
        "과거 개발에서 본 기간이 겹치므로 새로운 운영 독립 시험으로 표시하지 않는다.", "",
        "## 산출물", "", "권장 후보: **" + report["selected_from_2025_cv"] + "** (2025년 CV로 선택).", "",
        "파일: "+", ".join(f"`{out.resolve()}/{v}.joblib`" for v in versions)+". 각 최종 전문가가 정상 자료 전 행으로 적합됐음을 검사했다.", "",
        "구조·변수·하이퍼파라미터·해시는 fitted_architecture.json, 계절/발전소별 오차는 evaluation.json, "
        "비중은 conditional_cv_weights.json 및 final_artifact_weight_profiles.json에 있다.", "",
        f"{source_label} 고정 24/48시간 전 예보의 과거 모의 검증이다. 실제 발표·입수시각을 인증한 운영 성능과 구분한다. "
        "실측 합이 0인 발전소 WAPE는 미정의로 표시하고 잘못 예측한 출력은 따로 기록한다. "
        f"오차율은 실제 달성한 수치를 그대로 표시하며, WAPE {target_pct}% 미만 여부를 별도로 판정한다."]
    (dest / "RESULTS.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    with (dest / "RESULTS.md").open("a", encoding="utf-8") as stream:
        stream.write("\n## 평가지표 해석 정정\n\n"+metric_note+"\n\n용량 NMAE 산출 여부와 누락 계약은 capacity_nmae_evaluation.json, 용량·단위 점검은 capacity_unit_audit.json에 있다.\n")
    save_json(dest / "verification.json", dict(all_final_experts_fitted_every_retained_row=True,
        all_cv_predictions_verified_finite=True,
        all_final_plants_have_meta_unit_scales=True,
        retained_rows=len(f), final_artifact_inference_verified=True, final_versions=[r["version"] for r in fitted],
        post_training_november_matched_rows=forward["matched_rows"], november_used_for_model_selection=False,
        acceptance=({v:m["macro_plant_wape_pct"]<10. for v,m in report["final_models"].items()}
            if args.family in {"Ver5","Ver6"} else {v:m["passes_6pct"] for v,m in capacity_scores.items()}),
        wape_6pct_diagnostic={v: m["passes_macro_6pct"] for v, m in report["final_models"].items()}))
    presentation = ["# 발표용 모델 구조와 근거", "", "## 학습·평가", "",
        "논문 출처와 실제 적용/미적용 범위: [기존 연구](../../VER3_RESEARCH_DESIGN.md), [확장 연구](../../VER4_RESEARCH_DESIGN.md).", "",
        f"{source_label} 예보, 2022-01-01~2026-10-31 정상 자료 {len(f):,}행, {f.scope_id.nunique()}개 발전소.",
        "최종 전문가 재학습에는 전 행을 사용했다. 비교 지표는 발전소별 WAPE의 동일 비중 평균이다.",
        period_note, "", metric_note, "",
        "## 결합 원리", "", "```mermaid", "flowchart LR", f'J["{source_label} 예보 + 태양 위치 + 주제별 특성공학"]']
    for i, expert in enumerate(fitted[0]["experts"]):
        presentation += [f'J --> E{i}["{expert["name"]}"]', f'E{i} --> M["정확도·과대과소 예상 오차 → 동적 비중"]']
    presentation += ['J --> M', f'M --> A["{first_version}: 동적 가중 결합"]',
        f'M --> B["{second_version}: 비선형 잔차 스태킹"]', "```", "",
        f"미래 실제 발전량은 가중치 계산에 넣지 않는다. {source_label} 예보와 모델 출력으로 예상 오차를 추정한다.",
        "오차가 반대인 모델이 항상 좋은 조합은 아니므로, 가장 정확한 단일 모델 대비 개선도 함께 확인한다.", "",
        "## 최종 모델", "", f"| 모델 | 2026 비교 WAPE | {target_pct}% 미만 | 상쇄 강도 | 보정 강도 | 기준 모델 혼합 |", "|---|---:|---|---:|---:|---:|"]
    for record in fitted:
        metric = report["final_models"][record["version"]]
        presentation.append(f'| {record["version"]} | {metric["macro_plant_wape_pct"]:.3f}% | '
            f'{"충족" if metric["macro_plant_wape_pct"]<target_pct else "미달"} | {record["cancellation_strength"]} | '
            f'{record["correction_strength"] if record["correction"] else 0} | {record["anchor_strength"]} |')
    if report["same_scored_cv_outputs"]:
        presentation += ["", "두 최종 변형은 이번 CV 평가 대상에서 같은 출력을 냈다. 파일 수를 서로 다른 성능 개선의 수로 해석하지 않는다."]
    presentation += ["", "## 최종 파일의 11월 추가 비교", "",
        f"2026-11-03~11-28, {forward['matched_rows']:,}행 / {forward['matched_plants']}개 발전소. "
        f"주 평가 대상은 {forward['scored_rows']:,}행 / {forward['scored_plants']}개 발전소다. "
        "학습·선택에는 사용하지 않고 저장된 최종 파일을 평가했다. 이 기간은 가을만 포함한다.", "",
        f"| 모델 | 11월 발전소 평균 WAPE | {target_pct}% 미만 |", "|---|---:|---|"]
    for name, metric in forward["models"].items():
        presentation.append(f"| {name} | {metric['macro_plant_wape_pct']:.3f}% | {'충족' if metric['macro_plant_wape_pct']<target_pct else '미달'} |")
    presentation += ["", "## 비중 해석", "",
        "비중은 고정값이 아니다. conditional_cv_weights.json은 시간·월·구름 조건별 평균 유효 비중이다.",
        "유효 비중은 (1-기준모델혼합비중)×[(1-보정강도)×게이트비중 + 보정강도÷모델수]에 "
        "기준 전문가 비중을 더한다. 가산 보정도 (1-기준모델혼합비중)을 곱한다.",
        "가산 보정·음수 절삭·야간/전기간 0 발전소 규칙까지 포함해야 최종 출력을 재현할 수 있다.",
        "signed_error_diversity.json: 편향, 과대·과소 기여, 오차 상관, 반대 부호 비율, 결합 개선.",
        "fitted_architecture.json: 실제 구조·입력 변수·설정·학습 범위·파일 해시.",
        "evaluation.json: 발전소별·계절별 결과. 목표 미달 결과도 수치 그대로 사용한다."]
    presentation += ["source_coverage.json: 발전소별 자료 기간·행 수와 CV 시점에 처음 등장한 발전소 목록. "
        "evaluation_cohort.json: 검증 전 90일 관측 기준에 따른 신규·단기 이력의 주 평가 제외. 학습에는 사용한다."]
    if args.family in {"Ver5","Ver6"}:
        presentation += ["", "추가 이력 설계와 가용성 계약: [Ver5 설계](../../VER5_RESEARCH_DESIGN.md)."]
    if args.family=="Ver6":
        presentation += ["", "## WAPE 직접 결합의 실제 구조", "",
            "오차 예측 게이트나 잔차 신경망 대신 발전소·구름 조건별 LAD 가중치표를 사용한다. 비음수·합 1의 제약을 지킨다.",
            "유효 비중 = N/(N+축소값)×국소 비중 + 축소값/(N+축소값)×전역 비중. 처음 보는 조건은 전역 비중을 사용한다. 추가 가산 보정은 0이다.",
            "Ver6_1은 장기 표, Ver6_2는 안정형 월별 표, Ver6_3은 단기 창까지 탐색한 월별 표다. 최종 파일은 2026년 11월 예측용 시점에 동결된 표이며 이후 월에는 해당 월 이전 자료로 표를 갱신해야 같은 검증 프로토콜이 된다.",
            "최종 메타 수치 최적화는 선택된 과거 범위의 모든 OOF 행으로 목적함수를 계산한다. 수치 수렴 여부·전후 학습 손실은 fitted_architecture.json의 weight_tables.final_meta_full_row_refinement에 보존한다.",
            "설계: [Ver6 직접 오차 최적화](../../VER6_RESEARCH_DESIGN.md)."]
        presentation = [line for line in presentation if not line.startswith(("유효 비중은 (","가산 보정·"))]
        presentation = [line.replace(f"미래 실제 발전량은 가중치 계산에 넣지 않는다. {source_label} 예보와 모델 출력으로 예상 오차를 추정한다.",
            "가중치는 과거 OOF와 실측의 절대오차로 학습하며, 추론 시 발전소 ID와 예보 구름 구간으로 표를 조회한다. 미래 실제 발전량은 입력하지 않는다.")
            .replace("정확도·과대과소 예상 오차 → 동적 비중","과거 OOF의 WAPE 최소화 → 조건별 비중")
            .replace(f"{first_version}: 동적 가중 결합",f"{first_version}: 장기 LAD 가중 결합")
            .replace(f"{second_version}: 비선형 잔차 스태킹",f"{second_version}: 월별 적응 LAD 가중 결합") for line in presentation]
    if args.family=="Ver6":
        graph_position=next(i for i,line in enumerate(presentation) if line.startswith(f'M --> B["{second_version}'))
        presentation.insert(graph_position+1,'M --> C["Ver6_3: 단기 창 확장 월별 적응 LAD"]')
    (dest / "PRESENTATION_NOTES.md").write_text("\n".join(presentation)+"\n", encoding="utf-8")
    handoff = ["# 웹 연결용 최종 모델", "", "이번 재학습의 최종 산출물: **"+", ".join(versions)+"**.", "",
        f"같은 전문가 구성의 {len(versions)}개 결합 방식이다. 과거 artifacts/jma_20261031의 Ver1/Ver2는 별도 구버전이다.", "",
        "```python", "import joblib", f'model = joblib.load(r"{out.resolve()}/{first_version}.joblib")',
        "values, effective_weights = model.predict(forecast_frame)", "```", "",
        "실행 환경: 이 저장소의 scripts 패키지와 requirements-models.txt가 설치된 Python 환경.",
        f"CLI 예: .venv/Scripts/python.exe -m scripts.predict_solar_jma --models {out} --version {first_version} --date 2026-11-03",
        "입력 스키마·시간 결합은 scripts/predict_solar_jma.py의 계열별 forecast builder를 따른다.",
        ("현재 목표 실측은 사용하지 않는다. 96시간 이상 오래된 발전 이력이 필요하며 기본 추론은 예측 원점 이전에 수집된 DB 실적을 조회한다. 과거 모의 검증은 명시적 동결 이력을 공급한다."
            if args.family in {"Ver5","Ver6"} else f"실제 발전량 입력 없이 {source_label} 예보와 발전소 메타데이터로 추론한다."),
        "학습하지 않은 발전소와 이상 자료로 제외된 발전소는 예외로 거부한다.",
        "values.prediction_raw가 최종 출력이며 원시 발전량과 같은 발전소별 단위를 사용한다.",
        "values.additive_correction_raw는 절삭 전 가산 보정량이다. effective_weights는 합 1의 실제 전문가 계수다.",
        "비중만 변경하면 기존 모델과 다른 모델이 되므로 기존 검증 수치를 그대로 재사용하지 않는다.", "",
        "입출력 실행 검증: final_artifact_weight_profiles.json. 학습 전 행 사용 확인: verification.json.",
        f"정확도는 evaluation.json을 사용한다. 목표 WAPE {target_pct}% 미만 판정과 용량 지표를 구분한다.",
        "실제 DB 바이너리·구조 저장은 별도 등록 단계이며 db_registration.json을 확인한다. 기본 모델 활성화는 변경하지 않는다.",
        "다른 PC의 복원·입력 계약: [DB 모델 저장 안내](../../MODEL_DATABASE_STORAGE.md).",
        "과거 historical_fixed_lead 조회와 실제 운영 예보의 입수시각을 구분해 연결한다."]
    if args.family in {"Ver5","Ver6"}:
        handoff += ["", f"## {args.family} 웹 실행 연결 조건", "",
            f"예보 수집기의 계열 판정에 {args.family}_를 추가해 JMA와 GFS를 모두 공급한다. 발전 이력과 당시 입수 시각도 실행 입력으로 동결·해시 기록해야 재실행을 검증할 수 있다.",
            "기본 model.predict(frame)는 DB에서 예측 원점 전에 수집된 자체 발전 이력을 조회한다. 과거 일괄 수입 자료만으로 운영 가용성을 충족했다고 보지 않는다.",
            "명시적 history를 전달하면 generation_raw는 그 이력 프레임에만 포함한다. 목표 예보 프레임에는 현재 실측을 넣지 않는다.",
            "수동 고정 비중 추론은 JMA 전용 feature_frame 경로를 그대로 사용하면 안 된다. solar_history_models.add_history로 같은 이력 특성을 구성하고 별도 성능을 평가한다.",
            "기존 예측 실험의 Ver3_/Ver4_ 판정과 예보 전용 입력 동결만으로는 이 계열의 연결 완료를 주장하지 않는다.",
            "위 CLI는 DB에서 예측 원점 전에 입수된 발전 이력이 있어야 실행된다. 과거 2026-11-03 모의 재현은 scripts.solar_history_models.predict_with_frozen_training_history(model, forecast_frame, artifact_directory)를 사용한다. 과거 모의 입력과 실제 당시 입수된 운영 입력을 구분한다."]
    (dest / "WEB_HANDOFF.md").write_text("\n".join(handoff)+"\n", encoding="utf-8")
    save_json(out / "experiment_complete.json", dict(family=args.family, versions=list(versions),
        verified=True, minimum_observed_training_days=90, report_directory=str(dest.resolve()),
        artifact_sha256={r["version"]: r["sha256"] for r in fitted}))
    print(json.dumps({v: m["macro_plant_wape_pct"] for v, m in report["final_models"].items()}, ensure_ascii=False))


if __name__ == "__main__":
    main()
