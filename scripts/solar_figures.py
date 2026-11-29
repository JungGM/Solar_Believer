"""Export presentation-ready figures and paired daily-block uncertainty estimates."""
from pathlib import Path
import hashlib
import json

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from scripts.solar_dataset import save_json


def main():
    root = Path("artifacts/jma_20261031")
    dest = Path("docs/reports/jma_20261031")
    figures = dest / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    report = json.loads((root / "evaluation.json").read_text(encoding="utf-8"))
    parallel_log = root / "parallel_fit_log.json"
    if parallel_log.exists():
        primary = json.loads((root / "fit_log.json").read_text(encoding="utf-8"))
        extra = json.loads(parallel_log.read_text(encoding="utf-8"))
        merged = {r["checkpoint"]: r for r in extra + primary}
        save_json(root / "fit_log.json", list(merged.values()))
        save_json(dest / "fit_log.json", list(merged.values()))
        execution = root / "parallel_execution.json"
        if execution.exists():
            (dest / "parallel_execution.json").write_bytes(execution.read_bytes())
        execution = root / "parallel_final_execution.json"
        if execution.exists():
            (dest / "parallel_final_execution.json").write_bytes(execution.read_bytes())
    manifest = json.loads((root / "snapshot/snapshot.json").read_text(encoding="utf-8"))
    summary = {k: v for k, v in manifest.items() if k not in {"mapping", "weather"}}
    summary["weather"] = [{k: v for k, v in w.items() if k != "request_ids"} |
                          {"unique_source_requests": len(w["request_ids"])} for w in manifest["weather"]]
    summary["training_plants"] = report["plants"]
    summary["test_plants"] = report["test_plants"]
    save_json(dest / "snapshot_summary.json", summary)
    environment_path = dest / "environment.json"
    environment = json.loads(environment_path.read_text(encoding="utf-8"))
    environment["training_code_sha256"] = {name: hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in [
        "scripts/solar_dataset.py", "scripts/solar_experts.py", "scripts/train_solar_jma.py",
        "scripts/pretrain_solar_experts.py", "scripts/pretrain_solar_final.py", "scripts/predict_solar_jma.py"]}
    save_json(environment_path, environment)
    architecture = json.loads((dest / "architecture.json").read_text(encoding="utf-8"))
    for i, expert in enumerate(architecture["specialists"]):
        fitted = joblib.load(root / "checkpoints" / f"expert{i}_full_20261031.joblib")
        expert["estimator_class"] = type(fitted.model).__name__
        expert["fitted_estimator_params"] = fitted.model.get_params()
        expert["training_response_winsorization"] = dict(quantile=fitted.response_quantile,
            fitted_upper_bound=fitted.response_upper_bound, evaluation_targets_modified=False)
        transformed_names = list(fitted.columns)
        if hasattr(fitted, "imputer"):
            transformed_names = fitted.imputer.get_feature_names_out(fitted.columns).tolist()
        if fitted.family == "catboost":
            transformed_names.append("plant_category")
        expert["transformed_feature_names"] = transformed_names
        expert["input_feature_count"] = len(transformed_names)
        if hasattr(fitted.model, "feature_importances_"):
            importance = np.asarray(fitted.model.feature_importances_)
            expert["native_feature_importance"] = sorted(
                [dict(feature=n, value=float(v)) for n, v in zip(transformed_names, importance)],
                key=lambda r: r["value"], reverse=True)
            expert["importance_note"] = "algorithm-native importance; scale differs across algorithms, not causal"
        if fitted.family == "mlp":
            expert["neural_structure"] = dict(hidden_layers=fitted.model.hidden_layer_sizes,
                fitted_iterations=int(fitted.model.n_iter_), max_iterations=fitted.model.max_iter,
                final_training_loss=float(fitted.model.loss_))
        expert["preprocessing"] = dict(
            median_imputation=hasattr(fitted, "imputer"), standard_scaling=hasattr(fitted, "scaler"),
            native_plant_category=fitted.family == "catboost", physical_residual=fitted.family == "hist")
        del fitted
    architecture["evaluation_gates"] = {}
    for version in ("Ver1", "Ver2"):
        stack = joblib.load(root / f"{version}_evaluation_stack.joblib")
        architecture["evaluation_gates"][version] = dict(
            count=len(stack.gates), temperature=stack.temperature,
            estimator_params=stack.gates[0].get_params(), features=stack.gates[0].feature_name_)
    save_json(dest / "architecture.json", architecture)
    plt.rcParams.update({"font.family": "Malgun Gothic", "axes.unicode_minus": False,
                         "figure.dpi": 140, "savefig.dpi": 180, "font.size": 10})
    metrics = {**report["experts"], **report["final_models"], "계절 기준모델": report["baseline"]}
    order = sorted(metrics, key=lambda n: metrics[n]["daylight_scale_normalized_mae"], reverse=True)
    colors = ["#dc7633" if n.startswith("Ver") else "#85929e" if n == "계절 기준모델" else "#2874a6" for n in order]
    fig, ax = plt.subplots(figsize=(10, 6), layout="constrained")
    values = [metrics[n]["daylight_scale_normalized_mae"] for n in order]
    bars = ax.barh(order, values, color=colors)
    ax.bar_label(bars, fmt="%.4f", padding=5)
    ax.set_xlim(0, max(values) * 1.15)
    ax.set_xlabel("주간 MAE / 발전소별 학습구간 원시 발전량 99백분위 (낮을수록 좋음)")
    ax.set_title("JMA 태양광 모델 독립 시험: 2026년 7~10월")
    ax.spines[["top", "right"]].set_visible(False)
    fig.savefig(figures / "model_comparison.png")
    plt.close(fig)
    names = list(report["experts"])
    # Daylight weights have direct predictive relevance; night output is physically zeroed.
    daylight_weights = {r["version"]: {n: r[n] for n in names} for r in
                        report["conditional_weights"]["daylight"] if r["daylight"]}
    report["mean_daylight_weights"] = daylight_weights
    arr = np.asarray([[daylight_weights[v][n] for n in names] for v in ("Ver1", "Ver2")])
    fig, ax = plt.subplots(figsize=(12, 3.3), layout="constrained")
    im = ax.imshow(arr, cmap="Blues", vmin=0, vmax=max(.25, arr.max()), aspect="auto")
    ax.set_xticks(range(len(names)), names, rotation=25, ha="right")
    ax.set_yticks([0, 1], ["최종 Ver1", "최종 Ver2"])
    for i in range(2):
        for j in range(len(names)):
            ax.text(j, i, f"{arr[i,j]:.1%}", ha="center", va="center", color="white" if arr[i,j] > arr.max() * .65 else "black")
    ax.set_title("주간 동적 스태킹 비중의 시험 구간 평균 — 실제 비중은 입력마다 변함")
    fig.colorbar(im, ax=ax, label="평균 비중")
    fig.savefig(figures / "daylight_stacking_weights.png")
    plt.close(fig)
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), layout="constrained", sharey=True)
    cloud_order = ["clear", "mixed", "cloudy"]
    for ax, version in zip(axes, ("Ver1", "Ver2")):
        rows = {r["cloud_regime"]: r for r in report["conditional_weights"]["cloud_regime"] if r["version"] == version}
        bottom = np.zeros(3)
        for name in names:
            values = np.asarray([rows.get(c, {}).get(name, 0) for c in cloud_order])
            ax.bar(["맑음 <30%", "혼합 30~70%", "흐림 ≥70%"], values, bottom=bottom, label=name)
            bottom += values
        ax.set_ylim(0, 1)
        ax.set_title(version)
        ax.tick_params(axis="x", rotation=15)
    axes[0].set_ylabel("동적 비중의 조건별 평균")
    axes[1].legend(loc="upper left", bbox_to_anchor=(1.01, 1), fontsize=8)
    fig.suptitle("운량에 따라 달라지는 전문가 비중 (전체 시간 기준)")
    fig.savefig(figures / "cloud_regime_weights.png")
    plt.close(fig)

    predictions = pd.read_parquet(root / "test_predictions.parquet")
    split = json.loads((root / "split.json").read_text(encoding="utf-8"))
    frame = pd.read_parquet(root / "snapshot/dataset.parquet", columns=["scope_id", "target_start", "generation_raw"])
    frame = frame[frame.scope_id.isin(split["scales"])].reset_index(drop=True)
    select = (frame.target_start >= pd.Timestamp("2026-07-01", tz="Asia/Seoul"))
    all_elevation = pd.read_parquet(root / "features.parquet", columns=["solar_elevation"]).solar_elevation.to_numpy()
    elevation = all_elevation[select]
    validation = np.load(root / "oof_selection.npz")
    validation_indices, validation_pred = validation["selection_indices"], validation["selection"]
    validation_y = (frame.generation_raw / frame.scope_id.map(split["scales"])).to_numpy()[validation_indices]
    validation_day = all_elevation[validation_indices] > 0
    comparison = {name: float(np.abs(validation_pred[validation_day, i] - validation_y[validation_day]).mean())
                  for i, name in enumerate(names)}
    save_json(dest / "selection_expert_comparison.json", dict(period="2026-01-01/2026-06-30",
        purpose="selection, not untouched final test", expert_daylight_scale_normalized_mae=comparison,
        final_models=json.loads((root / "stack_selection.json").read_text(encoding="utf-8"))))
    if len(elevation) != len(predictions):
        raise ValueError("Prediction/features axis mismatch")
    predictions["daylight"] = elevation > 0
    equal_error = (predictions[names].mean(axis=1) - predictions.generation_raw) / predictions.scale
    equal_mae = float(np.abs(equal_error[predictions.daylight]).mean())
    save_json(dest / "stacking_comparison.json", dict(
        period="untouched 2026-07-01/2026-10-31 test", models=names,
        equal_weight_daylight_scale_normalized_mae=equal_mae,
        dynamic_versions={v: report["final_models"][v]["daylight_scale_normalized_mae"] for v in ("Ver1", "Ver2")},
        note="same eight expert predictions, same evaluation rows; equal mean requires no fitting"))
    selected = report["selected_before_test"]
    raw_error = predictions[[selected, "seasonal_baseline"]].sub(predictions.generation_raw, axis=0).abs()
    normalized_error = raw_error.div(predictions.scale, axis=0)
    day_error = normalized_error[predictions.daylight].copy()
    day_error["day"] = predictions.target_start[predictions.daylight].dt.tz_convert("Asia/Seoul").dt.date
    sums = day_error.groupby("day")[[selected, "seasonal_baseline"]].sum()
    counts = day_error.groupby("day").size().reindex(sums.index).to_numpy()
    rng = np.random.default_rng(42)
    samples = rng.integers(0, len(sums), size=(2000, len(sums)))
    means = sums.to_numpy()[samples].sum(axis=1) / counts[samples].sum(axis=1)[:, None]
    improvement = 1 - means[:, 0] / means[:, 1]
    uncertainty = dict(selected_before_test=selected, independent_calendar_days=len(sums), replicates=2000,
        method="paired KST calendar-day block bootstrap, sampled with replacement; all plants share each block",
        selected_daylight_mae_95_interval=np.quantile(means[:, 0], [.025, .975]).tolist(),
        baseline_daylight_mae_95_interval=np.quantile(means[:, 1], [.025, .975]).tolist(),
        daylight_mae_reduction_fraction_95_interval=np.quantile(improvement, [.025, .975]).tolist(),
        note="error reduction is NOT prediction accuracy or capacity NMAE; historical test only")
    save_json(dest / "uncertainty.json", uncertainty)
    save_json(root / "evaluation.json", report)
    save_json(dest / "evaluation.json", report)
    notes_path = dest / "PRESENTATION_NOTES.md"
    notes = notes_path.read_text(encoding="utf-8")
    marker = "## 발표용 그림과 학습 안정화"
    notes = notes.split(marker)[0].rstrip() + "\n\n" + marker + "\n\n"
    notes += ("학습 응답만 각 적합 구간의 99.99백분위에서 제한했다. 극단값은 원본·검증·시험 정답에서 제거하지 않았다. "
              "제한값과 실제 전처리 후 입력 구조는 architecture.json에 있다.\n\n"
              "![독립 시험 성능 비교](figures/model_comparison.png)\n\n"
              "![주간 동적 평균 비중](figures/daylight_stacking_weights.png)\n\n"
              "![운량별 비중](figures/cloud_regime_weights.png)\n\n"
              "일별 block bootstrap의 오차 구간은 uncertainty.json에 있다. 시험에 포함된 날짜·발전소에 대한 "
              "불확실성 추정이며 미래 운영 정확도를 보장하지 않는다.\n")
    notes += f"\n동일한 8개 전문가를 단순 평균한 경우의 시험 주간 정규화 MAE는 {equal_mae:.6f}이다. "
    notes += "동적 스태킹과의 비교는 stacking_comparison.json에 기록했다.\n"
    profiles = {}
    for version in ("Ver1", "Ver2"):
        profile = root / "predictions" / f"2026-11-03_{version}.json"
        if profile.exists():
            profiles[version] = json.loads(profile.read_text(encoding="utf-8"))
    if profiles:
        save_json(dest / "final_artifact_weight_profiles.json", profiles)
        notes += ("\n## 최종 재학습 산출물의 비중 예시\n\n"
                  "최종 joblib에 2026-11-03 DB 예보만 입력하여 얻은 비중이다. 발전량 실측을 조회하지 않았으며, "
                  "독립 시험 오차와 구분하는 실제 최종 산출물의 입력별 동작 예시다.\n\n"
                  "| 전문가 | 최종 Ver1 주간 평균 | 최종 Ver2 주간 평균 |\n|---|---:|---:|\n")
        for name in names:
            values = [profiles.get(v, {}).get("mean_daylight_weights", {}).get(name, float("nan")) for v in ("Ver1", "Ver2")]
            notes += f"| {name} | {values[0]:.2%} | {values[1]:.2%} |\n"
    notes_path.write_text(notes, encoding="utf-8")
    print(json.dumps(uncertainty, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
