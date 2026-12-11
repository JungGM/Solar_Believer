"""Read collected data directly, without triggering external calls or inventing values."""

import json
from datetime import date, datetime, timedelta
import math
import calendar

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, inspect, or_, select, text
from sqlalchemy.orm import Session

from .dashboard import KST, UTC, aware, period_bounds
from .db import get_session
from .generation_quality import generation_quality
from .models import Observation

router = APIRouter(prefix="/api/v1/collection", tags=["Collected data"])
LABELS = {"ewp_solar": "동서발전", "koen_solar": "남동발전", "kospo_solar": "남부발전",
          "open_meteo_gfs_global": "Open-Meteo · NOAA GFS",
          "open_meteo_jma_gsm": "Open-Meteo · JMA GSM",
          "komipo_solar": "중부발전", "iwest_generation": "서부발전",
          "kpx_smp": "전력거래소 SMP", "kma_vilage_forecast": "기상청 단기예보"}
PROVIDERS = {"ewp_solar": "ewp", "koen_solar": "koen", "kospo_solar": "kospo", "komipo_solar": "komipo",
             "iwest_generation": "iwest", "kpx_smp": "smp", "kma_vilage_forecast": "forecast"}


def has_table(session, name):
    return inspect(session.connection()).has_table(name)


def document(value):
    return json.loads(value) if isinstance(value, str) else value


def generation_display(source, values):
    """Display conversion only; preserve original values and training eligibility."""
    result = dict(values)
    value, unit, basis = values.get("generation_kwh"), "kWh", "stored_kwh"
    if value is None:
        value, unit, basis = values.get("generation_raw", values.get("generation_w")), "kWh", "user_selected_kwh"
        if source == "ewp_solar" and str(values.get("source_dataset")) == "15099650":
            unit, basis = "kWh", "official_wh_divided_by_1000"
            result["display_unit_source"] = "https://www.data.go.kr/data/15099650/fileData.do"
    try:
        number = float(value) if value is not None and not isinstance(value, bool) else None
        if number is not None and not math.isfinite(number):
            number = None
    except (ValueError, TypeError):
        number = None
    if number is not None and basis == "official_wh_divided_by_1000":
        number /= 1000
    hours = 1.0
    if values.get("interval_start_kst") and values.get("interval_end_kst"):
        try:
            hours = (datetime.fromisoformat(values["interval_end_kst"])
                     - datetime.fromisoformat(values["interval_start_kst"])).total_seconds()/3600
        except (ValueError, TypeError):
            hours = 0
    power = number/hours if number is not None and hours > 0 else None
    return {**result, "display_generation": number, "display_unit": unit, "display_unit_basis": basis,
            "display_power_kw": power, "display_power_unit": "kW",
            "display_power_basis": "hourly_energy_average",
            "display_interval_hours": hours}


def publication_status(poll, now):
    """Only an explicit provider response supports a not-yet-published label."""
    if not poll:
        return "unknown", "공개 여부 미확인"
    errors = poll.get("errors") or []
    codes = {str(e.get("code")) for e in errors if isinstance(e, dict)}
    if codes and codes <= {"NO_DATA_YET"}:
        state, label = "not_published", "공식 자료 미공개"
    elif poll.get("state") in ("daily_limit", "quota_exhausted", "quota_wait"):
        state, label = "quota_wait", "호출 한도 대기"
    elif poll.get("error") or errors or poll.get("state") in ("failed", "error"):
        state, label = "error", "수집 오류 · 공개 여부 미확인"
    else:
        state, label = "collected", "자료 수신"
    stamp = poll.get("finished_at_utc") or poll.get("updated_at_utc")
    if stamp:
        try:
            if (now - datetime.fromisoformat(stamp).astimezone(UTC)).total_seconds() > 86400:
                return "stale", "수집 상태 오래됨 · 재확인 필요"
        except (ValueError, TypeError):
            return "unknown", "수집 시각 미확인"
    return state, label


