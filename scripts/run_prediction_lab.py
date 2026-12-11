"""Run queued, frozen-input prediction experiments in the installed model environment."""
import argparse
from datetime import datetime, timedelta
import gc
import hashlib
import json
import os
from pathlib import Path
import time
from types import SimpleNamespace

import joblib
import numpy as np
import pandas as pd
from sqlalchemy import select
from threadpoolctl import threadpool_limits

from backend.app.db import session_factory
from backend.app.model_artifacts import restore_model
from backend.app.models import ModelVersion, utcnow
from backend.app.prediction_lab import ForecastExperiment, ForecastExperimentModel, PredictionLabWorker, KST
from scripts.postgres_store import connect_postgres
from scripts.solar_dataset import WEATHER, features

ROOT = Path(__file__).resolve().parents[1]


def heartbeat(job_id=None):
    with session_factory()() as session, session.begin():
        row = session.get(PredictionLabWorker, "default")
        if row is None:
            row = PredictionLabWorker(id="default", heartbeat_at=utcnow())
            session.add(row)
        row.heartbeat_at, row.job_id = utcnow(), job_id


def refresh_live(location, target_date, models):
    from scripts.collect_open_meteo import Collector, QuotaWait
    collector = Collector(SimpleNamespace(daily_budget=9000, no_live=False))
    try:
        for model in models:
            task = {"location_id": location["location_id"], "model": model, "mode": "live_forecast",
                    "lead_days": 0, "start_date": target_date - timedelta(days=1),
                    "end_date": target_date + timedelta(days=1)}
            try:
                if not collector.fetch(task, location):
                    print(json.dumps({"weather_refresh_failed": model}), flush=True)
            except QuotaWait:
                print(json.dumps({"weather_quota_wait": model}), flush=True)
                break
    finally:
        collector.store.conn.close()


def freeze_inputs(run, definitions):
    """Only forecasts and registered locations are read here; no generation labels."""
    first = datetime.combine(run.target_date, datetime.min.time(), KST)
    end = first + timedelta(days=1)
    with connect_postgres() as conn:
        locations = conn.execute("SELECT location_id,latitude,longitude,members FROM api_weather_locations "
                                 "WHERE members @> %s::jsonb", (json.dumps([{"scope_id": run.scope_id}]),)).fetchall()
    if len(locations) != 1:
        raise ValueError("발전소의 검증된 예보 좌표 연결이 없거나 중복됩니다.")
    location_id, lat, lon, _ = locations[0]
    location = {"location_id": location_id, "latitude": lat, "longitude": lon}
    needs_gfs = any(d.get("source_artifact", {}).get("version", "").startswith(("Ver3_", "Ver4_"))
                    for d in definitions)
    models = ["jma_gsm"] + (["gfs_global"] if needs_gfs else [])
    if run.input_mode == "live" and run.configuration.get("refresh_weather"):
        refresh_live(location, run.target_date, models)
    cutoff = utcnow()
    sources, weather = [], {}
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET statement_timeout='30s'")
        for model in models:
            prefix = "jma" if model == "jma_gsm" else "gfs"
            for lead in (1, 2):
                if run.input_mode == "archive":
                    condition, extra = "mode='historical_fixed_lead' AND lead_days=%s", (lead,)
                    received_cutoff = cutoff
                else:
                    condition, extra = "mode='live_forecast'", ()
                    received_cutoff = cutoff - timedelta(days=lead - 1)
                rows = conn.execute("""SELECT DISTINCT ON (target_at) target_at,variables,request_id,
                    reference_at,received_at FROM api_weather_hourly WHERE location_id=%s AND model=%s
                    AND target_at>%s AND target_at<=%s AND received_at<=%s AND """ + condition +
                    " ORDER BY target_at,received_at DESC,request_id DESC",
                    (location_id, model, first - timedelta(hours=3), end, received_cutoff, *extra)).fetchall()
                for target, values, request, reference, received in rows:
                    weather[(prefix, lead, target)] = values
                    sources.append({"model": model, "input_lead": lead, "target_end": target.isoformat(),
                        "request_id": request, "reference_at": reference.isoformat() if reference else None,
                        "received_at": received.isoformat()})
    records = []
    for offset in range(-3, 24):
        at = first + timedelta(hours=offset)
        record = {"scope_id": run.scope_id, **location, "target_start": at.isoformat()}
        for prefix in ("jma", "gfs"):
            for lead in (1, 2):
                values = weather.get((prefix, lead, at + timedelta(hours=1)), {})
                record.update({f"{prefix}{lead}_{key}": values.get(key) for key in WEATHER})
                for lag in (1, 3):
                    previous = weather.get((prefix, lead, at + timedelta(hours=1 - lag)), {})
                    for key in ("temperature_2m", "cloud_cover", "shortwave_radiation"):
                        record[f"{prefix}{lead}_past{lag}h_{key}"] = previous.get(key)
        records.append(record)
    coverage = {prefix: sum(any(row[f"{prefix}1_{key}"] is not None for key in
                    ("temperature_2m", "cloud_cover")) for row in records[3:]) for prefix in ("jma", "gfs")}
    return {"rows": records, "weather_sources": sources, "cutoff_at": cutoff.isoformat(),
            "coverage": coverage, "location": location,
            "contract": "archived_fixed_lead_replay" if run.input_mode == "archive" else "frozen_live_snapshots",
            "input_policy": "과거 고정 24/48h 예보 재현 · 당시 입수 가능성은 미검증" if run.input_mode == "archive" else
                "기준시각까지 수신한 최신 예보와 24시간 이전 수신본 · 학습의 고정 24/48h 입력과 다른 운영 실험",
            "missing_values": "수신되지 않은 변수·이전 수신본은 결측으로 유지하며 모델의 저장된 전처리를 사용",
            "generation_labels_used": False}


