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
from scripts.solar_validation import macro_wape, quarter_windows
from scripts.solar_error_diversity import error_diversity


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="artifacts/jma_macro_v2")
    parser.add_argument("--destination", default="docs/reports/jma_macro_v2")
    args = parser.parse_args()
    out, dest = Path(args.output), Path(args.destination)
    dest.mkdir(parents=True, exist_ok=True)
    report = json.loads((out / "evaluation.json").read_text(encoding="utf-8"))
    plan = json.loads((out / "plan.json").read_text(encoding="utf-8"))
    inventory = json.loads((out / "quality_inventory.json").read_text(encoding="utf-8"))
    excluded = report["quality_exclusions"]
    f = pd.read_parquet(out / "snapshot/dataset.parquet")
    f = f[~f.scope_id.isin(excluded)].reset_index(drop=True)
    assert len(f) == plan["final_training_rows"]
    X = pd.read_parquet(out / "features.parquet")
    windows = quarter_windows("2024-01-01")
    parts = [np.flatnonzero((f.target_start >= a) & (f.target_start < b)) for a, b in windows]
    idx = np.concatenate(parts)
    P = np.column_stack([np.concatenate([np.load(out / "cv" / f"expert{i}_fold{k}.npz")["predictions"]
                          for k in range(len(windows))]) for i in range(len(SPECS))])
    selection = json.loads((out / "selection.json").read_text(encoding="utf-8"))
    columns = selection["best"]["columns"]
    test_mask = f.target_start.iloc[idx].dt.tz_convert("Asia/Seoul").dt.year.to_numpy() == 2026
    target = idx[test_mask]
    test_P = P[test_mask][:, columns]
    predictions = f.iloc[target][["scope_id", "target_start", "generation_raw"]].reset_index(drop=True)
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
    report["baselines"] = {name: macro_wape(predictions.scope_id, predictions.generation_raw,
        predictions[name], predictions.target_start) for name in ["seasonal_median", "equal_mean"]}
    save_json(out / "evaluation.json", report)
    prediction_weights = {}
    for version in ("Ver2_1", "Ver2_2"):
        stack = joblib.load(out / f"{version}_cv_stack.joblib")
        predictions[version] = stack.predict(test_P, X.iloc[target], f.scope_id.iloc[target].to_numpy())
        weights = stack.weights(test_P, X.iloc[target], f.scope_id.iloc[target].to_numpy())
        local = f.target_start.iloc[target].dt.tz_convert("Asia/Seoul")
        table = pd.DataFrame(weights, columns=stack.names)
        table["hour"], table["month"] = local.dt.hour.to_numpy(), local.dt.month.to_numpy()
        table["daylight"] = X.solar_elevation.iloc[target].to_numpy() > 0
        table["cloud"] = pd.cut(X.jma1_cloud_cover.iloc[target].to_numpy(), [-np.inf, 30, 70, np.inf],
                                labels=["clear", "mixed", "cloudy"], right=False)
        prediction_weights[version] = {key: table.groupby(key, observed=True)[stack.names].mean().reset_index().to_dict(orient="records")
                                      for key in ["hour", "month", "daylight", "cloud"]}
    predictions.to_parquet(out / "cv_final_predictions.parquet", index=False)
    save_json(dest / "conditional_cv_weights.json", prediction_weights)
    for name in ["evaluation.json", "selection.json", "plan.json", "quality_inventory.json"]:
        shutil.copy2(out / name, dest / name)
    save_json(dest / "excluded_source_quality.json", [r for r in inventory if r["excluded"]])
    year_scores = {}
    years = f.target_start.iloc[idx].dt.tz_convert("Asia/Seoul").dt.year.to_numpy()
    for year in (2024, 2025, 2026):
        mask = years == year
        year_scores[str(year)] = {s["name"]: macro_wape(f.scope_id.iloc[idx[mask]].to_numpy(),
            f.generation_raw.iloc[idx[mask]].to_numpy(), P[mask, i], f.target_start.iloc[idx[mask]]) for i, s in enumerate(SPECS)}
    save_json(dest / "individual_models_by_year.json", year_scores)
    diagnostics = {}
    for year in (2024, 2025, 2026):
        mask = years == year
        diagnostics[str(year)] = error_diversity(f.scope_id.iloc[idx[mask]],
            f.generation_raw.iloc[idx[mask]], P[mask], [s["name"] for s in SPECS])
    save_json(dest / "signed_error_diversity.json", diagnostics)
    fitted, inference_profiles = [], {}
    for version in ("Ver2_1", "Ver2_2"):
        path = out / f"{version}.joblib"
        model = joblib.load(path)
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
            fit_records.append(record)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        fitted.append(dict(version=version, sha256=digest, bytes=path.stat().st_size, experts=fit_records,
                           temperature=model.stack.temperature, correction=model.stack.correction,
                           cancellation_strength=model.stack.cancellation_strength,
                           correction_strength=model.stack.correction_strength))
        # Reuse the common raw-forecast join; the split file is only its resource membership contract.
        known = set().union(*(set(e.scales) for e in model.experts.values()))
        save_json(out / "split.json", {"scales": {p: 1. for p in known}})
        start = pd.Timestamp("2026-11-03", tz="Asia/Seoul")
        frame = forecast_frame(start.to_pydatetime(), (start+pd.Timedelta(days=1)).to_pydatetime(), out)
        values, weights = model.predict(frame)
        assert np.isfinite(values.prediction_raw).all() and np.allclose(weights.sum(axis=1), 1)
        profile_dir = out / "predictions"
        profile_dir.mkdir(exist_ok=True)
        pd.concat([values, weights.add_prefix("weight_")], axis=1).to_csv(profile_dir / f"2026-11-03_{version}.csv", index=False, encoding="utf-8-sig")
        day = features(frame).solar_elevation.to_numpy() > 0
        inference_profiles[version] = dict(rows=len(values), plants=frame.scope_id.nunique(), actual_generation_used=False,
            forecast_date="2026-11-03", daylight_mean_weights=weights.loc[day].mean().to_dict())
        del model
    save_json(dest / "fitted_architecture.json", fitted)
    save_json(dest / "final_artifact_weight_profiles.json", inference_profiles)
    (dest / "tuning").mkdir(exist_ok=True)
    for i in range(len(SPECS)):
        shutil.copy2(out / "tuning" / f"expert{i}.json", dest / "tuning" / f"expert{i}.json")
    plt.rcParams.update({"font.family": "Malgun Gothic", "axes.unicode_minus": False, "font.size": 10})
    metrics = {**report["individual_models"], **report["final_models"],
               "계절중앙값_기준": report["baselines"]["seasonal_median"],
               "동일비중_평균": report["baselines"]["equal_mean"]}
    ordered = sorted(metrics, key=lambda n: metrics[n]["macro_plant_wape_pct"], reverse=True)
    fig, ax = plt.subplots(figsize=(12, 8), layout="constrained")
    bars = ax.barh(ordered, [metrics[n]["macro_plant_wape_pct"] for n in ordered],
                   color=["#d97732" if n.startswith("Ver") else "#2874a6" for n in ordered])
    ax.bar_label(bars, fmt="%.2f%%", padding=3)
    ax.axvline(6, color="#b42318", linestyle="--", label="통과 기준: 6% 미만")
    ax.set_xlabel("발전소별 WAPE의 동일 비중 평균 (%) — 낮을수록 좋음")
    ax.set_title("사계절을 포함한 2026년 1~10월 과거 전용 교차검증")
    ax.legend()
    fig.savefig(dest / "model_comparison.png", dpi=180)
    plt.close(fig)
    lines = ["# 전기간 재학습 결과", "", "최종 학습: **2022-01-01~2026-10-31 정상 자료 전 행**.", "",
             f"정상 자료: {len(f):,}행 / {f.scope_id.nunique()}개 발전소. 시간 분포 이상으로 제외한 발전소 {len(excluded)}개.", "",
             "평가: 발전소별 WAPE를 먼저 구하고 단순 평균한다. 발전량 크기로 가중하지 않는다.", "",
             "| 모델 | 발전소 평균 WAPE | 6% 미만 여부 |", "|---|---:|---|"]
    for name, metric in metrics.items():
        lines.append(f"| {name} | {metric['macro_plant_wape_pct']:.3f}% | {'충족' if metric['passes_macro_6pct'] else '미달'} |")
    lines += ["", "![모델 비교](model_comparison.png)", "", "## 기간 사용", "",
        "모든 기간은 최종 학습에 사용한다. 최적화·비교 중에만 과거 전용 임시 교차검증을 수행했다. "
        "2023년 네 계절로 최적화, 2024년 OOF로 메타학습, 2025년으로 구조 선택, 2026년 1~10월로 비교했다. "
        "과거 개발에서 본 기간이 겹치므로 새로운 운영 독립 시험으로 표시하지 않는다.", "",
        "## 산출물", "", "권장 후보: **" + report["selected_from_2025_cv"] + "** (2025년 CV로 선택).", "",
        f"파일: `{out.resolve()}/Ver2_1.joblib`, `Ver2_2.joblib`. 각 최종 전문가가 정상 자료 전 행으로 적합됐음을 검사했다.", "",
        "구조·변수·하이퍼파라미터·해시는 fitted_architecture.json, 계절/발전소별 오차는 evaluation.json, "
        "비중은 conditional_cv_weights.json 및 final_artifact_weight_profiles.json에 있다.", "",
        "JMA 고정 24/48시간 전 예보의 과거 모의 검증이다. 실제 발표·입수시각을 인증한 운영 성능과 구분한다. "
        "실측 합이 0인 발전소 WAPE는 미정의로 표시하고 잘못 예측한 출력은 따로 기록한다. "
        "오차율은 실제 달성한 수치를 그대로 표시하며, 6% 미만 여부를 별도로 판정한다."]
    (dest / "RESULTS.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    save_json(dest / "verification.json", dict(all_final_experts_fitted_every_retained_row=True,
        retained_rows=len(f), final_artifact_inference_verified=True, final_versions=[r["version"] for r in fitted],
        acceptance={v: m["passes_macro_6pct"] for v, m in report["final_models"].items()}))
    print(json.dumps({v: m["macro_plant_wape_pct"] for v, m in report["final_models"].items()}, ensure_ascii=False))


if __name__ == "__main__":
    main()