@router.get("")
def summary(session: Session = Depends(get_session)):
    now = datetime.now(UTC)
    states = {}
    if has_table(session, "ops_collector_state"):
        states = {r.name: document(r.document) for r in session.execute(text(
            "SELECT name,document FROM ops_collector_state WHERE name LIKE :pattern"
        ), {"pattern": "continuous_collection/%status.json"})}
    rows = session.execute(select(
        Observation.source, Observation.kind, func.count().label("rows"),
        func.min(Observation.observed_at).label("first_target"),
        func.max(Observation.observed_at).label("last_target"),
        func.max(Observation.collected_at).label("last_received"),
    ).where(~Observation.is_demo, Observation.available_at <= now)
        .group_by(Observation.source, Observation.kind)).mappings().all()
    sources = []
    for row in rows:
        poll = states.get(f"continuous_collection/{PROVIDERS.get(row.source)}_status.json", {})
        state, label = publication_status(poll, now)
        sources.append({**dict(row), "label": LABELS.get(row.source, row.source),
                        "publication_state": state, "publication_label": label,
                        "requested_end_kst": poll.get("requested_end_kst"),
                        "checked_at": poll.get("finished_at_utc"),
                        "unpublished_ranges": [e for e in poll.get("errors", [])
                                               if e.get("code") == "NO_DATA_YET"]})
    datasets = []
    if has_table(session, "api_dataset_rows"):
        datasets = [dict(r) for r in session.execute(text(
            "SELECT dataset,count(*) AS rows FROM api_dataset_rows GROUP BY dataset ORDER BY dataset"
        )).mappings()]
    weather = []
    weather_status = {}
    if has_table(session, "api_weather_state"):
        stored_status = session.execute(text("SELECT document FROM api_weather_state WHERE key='status'")).scalar()
        weather_status = document(stored_status) if stored_status else {}
    if has_table(session, "api_weather_hourly"):
        weather = [dict(r) for r in session.execute(text(
            "SELECT model,mode,count(*) AS rows,min(target_at) AS first_target,"
            "max(target_at) AS last_target,max(received_at) AS last_received "
            "FROM api_weather_hourly WHERE received_at<=:now GROUP BY model,mode ORDER BY model,mode"
        ),{"now":now}).mappings()]
        for row in weather:
            if row["mode"] != "historical_fixed_lead":
                continue
            state = weather_status.get("state")
            label = "호출 한도 대기" if state == "waiting_for_quota" else "과거 예보 수집 중" if state == "running" else "과거 예보 저장"
            sources.append({**row,"source":"open_meteo_archive_"+row["model"],"kind":"weather_archive",
                "label":"Open-Meteo · "+("NOAA GFS" if row["model"] == "gfs_global" else "JMA GSM")+" · 과거 예보",
                "publication_state":state or "collected","publication_label":label})
    grids = None
    if has_table(session, "api_weather_kma_grids"):
        grids = dict(session.execute(text(
            "SELECT count(*) AS rows,min(target_at) AS first_target,max(target_at) AS last_target,"
            "max(received_at) AS last_received FROM api_weather_kma_grids"
        )).mappings().one())
    return {"as_of": now, "sources": sources, "datasets": datasets,
            "weather_archives": weather, "weather_status": weather_status, "forecast_grids": grids, "refresh_seconds": 60}


@router.get("/records")
def records(source: str | None = None, selected_date: date | None = Query(None, alias="date"),
            kind: str | None = None,
            scope_id: str | None = None, offset: int = Query(0, ge=0),
            limit: int = Query(100, ge=1, le=500), session: Session = Depends(get_session)):
    now = datetime.now(UTC)
    filters = [~Observation.is_demo, Observation.available_at <= now]
    if source:
        filters.append(Observation.source == source)
    if scope_id:
        filters.append(Observation.scope_id == scope_id)
    if kind:
        filters.append(Observation.kind == kind)
    latest = session.execute(select(Observation.source, func.max(Observation.observed_at))
                             .where(*filters).group_by(Observation.source)
                             .order_by(Observation.source)).all()
    streams, dates, total = [], {}, 0
    for name, stamp in latest:
        local_stamp = stamp.replace(tzinfo=UTC) if stamp.tzinfo is None else stamp
        selected = selected_date or local_stamp.astimezone(KST).date()
        try:
            start, end = period_bounds("day", selected)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        dates[name] = str(selected)
        total += session.scalar(select(func.count()).select_from(Observation).where(*filters,
            Observation.source == name, Observation.observed_at >= start, Observation.observed_at < end))
        streams.append(session.scalars(select(Observation).where(*filters,
            Observation.source == name, Observation.observed_at >= start, Observation.observed_at < end)
            .order_by(Observation.observed_at.desc(), Observation.scope_id, Observation.id.desc())
            .limit(offset + limit + 1)).all())
    if selected_date:
        try:
            period_bounds("day", selected_date)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
    # Interleave sources so a large KMA grid feed cannot hide all other forecasts.
    combined = [stream[i] for i in range(max((len(s) for s in streams), default=0))
                for stream in streams if i < len(stream)]
    rows = combined[offset:offset + limit + 1]
    return {"date": selected_date, "source_dates": dates, "latest": selected_date is None, "total": total,
            "has_more": len(rows) > limit, "records": [
        {"id": r.id, "source": r.source, "scope_id": r.scope_id, "kind": r.kind,
         "provider": LABELS.get(r.source, r.source),
         "data_quality": generation_quality(r.source, r.scope_id) if r.kind == "generation" else None,
         "target_at": r.observed_at, "issued_at": r.issued_at,
         "received_at": r.collected_at, "values": generation_display(r.source,r.values) if r.kind == "generation" else r.values} for r in rows[:limit]]}


