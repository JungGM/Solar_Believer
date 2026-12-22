"""Stored fleet forecasts. Reads never run models or contact weather providers."""
from datetime import date, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import JSON, Date, DateTime, ForeignKey, String, UniqueConstraint, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .collection import generation_display
from .dashboard import KST, UTC, aware
from .db import Base, get_session
from .models import Observation, utcnow


class AutoForecastInput(Base):
    __tablename__ = "forecast_auto_inputs"
    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    target_date: Mapped[date] = mapped_column(Date, index=True)
    cutoff_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict] = mapped_column(JSON, deferred=True)


class AutoForecastRun(Base):
    __tablename__ = "forecast_auto_runs"
    __table_args__ = (UniqueConstraint("input_sha256", "model_sha256", "model_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    input_sha256: Mapped[str] = mapped_column(ForeignKey("forecast_auto_inputs.sha256"))
    model_id: Mapped[str] = mapped_column(String(100))
    model_sha256: Mapped[str] = mapped_column(String(64))
    target_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(30))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(String(1000))
    coverage: Mapped[dict] = mapped_column(JSON, default=dict)


class AutoForecastOutput(Base):
    __tablename__ = "forecast_auto_outputs"
    __table_args__ = (UniqueConstraint("run_id", "scope_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("forecast_auto_runs.id"), index=True)
    scope_id: Mapped[str] = mapped_column(String(100), index=True)
    source: Mapped[str] = mapped_column(String(100))
    predictions: Mapped[list] = mapped_column(JSON)


class AutoForecastWorker(Base):
    __tablename__ = "forecast_auto_workers"
    id: Mapped[str] = mapped_column(String(30), primary_key=True)
    heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    state: Mapped[dict] = mapped_column(JSON)


router = APIRouter(prefix="/api/v1/auto-forecast", tags=["Automatic fleet forecasts"])
DB = Annotated[Session, Depends(get_session)]


def worker_ready(worker, now):
    return bool(worker and now - aware(worker.heartbeat_at) < timedelta(minutes=3)
                and worker.state.get("state") != "error")


@router.get("/options")
def options(session: DB):
    from .models import ModelVersion
    versions = session.scalars(select(ModelVersion.version)).all()
    return {"model_ids": sorted(versions,key=model_rank,reverse=True)}


def model_rank(version):
    try:
        return tuple(int(v) for v in version.removeprefix("Ver").split("_"))
    except ValueError:
        return (0,)


def forecast_display(source, value):
    # Exactly the same display conversion as the measured-generation view.
    values = {"generation_raw": value}
    if source == "ewp_solar":
        values["source_dataset"] = "15099650"
    return generation_display(source, values)["display_generation"]


def latest_outputs(session, selected, scope_id=None, model_id=None):
    ranked = (select(AutoForecastOutput.id.label("output_id"),
              func.row_number().over(partition_by=(AutoForecastOutput.scope_id,AutoForecastRun.model_id),
                order_by=(AutoForecastInput.cutoff_at.desc(),AutoForecastRun.created_at.desc())).label("position"))
             .join(AutoForecastRun, AutoForecastOutput.run_id == AutoForecastRun.id)
             .join(AutoForecastInput, AutoForecastRun.input_sha256 == AutoForecastInput.sha256)
             .where(AutoForecastRun.target_date == selected))
    if scope_id:
        ranked = ranked.where(AutoForecastOutput.scope_id == scope_id)
    if model_id:
        ranked = ranked.where(AutoForecastRun.model_id == model_id)
    ranked = ranked.subquery()
    query = (select(AutoForecastOutput,AutoForecastRun,AutoForecastInput.cutoff_at)
             .join(AutoForecastRun,AutoForecastOutput.run_id == AutoForecastRun.id)
             .join(AutoForecastInput,AutoForecastRun.input_sha256 == AutoForecastInput.sha256)
             .join(ranked,ranked.c.output_id == AutoForecastOutput.id).where(ranked.c.position == 1))
    return session.execute(query).all()


@router.get("/status")
def status(session: DB, selected: date | None = Query(None, alias="date"), model_id: str | None = None,
           model_ids: str = ""):
    from .workspace import plants
    from .collection import has_table
    from sqlalchemy import text
    from .forecast_eligibility import eligibility
    now = utcnow()
    allowed = eligibility(session,now)
    actual = session.scalar(select(func.max(Observation.observed_at)).where(
        Observation.kind == "generation", ~Observation.is_demo, Observation.available_at <= now,
        Observation.observed_at <= now))
    required = aware(actual).astimezone(KST).date() + timedelta(days=1) if actual else now.astimezone(KST).date() + timedelta(days=1)
    selected = selected or required
    worker = session.get(AutoForecastWorker, "default")
    outputs = latest_outputs(session, selected, model_id=model_id)
    requested={m for m in model_ids.split(",") if m}
    if requested:
        outputs=[row for row in outputs if row[1].model_id in requested]
    grouped = {}
    for output, run, cutoff in outputs:
        grouped.setdefault(output.scope_id, []).append((output, run, cutoff))
    runs = session.scalars(select(AutoForecastRun).where(AutoForecastRun.target_date == selected)
                          .order_by(AutoForecastRun.created_at.desc())).all()
    latest_runs = {}
    for run in runs:
        latest_runs.setdefault(run.model_id, run)
    items = []
    linked = set()
    if has_table(session,"api_weather_locations"):
        for members in session.execute(text("SELECT members FROM api_weather_locations")).scalars():
            linked.update(m.get("scope_id") for m in members)
    for plant in plants(session)["plants"]:
        if any(kind in plant["name"] for kind in ("연료전지","풍력","소수력")):
            continue
        available = sorted(grouped.get(plant["id"], []), key=lambda v: model_rank(v[1].model_id), reverse=True)
        chosen = available[0] if available else None
        info = {**plant, "model_count": len(available), "model_ids": [v[1].model_id for v in available],
                "forecasts":[{"model_id":r.model_id,"hours":len(o.predictions),
                    "total":sum(forecast_display(o.source,p["prediction_raw"]) for p in o.predictions)} for o,r,_ in available],
                "forecast_hours": 0, "forecast_total": None, "forecast_model": None,
                "forecast_cutoff": None, "forecast_state": "waiting", "forecast_reason": "기상 입력 또는 모델 실행 대기"}
        if chosen:
            output, run, cutoff = chosen
            info.update(forecast_hours=len(output.predictions), forecast_model=run.model_id,
                        forecast_total=sum(forecast_display(output.source, p["prediction_raw"]) for p in output.predictions),
                        forecast_cutoff=cutoff, forecast_state="completed", forecast_reason=None)
            newer = latest_runs.get(run.model_id)
            if newer and newer.id != run.id:
                info.update(forecast_state="updating" if newer.status == "running" else "stale",
                    forecast_reason=newer.error or newer.coverage.get("unavailable",{}).get(plant["id"])
                    or "새 입력 갱신 대기 · 이전 완료 예측 표시")
            if requested and len(available)<len(requested):
                info.update(forecast_state="partial",forecast_reason=f"선택한 {len(requested)}개 모델 중 {len(available)}개 저장 완료")
        else:
            reasons = [r.coverage.get("unavailable", {}).get(plant["id"]) for r in latest_runs.values()
                       if not model_id or r.model_id == model_id]
            if any(reasons):
                info["forecast_reason"] = next(v for v in reasons if v)
            elif plant["id"] not in linked:
                info["forecast_reason"] = "검증된 기상예보 좌표 연결 없음 · 위치 연결 필요"
        items.append(info)
        exclusion = allowed.get((plant["source"],plant["id"]),"최근 7일 발전 실측 없음 · 자동 예측 제외")
        if exclusion:
            info.update(forecast_state="excluded",forecast_reason=exclusion,forecast_hours=0,
                        forecast_total=None,forecast_model=None,forecast_cutoff=None,model_count=0,model_ids=[],forecasts=[])
    return {"date": selected, "required_through": required, "latest_actual_at": actual,
            "worker_ready": worker_ready(worker, now),
            "worker": {"heartbeat_at": worker.heartbeat_at, **worker.state} if worker else None,
            "plants": items, "complete_plants": sum(p["forecast_hours"] == 24 and
                (not requested or p["model_count"]==len(requested)) for p in items),
            "eligible_plants": sum(p["forecast_state"] != "excluded" for p in items),
            "excluded_plants": sum(p["forecast_state"] == "excluded" for p in items),
            "model_ids": sorted(latest_runs, key=model_rank, reverse=True),
            "runs": [{"id": r.id, "model_id": r.model_id, "status": r.status, "error": r.error,
                      "created_at": r.created_at, "finished_at": r.finished_at, "coverage": r.coverage}
                     for r in latest_runs.values()], "refresh_seconds": 60}


@router.get("/history")
def history(scope_id: str, session: DB, selected: date = Query(alias="date"), model_id: str | None = None):
    query = (select(AutoForecastRun,AutoForecastInput.cutoff_at)
        .join(AutoForecastOutput,AutoForecastOutput.run_id == AutoForecastRun.id)
        .join(AutoForecastInput,AutoForecastRun.input_sha256 == AutoForecastInput.sha256)
        .where(AutoForecastOutput.scope_id == scope_id,AutoForecastRun.target_date == selected)
        .order_by(AutoForecastInput.cutoff_at.desc(),AutoForecastRun.created_at.desc()).limit(100))
    if model_id:
        query = query.where(AutoForecastRun.model_id == model_id)
    return {"runs":[{"id":r.id,"model_id":r.model_id,"cutoff_at":cutoff,"finished_at":r.finished_at,
                     "input_sha256":r.input_sha256,"model_sha256":r.model_sha256}
                    for r,cutoff in session.execute(query)]}


@router.get("/records")
def records(scope_id: str, session: DB, selected: date = Query(alias="date"), model_id: str | None = None,
            run_id: str | None = None):
    from .forecast_eligibility import eligibility
    values = sorted(latest_outputs(session, selected, scope_id, model_id),
                    key=lambda v: model_rank(v[1].model_id), reverse=True)
    first = datetime.combine(selected, time.min, KST).astimezone(UTC)
    actuals = session.scalars(select(Observation).where(Observation.scope_id == scope_id,
        Observation.kind == "generation", ~Observation.is_demo, Observation.observed_at >= first,
        Observation.observed_at < first + timedelta(days=1), Observation.available_at <= utcnow())
        .order_by(Observation.available_at, Observation.id)).all()
    actual = {aware(r.observed_at).astimezone(UTC).isoformat(): generation_display(r.source, r.values)["display_generation"]
              for r in actuals}
    chosen = values[0] if values else None
    if run_id:
        query = (select(AutoForecastOutput,AutoForecastRun,AutoForecastInput.cutoff_at)
            .join(AutoForecastRun,AutoForecastOutput.run_id == AutoForecastRun.id)
            .join(AutoForecastInput,AutoForecastRun.input_sha256 == AutoForecastInput.sha256)
            .where(AutoForecastRun.id == run_id,AutoForecastRun.target_date == selected,
                   AutoForecastOutput.scope_id == scope_id))
        if model_id:
            query = query.where(AutoForecastRun.model_id == model_id)
        chosen = session.execute(query).first()
    reason = None
    if chosen:
        reason = eligibility(session,utcnow()).get((chosen[0].source,scope_id),
                    "최근 7일 발전 실측 없음 · 자동 예측 제외")
        if reason:
            chosen = None
    points = {datetime.fromisoformat(p["target_start"]).astimezone(UTC).isoformat(): p
              for p in chosen[0].predictions} if chosen else {}
    series = []
    for h in range(24):
        at = (first + timedelta(hours=h)).astimezone(UTC).isoformat()
        point = points.get(at)
        series.append({"target_start": at, "hour": f"{h:02}:00", "actual": actual.get(at),
                       "prediction": forecast_display(chosen[0].source, point["prediction_raw"]) if point else None})
    return {"scope_id": scope_id, "date": selected, "unit": "kWh", "series": series,
            "model_id": chosen[1].model_id if chosen else None,
            "cutoff_at": chosen[2] if chosen else None,
            "run_id": chosen[1].id if chosen else None,
            "exclusion_reason": reason,
            "model_ids": [v[1].model_id for v in values],
            "predicted_hours": len(points), "actual_hours": sum(v is not None for v in actual.values()),
            "input_policy": ("과거에 보관된 기상예보로 재계산한 결과입니다. 당시 미리 생성된 예측과 구분합니다."
                if session.get(AutoForecastInput,chosen[1].input_sha256).payload.get("contract","").startswith("archive_")
                else "수신한 기상예보를 기준으로 계산한 결과입니다. 과거 시각의 재계산은 사전 예측과 구분합니다.")
                if chosen else None}


@router.get("/compare")
def compare(scope_id: str, session: DB, selected: date = Query(alias="date"), model_ids: str = ""):
    from .prediction_lab import comparison
    requested=list(dict.fromkeys(v for v in model_ids.split(",") if v))[:30]
    base=records(scope_id,session,selected,None,None)
    available={run.model_id:(output,run,cutoff) for output,run,cutoff in latest_outputs(session,selected,scope_id)}
    predictions={}
    models=[]
    for model in requested:
        saved=available.get(model) if not base["exclusion_reason"] else None
        points={datetime.fromisoformat(p["target_start"]).astimezone(UTC).isoformat():
                forecast_display(saved[0].source,p["prediction_raw"]) for p in saved[0].predictions} if saved else {}
        if points:
            predictions[model]=points
        models.append({"id":model,"predicted_hours":len(points),"total":sum(points.values()) if points else None,
                       "cutoff_at":saved[2] if saved else None})
    actual={p["target_start"]:p["actual"] for p in base["series"]}
    common,scores=comparison(predictions,actual)
    for model in models:
        model["metrics"]=scores.get(model["id"],{})
    return {**base,"models":models,"paired_hours":len(common),
        "series":[{**p,"predictions":{m:points.get(p["target_start"]) for m,points in predictions.items()}}
                  for p in base["series"]]}
