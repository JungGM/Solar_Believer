"""Immutable multi-model prediction experiments and common-hour comparisons."""
from copy import deepcopy
from datetime import date, datetime, time, timedelta, timezone
import math
import json
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import JSON, Date, DateTime, ForeignKey, String, UniqueConstraint, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .db import Base, get_session
from .generation_quality import generation_quality
from .model_analysis import ModelAnalysisCatalog, ModelAnalysisVariant
from .model_artifacts import ModelArtifactBlob
from .models import ModelVersion, Observation, utcnow

KST = timezone(timedelta(hours=9))


class ForecastExperiment(Base):
    __tablename__ = "forecast_lab_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    scope_id: Mapped[str] = mapped_column(String(100), index=True)
    plant: Mapped[dict] = mapped_column(JSON)
    target_date: Mapped[date] = mapped_column(Date)
    input_mode: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(30), default="queued")
    configuration: Mapped[dict] = mapped_column(JSON)
    input_snapshot: Mapped[dict | None] = mapped_column(JSON)
    input_sha256: Mapped[str | None] = mapped_column(String(64))
    cutoff_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(String(1000))


class ForecastExperimentModel(Base):
    __tablename__ = "forecast_lab_models"
    __table_args__ = (UniqueConstraint("experiment_id", "model_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    experiment_id: Mapped[str] = mapped_column(ForeignKey("forecast_lab_runs.id"), index=True)
    model_id: Mapped[str] = mapped_column(String(100))
    definition: Mapped[dict] = mapped_column(JSON)
    artifact_sha256: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(30), default="queued")
    predictions: Mapped[list | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(String(1000))


class PredictionLabWorker(Base):
    __tablename__ = "forecast_lab_workers"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    job_id: Mapped[str | None] = mapped_column(String(36))


router = APIRouter(prefix="/api/v1/prediction-lab", tags=["Prediction experiments"])
DB = Annotated[Session, Depends(get_session)]


def iso(value):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def experiment_header(row):
    return {"id": row.id, "scope_id": row.scope_id,
            "plant": {**row.plant, "data_quality": generation_quality(row.plant.get("source"), row.scope_id)},
            "target_date": row.target_date.isoformat(), "input_mode": row.input_mode,
            "status": row.status, "cutoff_at": iso(row.cutoff_at), "created_at": iso(row.created_at),
            "started_at": iso(row.started_at), "finished_at": iso(row.finished_at),
            "input_sha256": row.input_sha256, "error": row.error,
            "model_ids": row.configuration["model_ids"]}


def available_configuration(session):
    from .model_auto_import import sync_verified_models

    sync_verified_models(session)
    session.commit()
    models = session.scalars(select(ModelAnalysisVariant)).all()
    models.sort(key=lambda m: (int(m.family.removeprefix("Ver")), int(m.id.rsplit("_", 1)[1])))
    rows = session.execute(select(ModelVersion.version, ModelArtifactBlob.manifest)
                           .join(ModelArtifactBlob, ModelVersion.sha256 == ModelArtifactBlob.sha256)).all()
    manifests = dict(rows)
    plants = {}
    choices = []
    catalog = session.get(ModelAnalysisCatalog, "main")
    for row in models:
        definition = row.definition
        source = definition.get("source_artifact", {}).get("version")
        manifest = manifests.get(source)
        if manifest and "architecture" in manifest:
            trained = set(manifest["architecture"].get("meta_unit_normalization_scales", {}))
            mapping = manifest["input_snapshot_manifest"].get("mapping", [])
            supported = {p["scope_id"] for p in mapping if p["scope_id"] in trained}
        elif row.family == "Ver1":
            mapping = catalog.definition.get("plants", []) if catalog else []
            supported = {p["id"] for p in mapping}
            mapping = [{**p, "scope_id": p["id"]} for p in mapping]
        else:
            continue
        for item in mapping:
            scope = item["scope_id"]
            if scope in supported:
                plants[scope] = {"id": scope, "name": item.get("name", scope),
                                 **{k: item[k] for k in ("location_id", "latitude", "longitude", "source") if k in item}}
        choices.append({"id": row.id, "family": row.family, "revision": row.revision,
                        "weighting_mode": definition.get("weighting_mode", "dynamic"),
                        "scope_ids": sorted(supported), "source_version": source or definition.get("evaluation_key")})
    for plant in plants.values():
        plant["data_quality"] = generation_quality(plant.get("source"), plant["id"])
    return choices, sorted(plants.values(), key=lambda p: (p["name"], p["id"]))


@router.get("/options")
def options(session: DB):
    choices, plants = available_configuration(session)
    workers = session.scalars(select(PredictionLabWorker)).all()
    now = utcnow()
    ready = any(now - datetime.fromisoformat(iso(w.heartbeat_at)) < timedelta(minutes=2) for w in workers)
    known = {p["id"] for p in plants}
    recent = session.scalars(select(Observation.scope_id).where(Observation.kind == "generation", ~Observation.is_demo,
        Observation.observed_at >= now - timedelta(days=3)).order_by(Observation.observed_at.desc()).limit(500)).all()
    recommended = next((scope for scope in recent if scope in known), plants[0]["id"] if plants else "")
    return {"models": choices, "plants": plants, "worker_ready": ready, "recommended_scope": recommended,
            "today": now.astimezone(KST).date(), "tomorrow": (now.astimezone(KST) + timedelta(days=1)).date()}


@router.get("/availability")
def availability(scope_id: str, target_date: date, input_mode: Literal["live", "archive"], session: DB):
    from .collection import has_table
    from sqlalchemy import text

    if not has_table(session, "api_weather_locations"):
        return {"coverage": {}, "latest_archive_date": None}
    normalized = session.bind.dialect.name == "postgresql" and session.scalar(text("SELECT current_schema()")) == "public"
    if normalized and has_table(session, "weather_members", schema="api_location"):
        locations = session.execute(text("SELECT DISTINCT location_id FROM api_location.weather_members WHERE scope_id=:scope"),
                                    {"scope":scope_id}).scalars().all()
    else:
        locations = session.execute(text("SELECT location_id FROM api_weather_locations WHERE members @> CAST(:member AS jsonb)"),
                                    {"member": json.dumps([{"scope_id": scope_id}])}).scalars().all()
    if len(locations) != 1:
        return {"coverage": {}, "latest_archive_date": None, "error": "예보 좌표 연결을 확인하세요."}
    first = datetime.combine(target_date, time.min, KST)
    mode = "live_forecast" if input_mode == "live" else "historical_fixed_lead"
    rows = session.execute(text("SELECT model,count(DISTINCT target_at) FROM api_weather_hourly "
        "WHERE location_id=:location AND target_at>:first AND target_at<=:last AND mode=:mode "
        "AND (lead_days=1 OR lead_days IS NULL) GROUP BY model"),
        {"location": locations[0], "first": first, "last": first + timedelta(days=1), "mode": mode}).all()
    # A day is usable only when both forecasts have all 24 interval-ending hours
    # for both trained lead inputs. A last timestamp alone can name a partial day.
    latest = session.execute(text("""WITH complete_inputs AS (
        SELECT ((target_at AT TIME ZONE 'Asia/Seoul') - interval '1 hour')::date AS day,
               model,lead_days
        FROM api_weather_hourly WHERE location_id=:location AND mode='historical_fixed_lead'
          AND model IN ('jma_gsm','gfs_global') AND lead_days IN (1,2)
        GROUP BY day,model,lead_days HAVING count(DISTINCT target_at)=24
    ), complete_days AS (
        SELECT day FROM complete_inputs GROUP BY day HAVING count(*)=4
    ) SELECT max(day) FROM complete_days"""), {"location": locations[0]}).scalar()
    return {"coverage": dict(rows), "latest_archive_date": latest}


class ExperimentRequest(BaseModel):
    scope_id: str = Field(min_length=1, max_length=100)
    target_date: date
    model_ids: list[str] = Field(min_length=1, max_length=12)
    input_mode: Literal["live", "archive"] = "live"
    refresh_weather: bool = True


@router.post("/experiments", status_code=202)
def create_experiment(request: ExperimentRequest, session: DB):
    if len(set(request.model_ids)) != len(request.model_ids):
        raise HTTPException(422, "같은 모델을 중복 선택할 수 없습니다.")
    today = utcnow().astimezone(KST).date()
    if request.input_mode == "live" and not today <= request.target_date <= today + timedelta(days=7):
        raise HTTPException(422, "최신 예보 실험은 오늘부터 7일 이내의 날짜를 선택하세요.")
    if request.input_mode == "archive" and request.target_date >= today:
        raise HTTPException(422, "과거 예보 재현은 오늘 이전 날짜를 선택하세요.")
    choices, plants = available_configuration(session)
    known = {m["id"]: m for m in choices}
    if any(m not in known for m in request.model_ids):
        raise HTTPException(422, "실행할 수 없는 모델이 포함되어 있습니다.")
    if any(request.scope_id not in known[m]["scope_ids"] for m in request.model_ids):
        raise HTTPException(422, "선택 모델이 모두 학습한 발전소를 선택하세요.")
    plant = next((p for p in plants if p["id"] == request.scope_id), None)
    if plant is None:
        raise HTTPException(422, "발전소 정보를 찾을 수 없습니다.")
    identifier = str(uuid4())
    run = ForecastExperiment(id=identifier, scope_id=request.scope_id, plant=plant,
            target_date=request.target_date, input_mode=request.input_mode, status="queued",
            configuration={"model_ids": request.model_ids, "refresh_weather": request.refresh_weather})
    session.add(run)
    session.flush()
    for model_id in request.model_ids:
        definition = session.get(ModelAnalysisVariant, model_id)
        session.add(ForecastExperimentModel(experiment_id=identifier, model_id=model_id,
                    definition={**deepcopy(definition.definition), "revision": definition.revision}, status="queued"))
    session.commit()
    return experiment_header(run)


@router.get("/experiments")
def experiments(session: DB, limit: int = Query(default=40, ge=1, le=100)):
    rows = session.scalars(select(ForecastExperiment).order_by(ForecastExperiment.created_at.desc()).limit(limit)).all()
    return {"experiments": [experiment_header(row) for row in rows]}


def comparison(predictions, actual):
    """Compare every successful model on the same timestamps, including zero actuals."""
    valid = {key: value for key, value in actual.items() if value is not None and math.isfinite(value) and value >= 0}
    sets = [set(p) for p in predictions.values()]
    common = sorted(set.intersection(set(valid), *sets)) if sets else []
    scores = {}
    for model_id, values in predictions.items():
        errors = [values[t] - valid[t] for t in common]
        absolute = sum(abs(v) for v in errors)
        denominator = sum(abs(valid[t]) for t in common)
        scores[model_id] = {"paired_hours": len(common),
            "mae": absolute / len(common) if common else None,
            "rmse": math.sqrt(sum(v * v for v in errors) / len(common)) if common else None,
            "wape": 100 * absolute / denominator if common and denominator > 0 else None,
            "bias": sum(errors) / len(common) if common else None,
            "actual_paired_total": sum(valid[t] for t in common) if common else None,
            "predicted_paired_total": sum(values[t] for t in common) if common else None}
    return common, scores


@router.get("/experiments/{identifier}")
def experiment_detail(identifier: str, session: DB):
    run = session.get(ForecastExperiment, identifier)
    if run is None:
        raise HTTPException(404, "예측 실험을 찾을 수 없습니다.")
    models = session.scalars(select(ForecastExperimentModel).where(ForecastExperimentModel.experiment_id == identifier)
                              .order_by(ForecastExperimentModel.id)).all()
    start = datetime.combine(run.target_date, time.min, KST).astimezone(timezone.utc)
    end = start + timedelta(days=1)
    actual = {}
    actual_ids = {}
    records = session.scalars(select(Observation).where(Observation.kind == "generation", ~Observation.is_demo,
        Observation.scope_id == run.scope_id, Observation.observed_at >= start, Observation.observed_at < end,
        Observation.available_at <= utcnow()).order_by(Observation.available_at, Observation.id)).all()
    for row in records:
        value = row.values.get("generation_raw")
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:
            at = datetime.fromisoformat(iso(row.observed_at)).astimezone(KST)
            if at.minute or at.second or at.microsecond:
                continue
            key = at.strftime("%H:00")
            actual[key] = float(value)
            actual_ids[key] = row.id
    predicted = {}
    for row in models:
        if row.predictions and row.status == "completed":
            predicted[row.model_id] = {point["hour"]: point["prediction_raw"] for point in row.predictions}
    common, scores = comparison(predicted, actual)
    series = [{"hour": f"{hour:02d}:00", "actual": actual.get(f"{hour:02d}:00"),
               "evaluated": f"{hour:02d}:00" in common,
               **{model_id: values.get(f"{hour:02d}:00") for model_id, values in predicted.items()}}
              for hour in range(24)]
    return {**experiment_header(run), "unit": "원천 단위", "series": series,
            "actual_hours": len(actual), "paired_hours": len(common), "actual_record_ids": actual_ids,
            "evaluated_at": utcnow(), "input_snapshot": run.input_snapshot,
            "models": [{"model_id": row.model_id, "revision": row.definition["revision"], "status": row.status,
                "artifact_sha256": row.artifact_sha256, "error": row.error,
                "predicted_hours": len(row.predictions or []),
                "predicted_total": sum(p["prediction_raw"] for p in row.predictions) if row.predictions else None,
                "metrics": scores.get(row.model_id), "predictions": row.predictions} for row in models]}