@router.get("/generation-map")
def generation_map(selected_date: date = Query(alias="date"), hour: int = Query(12, ge=0, le=23),
                   session: Session = Depends(get_session)):
    try:
        start, _ = period_bounds("day", selected_date)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    start += timedelta(hours=hour)
    now = datetime.now(UTC)
    rows = session.scalars(select(Observation).where(~Observation.is_demo,
        Observation.kind == "generation", Observation.available_at <= now,
        Observation.observed_at >= start, Observation.observed_at < start+timedelta(hours=1),
        Observation.observed_at < now).order_by(Observation.observed_at.desc(),
        Observation.available_at.desc(), Observation.id.desc())).all()
    unique = {}
    for row in rows:
        unique.setdefault((row.source,row.scope_id), {"source":row.source,"scope_id":row.scope_id,
            "data_quality": generation_quality(row.source, row.scope_id),
            "target_at":row.observed_at,"values":generation_display(row.source,row.values)})
    return {"date":selected_date,"hour":hour,"records":list(unique.values())}


@router.get("/generation-activity")
def generation_activity(selected_date: date = Query(alias="date"), session: Session = Depends(get_session)):
    try:
        _, end = period_bounds("day", selected_date)
        def months_before(months):
            year, month = divmod(selected_date.year*12+selected_date.month-1-months,12)
            month += 1
            return date(year,month,min(selected_date.day,calendar.monthrange(year,month)[1]))
        cutoff = months_before(3)
        start, _ = period_bounds("day",cutoff)
        new_cutoff = months_before(6)
        new_start, _ = period_bounds("day",new_cutoff)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from None
    now = datetime.now(UTC)
    rows = session.execute(select(Observation.source,Observation.scope_id,
        func.min(Observation.observed_at).label("first_seen"),
        func.max(Observation.observed_at).label("last_seen")).where(~Observation.is_demo,
        Observation.kind == "generation",Observation.available_at <= now,Observation.observed_at < now,
        Observation.observed_at < end,
        or_(*(Observation.values[key].as_float().is_not(None)
              for key in ("generation_raw","generation_kwh","generation_w"))))
        .group_by(Observation.source,Observation.scope_id)
        .having(or_(func.max(Observation.observed_at) >= start,
                    func.min(Observation.observed_at) >= new_start))).mappings().all()
    return {"date":selected_date,"cutoff_date":cutoff,
            "records":[dict(row) for row in rows if aware(row.last_seen) >= start],
            "new_cutoff_date":new_cutoff,
            "new_records":[dict(row) for row in rows if aware(row.first_seen) >= new_start]}


@router.get("/datasets")
def dataset_rows(dataset: str | None = None, offset: int = Query(0, ge=0),
                 limit: int = Query(25, ge=1, le=100),
                 session: Session = Depends(get_session)):
    if not has_table(session, "api_dataset_rows"):
        return {"records": [], "has_more": False}
    rows = session.execute(text("SELECT dataset,row_number,payload FROM api_dataset_rows "
        "WHERE (CAST(:dataset AS TEXT) IS NULL OR dataset=:dataset) ORDER BY row_number,dataset LIMIT :count OFFSET :offset"),
        {"dataset": dataset, "offset": offset, "count": limit + 1}).mappings().all()
    total = session.execute(text("SELECT count(*) FROM api_dataset_rows WHERE "
        "CAST(:dataset AS TEXT) IS NULL OR dataset=:dataset"), {"dataset": dataset}).scalar()
    return {"records": [{"dataset": r.dataset, "row_number": r.row_number, "values": document(r.payload)}
                         for r in rows[:limit]], "has_more": len(rows) > limit, "total": total}


