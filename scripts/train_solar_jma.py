"""Train topic experts and two weather-conditioned nonlinear final solar stacks.

Run: python -m scripts.train_solar_jma --output artifacts/jma_20261031 --trials 4
Source DB is read-only. No serving model is activated by this command.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import time

import joblib
import numpy as np
import optuna
import pandas as pd
from threadpoolctl import threadpool_limits

from scripts.solar_dataset import features, save_json, snapshot
from scripts.solar_experts import CATALOG, DynamicStack, Expert, FinalSolarModel, trial_params


def timestamp(value):
    return pd.Timestamp(value, tz="Asia/Seoul").tz_convert("UTC")


def sampled(indices, maximum, seed=42):
    indices = np.asarray(indices)
    if maximum and len(indices) > maximum:
        return np.sort(np.random.default_rng(seed).choice(indices, maximum, replace=False))
    return indices


def score(y, pred, daylight=None):
    y, pred = np.asarray(y), np.asarray(pred)
    error = pred - y
    metrics = dict(rows=len(y), scale_normalized_mae=float(np.mean(np.abs(error))),
                   scale_normalized_rmse=float(np.sqrt(np.mean(error ** 2))),
                   scale_normalized_bias=float(np.mean(error)))
    if daylight is not None:
        mask = np.asarray(daylight)
        metrics["daylight_rows"] = int(mask.sum())
        metrics["daylight_scale_normalized_mae"] = float(np.mean(np.abs(error[mask])))
    return metrics


def physical_night(prediction, X):
    return np.where(X.solar_elevation.to_numpy() < -6, 0, prediction).astype("float32")


class Run:
    def __init__(self, args):
        self.args = args
        self.out = Path(args.output)
        self.out.mkdir(parents=True, exist_ok=True)
        self.started = time.time()

    def progress(self, stage, **details):
        record = dict(stage=stage, elapsed_seconds=round(time.time() - self.started), **details)
        save_json(self.out / "progress.json", record)
        print(json.dumps(record, ensure_ascii=False), flush=True)

    def fit(self, name, params, indices, key):
        path = self.out / "checkpoints" / (key + ".joblib")
        if path.exists():
            return joblib.load(path)
        family = CATALOG[name][0]
        # Forests and MLP have explicit deterministic compute budgets; boosted trees use all rows.
        cap = self.args.forest_rows if family in {"extra", "forest", "mlp"} else 0
        fit_indices = sampled(indices, cap)
        self.progress("fit", model=name, checkpoint=key, rows=len(fit_indices), available_rows=len(indices))
        model = Expert(name, params, self.args.threads)
        with threadpool_limits(limits=self.args.threads):
            model.fit(self.X.iloc[fit_indices], self.y[fit_indices])
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(model, path, compress=3)
        self.fit_log.append(dict(model=name, checkpoint=key, rows=len(fit_indices),
                                 available_rows=len(indices), train_start=self.frame.target_start.iloc[fit_indices].min(),
                                 train_end=self.frame.target_start.iloc[fit_indices].max()))
        save_json(self.out / "fit_log.json", self.fit_log)
        return model

    def predictions(self, name, params, train_indices, target_indices, key):
        path = self.out / "checkpoints" / (key + ".npy")
        if path.exists():
            return np.load(path)
        model = self.fit(name, params, train_indices, key)
        pieces = []
        for chunk in np.array_split(target_indices, max(1, int(np.ceil(len(target_indices) / 70000)))):
            if len(chunk):
                x = self.X.iloc[chunk]
                pieces.append(physical_night(model.predict(x), x))
        prediction = np.concatenate(pieces)
        np.save(path, prediction)
        del model
        gc.collect()
        return prediction

    def execute(self):
        optuna.logging.set_verbosity(optuna.logging.WARNING)
        dataset = self.out / "snapshot/dataset.parquet"
        if dataset.exists():
            self.frame = pd.read_parquet(dataset)
            self.manifest = json.loads((self.out / "snapshot/snapshot.json").read_text(encoding="utf-8"))
        else:
            self.frame, self.manifest = snapshot(self.out / "snapshot")
        frame = self.frame
        frame.target_start = pd.to_datetime(frame.target_start, utc=True)
        # Fixed train-only plant scaling: never use a holdout maximum or nominal capacity.
        initial = frame.target_start < timestamp("2025-01-01") - pd.Timedelta(days=2)
        stats = frame.loc[initial].groupby("scope_id").generation_raw.agg(
            count="count", positive=lambda s: int((s > 0).sum()), scale=lambda s: s.quantile(.99))
        eligible = stats[(stats["count"] >= 1000) & (stats.positive >= 200) & (stats.scale > 0)]
        self.scales = eligible.scale.to_dict()
        excluded = sorted(set(frame.scope_id) - set(self.scales))
        self.frame = frame = frame[frame.scope_id.isin(self.scales)].reset_index(drop=True)
        coverage = frame.groupby(["scope_id", "source", "name", "coordinate_status"]).agg(
            rows=("target_start", "size"), first=("target_start", "min"), last=("target_start", "max")).reset_index()
        save_json(self.out / "data_coverage.json", coverage.to_dict(orient="records"))
        self.y = (frame.generation_raw / frame.scope_id.map(self.scales)).to_numpy(dtype=np.float32)
        self.progress("feature_engineering", rows=len(frame), plants=len(self.scales), excluded_plants=excluded)
        feature_file = self.out / "features.parquet"
        if feature_file.exists():
            self.X = pd.read_parquet(feature_file)
            if len(self.X) != len(frame):
                raise ValueError("Stale feature cache; use a new output directory")
        else:
            self.X = features(frame)
            self.X.to_parquet(feature_file, index=False)
        X = self.X
        self.daylight = X.solar_elevation.to_numpy() > 0
        self.fit_log = json.loads((self.out / "fit_log.json").read_text(encoding="utf-8")) if (
            self.out / "fit_log.json").exists() else []
        self.times = frame.target_start

        def between(start, end, day=False):
            mask = (self.times >= timestamp(start)) & (self.times < timestamp(end))
            if day:
                mask &= self.daylight
            return np.flatnonzero(mask)

        train = np.flatnonzero((self.times < timestamp("2025-01-01") - pd.Timedelta(days=2)) & self.daylight)
        tune = between("2025-01-01", "2025-04-01", True)
        selection = between("2026-01-01", "2026-07-01")
        test = between("2026-07-01", "2026-11-01")
        folds = [("2025-04-01", "2025-07-01"), ("2025-07-01", "2025-10-01"),
                 ("2025-10-01", "2026-01-01")]
        if min(len(train), len(tune), len(selection), len(test)) == 0:
            raise ValueError("Insufficient chronological data")
        save_json(self.out / "split.json", dict(
            requested_start="2022-01-01", requested_end="2026-10-31", training_initial_end="2024-12-29 (48h embargo)",
            hyperparameter_validation="2025-01-01/2025-03-31", oof=folds,
            stack_selection="2026-01-01/2026-06-30", untouched_test="2026-07-01/2026-10-31",
            final_refit_end="2026-10-31", scales=self.scales, excluded_plants=excluded,
            scale_definition="99th percentile of each plant's raw generation before 2025; NOT capacity",
            training_rows=len(train), selection_rows=len(selection), test_rows=len(test)))
        tuning_train = sampled(train, self.args.tuning_rows)
        tuning_val = sampled(tune, 80000)
        params_path = self.out / "expert_params.json"
        best = json.loads(params_path.read_text(encoding="utf-8")) if params_path.exists() else {}
        names = list(CATALOG)
        for number, name in enumerate(names):
            if name in best:
                continue
            family = CATALOG[name][0]
            self.progress("tuning", model=name, trials=self.args.trials)
            trials = self.args.trials if family in {"lightgbm", "xgboost", "catboost", "hist"} else max(2, self.args.trials // 2)
            study = optuna.create_study(direction="minimize", sampler=optuna.samplers.TPESampler(seed=42 + number))

            def objective(trial):
                params = trial_params(family, trial)
                model = Expert(name, params, self.args.threads)
                with threadpool_limits(limits=self.args.threads):
                    model.fit(X.iloc[tuning_train], self.y[tuning_train])
                    prediction = model.predict(X.iloc[tuning_val])
                value = float(np.mean(np.abs(prediction - self.y[tuning_val])))
                self.progress("tuning_trial", model=name, trial=trial.number, validation_mae=value)
                return value

            study.optimize(objective, n_trials=trials, gc_after_trial=True)
            best[name] = dict(params=study.best_params, validation_mae=study.best_value,
                              trials=[dict(number=t.number, params=t.params, score=t.value) for t in study.trials])
            save_json(params_path, best)
        oof_indices = np.concatenate([between(a, b) for a, b in folds])
        oof = np.empty((len(oof_indices), len(names)), dtype=np.float32)
        selection_pred = np.empty((len(selection), len(names)), dtype=np.float32)
        test_pred = np.empty((len(test), len(names)), dtype=np.float32)
        for n, name in enumerate(names):
            offset = 0
            for k, (a, b) in enumerate(folds):
                # 48-hour embargo exceeds the historical 24h reference horizon.
                prior = np.flatnonzero((self.times < timestamp(a) - pd.Timedelta(days=2)) & self.daylight)
                target = between(a, b)
                pred = self.predictions(name, best[name]["params"], prior, target, f"expert{n}_oof{k}")
                oof[offset:offset + len(target), n] = pred
                offset += len(target)
            prior = np.flatnonzero((self.times < timestamp("2026-01-01") - pd.Timedelta(days=2)) & self.daylight)
            selection_pred[:, n] = self.predictions(name, best[name]["params"], prior, selection,
                                                   f"expert{n}_selection")
        np.savez_compressed(self.out / "oof_selection.npz", oof=oof, selection=selection_pred,
                            oof_indices=oof_indices, selection_indices=selection)
        # Neither version/temperature selection nor specialist tuning touches the final test.
        configurations = {}
        stack_selection_mask = (self.times.iloc[oof_indices] <
                                timestamp("2026-01-01") - pd.Timedelta(days=2)).to_numpy()
        for version in ("Ver1", "Ver2"):
            candidates = []
            stack = DynamicStack(names, version=version, threads=self.args.threads)
            self.progress("stack_selection", version=version, oof_rows=len(oof))
            stack.fit(oof[stack_selection_mask], X.iloc[oof_indices[stack_selection_mask]],
                      self.y[oof_indices[stack_selection_mask]])
            for temp in (.025, .05, .1, .2, .4):
                stack.temperature = temp
                p = physical_night(stack.predict(selection_pred, X.iloc[selection]), X.iloc[selection])
                result = score(self.y[selection], p, self.daylight[selection])
                candidates.append(dict(temperature=temp, **result))
            choice = min(candidates, key=lambda x: x["daylight_scale_normalized_mae"])
            configurations[version] = dict(temperature=choice["temperature"], selection=choice,
                                            selection_candidates=candidates)
        selected = min(configurations, key=lambda v: configurations[v]["selection"]["daylight_scale_normalized_mae"])
        save_json(self.out / "stack_selection.json", dict(selected_before_test=selected, versions=configurations))
        prior = np.flatnonzero((self.times < timestamp("2026-07-01") - pd.Timedelta(days=2)) & self.daylight)
        for n, name in enumerate(names):
            test_pred[:, n] = self.predictions(name, best[name]["params"], prior, test, f"expert{n}_test")
        # Historical out-of-sample prediction matrix is the only level-2 training input.
        meta_indices = np.concatenate([oof_indices, selection])
        meta_pred = np.vstack([oof, selection_pred])
        meta_embargo = (self.times.iloc[meta_indices] <
                        timestamp("2026-07-01") - pd.Timedelta(days=2)).to_numpy()
        meta_indices, meta_pred = meta_indices[meta_embargo], meta_pred[meta_embargo]
        report = dict(selected_before_test=selected, experts={}, final_models={},
                      snapshot_sha256=self.manifest["sha256"], rows=len(frame), plants=len(self.scales),
                      test_plants=int(frame.scope_id.iloc[test].nunique()),
                      feature_count=len(X.columns), test_start="2026-07-01", test_end="2026-10-31",
                      metric_note="scale normalized by plant pre-2025 raw p99; not capacity-normalized accuracy",
                      target_unit="provider raw per plant; not certified kWh",
                      evaluation="retrospective fixed-lead forecast validation; not observed operational availability")
        predictions = frame.iloc[test][["scope_id", "target_start", "generation_raw"]].copy()
        predictions["scale"] = predictions.scope_id.map(self.scales)
        for n, name in enumerate(names):
            report["experts"][name] = dict(family=CATALOG[name][0], topic=CATALOG[name][1],
                rationale=CATALOG[name][2], params=best[name]["params"],
                **score(self.y[test], test_pred[:, n], self.daylight[test]))
            predictions[name] = test_pred[:, n] * predictions.scale
        # Train-only seasonal baseline with no future measured weather or target lags.
        local = self.times.dt.tz_convert("Asia/Seoul")
        keys = pd.DataFrame(dict(plant=frame.scope_id, month=local.dt.month, hour=local.dt.hour))
        history = np.flatnonzero(self.times < timestamp("2026-07-01") - pd.Timedelta(days=2))
        climatology = keys.iloc[history].copy()
        climatology["y"] = self.y[history]
        table = climatology.groupby(["plant", "month", "hour"]).y.mean()
        base = keys.iloc[test].join(table, on=["plant", "month", "hour"]).y.fillna(0).to_numpy()
        report["baseline"] = score(self.y[test], base, self.daylight[test])
        predictions["seasonal_baseline"] = base * predictions.scale
        all_weights = []
        for version, config in configurations.items():
            self.progress("test_final_stack", version=version)
            stack = DynamicStack(names, config["temperature"], version, self.args.threads)
            stack.fit(meta_pred, X.iloc[meta_indices], self.y[meta_indices])
            pred = physical_night(stack.predict(test_pred, X.iloc[test]), X.iloc[test])
            weights = stack.weights(test_pred, X.iloc[test])
            report["final_models"][version] = dict(temperature=config["temperature"],
                **score(self.y[test], pred, self.daylight[test]), mean_weights=dict(zip(names, weights.mean(axis=0).tolist())))
            predictions[version] = pred * predictions.scale
            w = pd.DataFrame(weights, columns=names)
            w["version"] = version
            w["month"] = local.iloc[test].dt.month.to_numpy()
            w["hour"] = local.iloc[test].dt.hour.to_numpy()
            w["daylight"] = self.daylight[test]
            cloud = X.jma1_cloud_cover.iloc[test].to_numpy()
            w["cloud_regime"] = np.where(np.isnan(cloud), "missing", np.where(cloud < 30, "clear", np.where(cloud < 70, "mixed", "cloudy")))
            all_weights.append(w)
            joblib.dump(stack, self.out / f"{version}_evaluation_stack.joblib", compress=3)
        weights_frame = pd.concat(all_weights, ignore_index=True)
        breakdown = {}
        for regime in ("month", "hour", "cloud_regime", "daylight"):
            grouped = weights_frame.groupby(["version", regime])[names].mean().reset_index()
            breakdown[regime] = grouped.to_dict(orient="records")
        report["conditional_weights"] = breakdown
        predictions.to_parquet(self.out / "test_predictions.parquet", index=False)
        per_plant = []
        for plant, group in predictions.groupby("scope_id"):
            for name in names + ["Ver1", "Ver2", "seasonal_baseline"]:
                error = (group[name] - group.generation_raw).to_numpy()
                per_plant.append(dict(scope_id=plant, model=name, rows=len(group), raw_mae=float(np.abs(error).mean()),
                                      raw_rmse=float(np.sqrt((error ** 2).mean())),
                                      scale_normalized_mae=float(np.abs(error).mean() / self.scales[plant])))
        save_json(self.out / "per_plant_metrics.json", per_plant)
        save_json(self.out / "evaluation.json", report)
        # Final refit uses all eligible daylight labels through the user's training cutoff.
        experts = {}
        full = np.flatnonzero(self.daylight)
        for n, name in enumerate(names):
            experts[name] = self.fit(name, best[name]["params"], full, f"expert{n}_full_20261031")
        final_meta_pred = np.vstack([meta_pred, test_pred])
        final_meta_indices = np.concatenate([meta_indices, test])
        for version, config in configurations.items():
            self.progress("final_refit_stack", version=version)
            stack = DynamicStack(names, config["temperature"], version, self.args.threads)
            stack.fit(final_meta_pred, X.iloc[final_meta_indices], self.y[final_meta_indices])
            final = FinalSolarModel(version, experts, stack, self.scales, list(X.columns), "2026-10-31")
            path = self.out / f"{version}.joblib"
            joblib.dump(final, path, compress=3)
            # Deserialization + end-to-end inference verifies the actual delivered artifact.
            loaded = joblib.load(path)
            result, w = loaded.predict(frame.tail(48).copy().reset_index(drop=True))
            if not np.isfinite(result.prediction_raw).all() or not np.allclose(w.sum(axis=1), 1):
                raise ValueError("Invalid serialized final model prediction/weight")
            save_json(self.out / f"{version}_artifact.json", dict(version=version,
                sha256=hashlib.file_digest(path.open("rb"), "sha256").hexdigest(), bytes=path.stat().st_size,
                selected_before_test=version == selected, training_end="2026-10-31", prediction_smoke_rows=len(result)))
        self.write_report(report, best)
        self.progress("complete", selected=selected, test=report["final_models"], output=str(self.out.resolve()))
        return report

    def write_report(self, report, best):
        destination = Path("docs/reports/jma_20261031")
        destination.mkdir(parents=True, exist_ok=True)
        for name in ["evaluation.json", "split.json", "expert_params.json", "per_plant_metrics.json", "stack_selection.json",
                     "fit_log.json", "data_coverage.json", "Ver1_artifact.json", "Ver2_artifact.json"]:
            target = destination / name
            target.write_bytes((self.out / name).read_bytes())
        save_json(destination / "environment.json", dict(
            packages={p: importlib.metadata.version(p) for p in ["numpy", "pandas", "scikit-learn", "xgboost",
                "catboost", "lightgbm", "optuna", "pvlib", "joblib", "pyarrow"]},
            command=f"python -m scripts.train_solar_jma --output {self.args.output} --trials {self.args.trials}",
            threads=self.args.threads, tuning_rows=self.args.tuning_rows, forest_mlp_rows=self.args.forest_rows,
            git_head_before_run=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()))
        catalog = []
        for n, name in enumerate(CATALOG):
            model = joblib.load(self.out / "checkpoints" / f"expert{n}_full_20261031.joblib")
            catalog.append(dict(name=name, family=model.family, topic=model.topic,
                                feature_columns=model.columns, rationale=model.rationale, params=best[name]["params"]))
        save_json(destination / "architecture.json", dict(
            specialists=catalog, final_outputs=["Ver1", "Ver2"],
            Ver1="8 specialist predictions + compact solar/cloud/season context -> 8 nonlinear error gates -> softmax mixture",
            Ver2="8 specialist predictions + extended weather/forecast-revision context -> deeper nonlinear error gates -> softmax mixture",
            weight_formula="w_i(x)=exp(-max(g_i(x),0)/T)/sum_j exp(-max(g_j(x),0)/T)",
            prediction_formula="normalized prediction=sum_i w_i(x)*expert_i(x); raw prediction=normalized*plant_scale",
            gate_training="past-only OOF absolute errors; dynamic weights are not constant global coefficients"))
        summary = ["# JMA 태양광 최종 모델 — 발표용 실험 기록", "",
            f"검증 전에 선택한 최종 후보: **{report['selected_before_test']}**. 학습 범위: 2022-01-01~2026-10-31 KST.", "",
            "개별 모델은 기상·특성 주제별 전문가이며, Ver1·Ver2는 전문가들을 동적 비선형 스태킹하여 발전량을 출력하는 최종 모델이다.", "",
            "```mermaid", "flowchart LR", '  J["DB JMA 24h/48h 과거 예보"] --> F["시간정합 · 태양위치 · 주제별 특성공학"]']
        for n, name in enumerate(CATALOG):
            summary += [f'  F --> E{n}["{name}"]', f'  E{n} --> S["동적 비선형 스태킹 Ver1 / Ver2"]']
        summary += ['  F --> C["날씨 · 계절 · 시간대 조건"]', '  C --> S', '  S --> Y["최종 발전량 예측 + 모델별 비중"]', "```", "",
            "## 시간 순 검증", "",
            "2022~2024: 초기 학습 및 발전소별 스케일 고정. 2025년 1~3월: 모델별 튜닝. 2025년 4~12월: 분기별 과거 전용 OOF. "
            "2026년 1~6월: 최종 구조·온도 선택. 2026년 7~10월: 최종 시험. 평가 이후 10월 31일까지 최종 재학습.", "",
            "스케일은 발전소별 2025년 이전 원시 발전량의 99백분위이며 설비용량이 아니다. 원시 단위가 공급처별로 미검증이므로 "
            "통합 지표를 용량 NMAE나 정확도 %로 표시하지 않는다. 발전소별 원시 MAE/RMSE는 별도 JSON에 기록한다.", "",
            "| 모델 | 시험 주간 정규화 MAE | 시험 전체 정규화 MAE |", "|---|---:|---:|"]
        for name, m in {**report["experts"], **report["final_models"], "계절 기준모델": report["baseline"]}.items():
            summary.append(f"| {name} | {m['daylight_scale_normalized_mae']:.6f} | {m['scale_normalized_mae']:.6f} |")
        summary += ["", "## 동적 비중", "", "아래 수치는 손대지 않은 시험 구간 전체의 평균이다. 실제 비중은 입력마다 달라진다. "
                    "계절(월)·시간대·운량·주간별 비중은 evaluation.json의 conditional_weights에 있다.", "",
                    "| 개별 모델 | Ver1 평균 비중 | Ver2 평균 비중 |", "|---|---:|---:|"]
        for name in CATALOG:
            summary.append(f"| {name} | {report['final_models']['Ver1']['mean_weights'][name]:.2%} | "
                           f"{report['final_models']['Ver2']['mean_weights'][name]:.2%} |")
        summary += ["", "## 자료와 한계", "",
            f"학습 대상 {report['plants']}개 발전소, 결합된 {report['rows']:,}행. 독립 시험 자료가 있는 발전소는 {report['test_plants']}개. "
            f"스냅샷 SHA-256: `{report['snapshot_sha256']}`.", "",
            "고정 24/48시간 전 예보의 과거 모의 검증이다. reference_at은 수집기가 대상시각에서 lead를 뺀 값이며 실제 발표/입수 시각으로 인증되지 않았다. "
            "전날 하나의 발표본으로 다음날 전체를 예측한 운영 성능과 구분한다. 관측 기상·재분석을 예보로 대체하지 않는다. "
            "JMA 일사량 결측을 0으로 채우지 않으며, 태양 위치로 계산한 맑은하늘·구름 보정값은 물리 근사임을 명시한다.", "",
            "현재 발전소 좌표 매핑을 역사 기간에 적용한다. site_representative 좌표 및 이전 기간 설비·좌표 변경 미확인은 한계다. "
            "평가 결과는 재학습 전 모델에서 산출했고, 최종 joblib은 전체 기간으로 재학습하여 해당 시험 구간을 다시 독립 평가할 수 없다.", "",
            "원본 DB·학습 데이터·모델 바이너리는 Git에 넣지 않는다. 실행 코드는 scripts/solar_*.py와 train_solar_jma.py, "
            "발표용 구조·변수·하이퍼파라미터·오차·비중·해시는 이 폴더의 JSON에 보존한다. 최종 모델 파일은 artifacts/jma_20261031/Ver1.joblib, Ver2.joblib이다."]
        (destination / "PRESENTATION_NOTES.md").write_text("\n".join(summary) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="artifacts/jma_20261031")
    parser.add_argument("--trials", type=int, default=4)
    parser.add_argument("--threads", type=int, default=6)
    parser.add_argument("--tuning-rows", type=int, default=140000)
    parser.add_argument("--forest-rows", type=int, default=220000)
    args = parser.parse_args()
    os.environ.setdefault("OMP_NUM_THREADS", str(args.threads))
    Run(args).execute()


if __name__ == "__main__":
    main()
