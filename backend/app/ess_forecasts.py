"""Read saved automatic forecasts for ESS using the existing kWh display contract."""
from datetime import datetime, time, timedelta, timezone
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .auto_forecast import AutoForecastInput, AutoForecastOutput, AutoForecastRun, forecast_display, model_rank
from .collection import document, generation_display, has_table
from .db import get_session
from .ess_eligibility import continuous_actuals, POLICY
from .generation_quality import SOURCES
from .models import Observation, Plant, utcnow

router = APIRouter(prefix="/forecasts", tags=["ESS saved forecasts"])
DB = Annotated[Session, Depends(get_session)]
KST = timezone(timedelta(hours=9))


def aware(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def plant_catalog(session):
    plants = {p.id: {"id": p.id, "name": p.name, "source": p.generation_source,
        "smp_zone": p.smp_zone, "capacity_kw": float(p.capacity_kw)}
        for p in session.scalars(select(Plant).where(~Plant.is_demo))}
    registered = set(plants)
    if has_table(session, "api_resources"):
        for scope, name, source, metadata in session.execute(text("SELECT scope_id,name,source,metadata FROM api_resources")):
            item = plants.setdefault(scope, {"id": scope, "name": name or scope, "smp_zone": "land",
                                            "source": SOURCES.get(source, source)})
            item["operational_status"] = metadata.get("operational_status") or metadata.get("operation_status")
    # Collector-only plants do not necessarily have a Plant row. Resolve their
    # market region from the same scope-qualified forecast coordinates.
    if has_table(session, "api_weather_locations"):
        for lat, lon, members in session.execute(text("SELECT latitude,longitude,members FROM api_weather_locations")):
            for member in document(members):
                scope = member.get("scope_id")
                if scope and scope not in registered:
                    item = plants.setdefault(scope, {"id": scope, "name": scope})
                    item["smp_zone"] = "jeju" if 33 <= lat <= 34 and 126 <= lon <= 127 else "land"
    return plants


@router.get("/options")
def forecast_options(session: DB):
    # Do not limit this to the last 100 experiments: fleet forecasts have many
    # plants/models per run. Only load metadata, never input/model blobs.
    rows = session.execute(select(AutoForecastOutput.id, AutoForecastOutput.scope_id, AutoForecastOutput.source,
        AutoForecastRun.model_id, AutoForecastRun.target_date, AutoForecastInput.cutoff_at, AutoForecastRun.created_at)
        .join(AutoForecastRun, AutoForecastRun.id == AutoForecastOutput.run_id)
        .join(AutoForecastInput, AutoForecastInput.sha256 == AutoForecastRun.input_sha256)
        .where(AutoForecastRun.status == "completed", func.json_array_length(AutoForecastOutput.predictions) == 24)
        .order_by(AutoForecastInput.cutoff_at.desc(), AutoForecastRun.created_at.desc(), AutoForecastOutput.id.desc())).all()
    catalog = plant_catalog(session)
    now = utcnow()
    allowed = continuous_actuals(session, {(r.source, r.scope_id) for r in rows}, now)
    forecasts, used, seen = [], {}, set()
    for identifier, scope, source, model, target, cutoff, created in rows:
        if not allowed[(source, scope)]["eligible"] or catalog_exclusion(catalog.get(scope, {}), source):
            continue
        key = (scope, target, model)
        if key in seen:
            continue
        seen.add(key)
        used[scope] = {**catalog.get(scope, {"id": scope, "name": scope, "smp_zone": "land"}), "source": source,
                       "actual_coverage": allowed[(source, scope)]}
        forecasts.append({"key": str(identifier), "scope_id": scope, "source": source, "model_id": model,
                          "target_date": target.isoformat(), "cutoff_at": aware(cutoff).isoformat(),
                          "created_at": aware(created).isoformat()})
    dates = sorted({f["target_date"] for f in forecasts}, reverse=True)
    today = now.astimezone(KST).date().isoformat()
    default_date = today if today in dates else dates[0] if dates else None
    return {"plants": sorted(used.values(), key=lambda p: (p["name"], p["id"])),
            "forecasts": forecasts, "dates": dates, "default_date": default_date,
            "model_ids": sorted({f["model_id"] for f in forecasts}, key=model_rank, reverse=True),
            "eligibility_policy": POLICY, "excluded_count": len({r.scope_id for r in rows} - set(used))}


def catalog_exclusion(plant, source):
    if plant.get("source") and plant["source"] != source:
        return "발전소의 등록 실측 원천과 예측 원천 불일치"
    if plant.get("operational_status") in {"stopped", "inactive", "closed", "retired", "운영중지", "운영 중지", "폐지"}:
        return "운영 중지 발전소"
    if any(kind in plant.get("name", "") for kind in ("연료전지", "풍력", "소수력")):
        return "태양광 발전소가 아님"
    return None


def load_forecast(identifier: int, session):
    output = session.get(AutoForecastOutput, identifier)
    if output is None:
        raise HTTPException(404, "저장된 발전량 예측을 찾을 수 없습니다.")
    now = utcnow()
    plant = plant_catalog(session).get(output.scope_id, {"id": output.scope_id, "name": output.scope_id, "smp_zone": "land"})
    coverage = continuous_actuals(session, {(output.source, output.scope_id)}, now)[(output.source, output.scope_id)]
    reason = catalog_exclusion(plant, output.source) or coverage["reason"]
    if reason:
        raise HTTPException(409, "ESS 적용 제외: " + reason)
    run = session.get(AutoForecastRun, output.run_id)
    if run.status != "completed":
        raise HTTPException(409, "완료된 예측 결과만 ESS 운용에 사용할 수 있습니다.")
    inputs = session.get(AutoForecastInput, run.input_sha256)
    first = datetime.combine(run.target_date, time.min, KST).astimezone(timezone.utc)
    points = {}
    try:
        for point in output.predictions:
            stamp = datetime.fromisoformat(point["target_start"])
            if stamp.tzinfo is None:
                raise ValueError("Missing timezone")
            stamp = stamp.astimezone(timezone.utc)
            raw = point["prediction_raw"]
            if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not np.isfinite(raw) or raw < 0:
                raise ValueError("Invalid energy")
            if stamp in points or not first <= stamp < first + timedelta(days=1) or stamp.minute or stamp.second or stamp.microsecond:
                raise ValueError("Invalid interval")
            points[stamp] = forecast_display(output.source, raw)
    except (KeyError, TypeError, ValueError):
        raise HTTPException(409, "예측 시간 또는 발전량 값이 유효하지 않습니다.") from None
    if len(points) != 24:
        raise HTTPException(409, "24시간 예측이 모두 저장된 결과를 선택하세요.")
    actual = {}
    records = session.scalars(select(Observation).where(Observation.scope_id == output.scope_id,
        Observation.source == output.source, Observation.kind == "generation", ~Observation.is_demo,
        Observation.observed_at >= first, Observation.observed_at < first + timedelta(days=1),
        Observation.available_at <= now).order_by(Observation.available_at, Observation.id))
    for row in records:
        stamp = aware(row.observed_at).astimezone(timezone.utc)
        if stamp in points:
            value = generation_display(row.source, row.values)["display_generation"]
            actual[stamp] = value if value is not None and value >= 0 else None
    series = [{"hour": f"{h:02d}:00", "forecast_kwh": points[first + timedelta(hours=h)],
        "actual_kwh": actual.get(first + timedelta(hours=h))} for h in range(24)]
    return {"key": str(output.id), "run_id": run.id, "scope_id": output.scope_id, "plant": plant,
            "source": output.source, "model_sha256": run.model_sha256,
            "target_date": run.target_date.isoformat(), "model_id": run.model_id, "unit": "kWh",
            "cutoff_at": aware(inputs.cutoff_at).isoformat(), "series": series,
            "actual_hours": sum(r["actual_kwh"] is not None for r in series),
            "unit_basis": "기존 발전량 화면과 동일한 kWh 환산 기준 · 원천 DB 보존",
            "smp_zone": plant["smp_zone"] or "land", "actual_coverage": coverage}


@router.get("/{identifier}")
def forecast_detail(identifier: int, session: DB, uncertainty_fraction: float = Query(0.3, ge=0, le=1)):
    from .ess_distribution import saved_distribution, compare_actuals

    saved = load_forecast(identifier, session)
    saved["distribution"] = saved_distribution(session, saved, uncertainty_fraction)
    saved["comparison"] = compare_actuals(saved["series"], saved["distribution"])
    saved["comparison"]["updated_at"] = utcnow().isoformat()
    return saved