@router.get("/weather-archive")
def weather_archive(selected_date: date | None = Query(None, alias="date"), model: str | None = None,
                    location_id: str | None = None, offset: int = Query(0, ge=0),
                    limit: int = Query(25, ge=1, le=100),
                    session: Session = Depends(get_session)):
    if not has_table(session, "api_weather_hourly"):
        return {"records": [], "locations": [], "has_more": False}
    if selected_date is None:
        _, latest_end = period_bounds("day",datetime.now(KST).date())
        latest = session.execute(text("SELECT max(target_at) FROM api_weather_hourly "
            "WHERE received_at<=:now AND target_at<:latest_end"), {"now": datetime.now(UTC),"latest_end":latest_end}).scalar()
        if latest is None:
            return {"records": [], "locations": [], "has_more": False}
        selected_date = aware(datetime.fromisoformat(latest) if isinstance(latest,str) else latest).astimezone(KST).date()
    try:
        start, end = period_bounds("day", selected_date)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    locations = [dict(r) for r in session.execute(text(
        "SELECT location_id,latitude,longitude,members FROM api_weather_locations ORDER BY location_id"
    )).mappings()]
    rows = session.execute(text("SELECT request_id,location_id,model,mode,lead_days,target_at,"
        "reference_at,received_at,variables,units,missing_variables FROM api_weather_hourly "
        "WHERE target_at>=:start AND target_at<:end AND received_at<=:now "
        "AND (CAST(:model AS TEXT) IS NULL OR model=:model) "
        "AND (CAST(:location AS TEXT) IS NULL OR location_id=:location) "
        "ORDER BY target_at DESC,location_id,model,received_at DESC,request_id LIMIT :count OFFSET :offset"),
        {"start": start, "end": end, "now": datetime.now(UTC), "model": model,
         "location": location_id, "offset": offset, "count": limit + 1}).mappings().all()
    total = session.execute(text("SELECT count(*) FROM api_weather_hourly WHERE target_at>=:start "
        "AND target_at<:end AND received_at<=:now AND (CAST(:model AS TEXT) IS NULL OR model=:model) "
        "AND (CAST(:location AS TEXT) IS NULL OR location_id=:location)"),
        {"start": start, "end": end, "now": datetime.now(UTC), "model": model, "location": location_id}).scalar()
    return {"date": selected_date, "records": [dict(r) for r in rows[:limit]], "locations": locations,
            "has_more": len(rows) > limit, "total": total,
            "note": "고정 선행시간 과거 예보와 실시간 예보를 구분합니다. 결측은 0으로 채우지 않습니다."}


@router.get("/forecast-grids")
def forecast_grids(selected_date: date | None = Query(None, alias="date"), offset: int = Query(0, ge=0),
                   limit: int = Query(25, ge=1, le=100),
                   session: Session = Depends(get_session)):
    if not has_table(session, "api_weather_kma_grids"):
        return {"records": [], "has_more": False}
    if selected_date is None:
        latest = session.execute(text("SELECT max(target_at) FROM api_weather_kma_grids "
            "WHERE received_at<=:now"), {"now": datetime.now(UTC)}).scalar()
        if latest is None:
            return {"records": [], "has_more": False}
        selected_date = latest.astimezone(KST).date()
    try:
        start, end = period_bounds("day", selected_date)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    rows = session.execute(text("SELECT task_id,issued_at,target_at,variable,received_at,metadata "
        "FROM api_weather_kma_grids WHERE target_at>=:start AND target_at<:end "
        "AND received_at<=:now ORDER BY target_at,issued_at,variable,task_id LIMIT :count OFFSET :offset"),
        {"start": start, "end": end, "now": datetime.now(UTC), "offset": offset, "count": limit + 1}).mappings().all()
    total = session.execute(text("SELECT count(*) FROM api_weather_kma_grids WHERE target_at>=:start "
        "AND target_at<:end AND received_at<=:now"), {"start": start, "end": end, "now": datetime.now(UTC)}).scalar()
    return {"date": selected_date, "records": [dict(r) for r in rows[:limit]], "has_more": len(rows) > limit, "total": total}