def checked_model(definition):
    source = definition.get("source_artifact")
    if source:
        with session_factory()() as session:
            row = session.scalar(select(ModelVersion).where(ModelVersion.version == source["version"]))
            if row is None or row.sha256 != source["sha256"]:
                raise ValueError("저장된 모델 해시가 실행 요청 당시 모델과 일치하지 않습니다.")
            expected = row.sha256
            path = (ROOT / "artifacts" / row.artifact_path).resolve()
            if not path.is_relative_to((ROOT / "artifacts").resolve()):
                raise ValueError("Invalid model path")
            if not path.exists():
                path = restore_model(session, source["version"], ROOT / "artifacts")
    else:
        version = definition.get("evaluation_key")
        if version not in ("Ver1", "Ver2"):
            raise ValueError("모델 파일의 등록 근거를 찾을 수 없습니다.")
        directory = ROOT / "artifacts/jma_20261031"
        manifest = json.loads((directory / f"{version}_artifact.json").read_text(encoding="utf-8"))
        expected, path = manifest["sha256"], directory / f"{version}.joblib"
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != expected:
        raise ValueError("모델 파일의 SHA-256 검증에 실패했습니다.")
    return joblib.load(path), digest


def predict_model(model, definition, frame):
    if definition.get("weighting_mode") != "fixed":
        result, weights = model.predict(frame)
        return result, weights
    names = list(model.experts)
    configured = {e["id"]: next(iter(e["weight"].values())) for e in definition["experts"]}
    if set(names) != set(configured) or sum(configured.values()) <= 0:
        raise ValueError("개별 모델 구성과 저장된 비중이 일치하지 않습니다.")
    coefficients = np.array([configured[n] for n in names], dtype=float)
    coefficients /= coefficients.sum()
    if hasattr(model, "feature_frame"):
        X = model.feature_frame(frame).reindex(columns=model.feature_names, fill_value=0)
        plants = frame.scope_id.to_numpy()
        if set(plants) - set(model.stack.scales) or set(plants) & set(model.excluded):
            raise ValueError("학습에 포함되지 않았거나 제외된 발전소입니다.")
        P = np.column_stack([e.predict(X, plants) for e in model.experts.values()])
        values = P @ coefficients
        values[np.isin(plants, list(model.stack.zero_only_plants))] = 0
    else:
        X = features(frame).reindex(columns=model.feature_names, fill_value=0)
        if set(frame.scope_id) - set(model.scales):
            raise ValueError("학습에 포함되지 않은 발전소입니다.")
        P = np.column_stack([e.predict(X) for e in model.experts.values()])
        values = (P @ coefficients) * frame.scope_id.map(model.scales).to_numpy()
    values = np.where(X.solar_elevation.to_numpy() < -6, 0, np.maximum(values, 0))
    result = frame[["scope_id", "target_start"]].reset_index(drop=True)
    result["prediction_raw"] = values
    return result, pd.DataFrame(np.tile(coefficients, (len(frame), 1)), columns=names)


def execute(identifier):
    with session_factory()() as session:
        run = session.get(ForecastExperiment, identifier)
        models = session.scalars(select(ForecastExperimentModel).where(
            ForecastExperimentModel.experiment_id == identifier).order_by(ForecastExperimentModel.id)).all()
        if run.input_snapshot is None:
            frozen = freeze_inputs(run, [m.definition for m in models])
            run.input_snapshot = frozen
            run.input_sha256 = hashlib.sha256(json.dumps(frozen, sort_keys=True, ensure_ascii=False,
                                                        allow_nan=False).encode()).hexdigest()
            run.cutoff_at = datetime.fromisoformat(frozen["cutoff_at"])
            session.commit()
        frozen = run.input_snapshot
        frame = pd.DataFrame(frozen["rows"])
        frame["target_start"] = pd.to_datetime(frame.target_start, utc=True)
        target_date = run.target_date
        for record in models:
            heartbeat(identifier)
            record.status = "running"
            session.commit()
            try:
                if frozen["coverage"]["jma"] != 24:
                    raise ValueError(f"JMA 기본 예보가 {frozen['coverage']['jma']}/24시간입니다. 예보가 모두 수집된 뒤 다시 실행하세요.")
                version = record.definition.get("source_artifact", {}).get("version", "")
                if version.startswith(("Ver3_", "Ver4_")) and frozen["coverage"]["gfs"] != 24:
                    raise ValueError(f"GFS 기본 예보가 {frozen['coverage']['gfs']}/24시간입니다.")
                model, digest = checked_model(record.definition)
                if target_date <= date_from_training(model.training_end):
                    raise ValueError("학습 종료일 이후의 날짜만 예측·비교할 수 있습니다.")
                with threadpool_limits(limits=2):
                    values, weights = predict_model(model, record.definition, frame)
                mask = values.target_start.dt.tz_convert(KST).dt.date == target_date
                values, weights = values.loc[mask].reset_index(drop=True), weights.loc[mask].reset_index(drop=True)
                if len(values) != 24 or not np.isfinite(values.prediction_raw).all() or (values.prediction_raw < 0).any():
                    raise ValueError("모델 출력이 24시간 유효한 발전량을 반환하지 않았습니다.")
                output = []
                for index, point in values.iterrows():
                    output.append({"hour": point.target_start.tz_convert(KST).strftime("%H:00"),
                        "target_start": point.target_start.isoformat(), "prediction_raw": float(point.prediction_raw),
                        "expert_weights": {str(k): float(v) for k, v in weights.iloc[index].items()}})
                json.dumps(output, allow_nan=False)
                record.predictions, record.artifact_sha256, record.status = output, digest, "completed"
                del model
                gc.collect()
            except Exception as error:
                record.status = "failed"
                record.error = str(error)[:1000] if isinstance(error, ValueError) else f"모델 실행 오류: {type(error).__name__}"
                print(json.dumps({"job": identifier, "model": record.model_id, "error": record.error}, ensure_ascii=True), flush=True)
            session.commit()
        success = sum(m.status == "completed" for m in models)
        run.status = "completed" if success == len(models) else "partial" if success else "failed"
        run.finished_at = utcnow()
        session.commit()


def date_from_training(value):
    return pd.Timestamp(value).date()


def run_once():
    heartbeat()
    with session_factory()() as session, session.begin():
        row = session.scalar(select(ForecastExperiment).where(ForecastExperiment.status == "queued")
            .order_by(ForecastExperiment.created_at).with_for_update(skip_locked=True).limit(1))
        if row is None:
            return False
        identifier = row.id
        row.status, row.started_at = "running", utcnow()
    try:
        execute(identifier)
    except Exception as error:
        with session_factory()() as session, session.begin():
            row = session.get(ForecastExperiment, identifier)
            row.status, row.finished_at = "failed", utcnow()
            row.error = str(error)[:1000] if isinstance(error, ValueError) else f"실험 준비 오류: {type(error).__name__}"
            for model in session.scalars(select(ForecastExperimentModel).where(
                    ForecastExperimentModel.experiment_id == identifier,
                    ForecastExperimentModel.status.in_(["queued", "running"]))):
                model.status, model.error = "failed", row.error
        print(json.dumps({"job": identifier, "failed": type(error).__name__}), flush=True)
    heartbeat()
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--poll", type=float, default=2)
    args = parser.parse_args()
    os.chdir(ROOT)
    with connect_postgres() as lock:
        if not lock.execute("SELECT pg_try_advisory_lock(731209421)").fetchone()[0]:
            raise RuntimeError("Prediction worker already running")
        lock.commit()
        # The lock guarantees that an interrupted previous owner cannot still be executing.
        with session_factory()() as session, session.begin():
            for run in session.scalars(select(ForecastExperiment).where(ForecastExperiment.status == "running")):
                run.status = "queued"
        while True:
            run_once()
            if args.once:
                break
            time.sleep(max(1, args.poll))


if __name__ == "__main__":
    main()
