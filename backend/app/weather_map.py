"""Weather on registered map points; no nearest-city or representative-grid substitution."""

from datetime import date, datetime, timedelta
import math
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from .collection import document, has_table
from .dashboard import KST, UTC, period_bounds
from .db import get_session

router = APIRouter(prefix="/api/v1/workspace", tags=["Weather map"])


def grid_coordinates(nx, ny):
    """Inverse of the project's KMA Lambert grid projection (grid centre)."""
    re = 6371.00877 / 5
    lat1, lat2, olon, olat = map(math.radians, (30, 60, 126, 38))
    sn = math.log(math.cos(lat1) / math.cos(lat2)) / math.log(
        math.tan(math.pi / 4 + lat2 / 2) / math.tan(math.pi / 4 + lat1 / 2))
    sf = math.tan(math.pi / 4 + lat1 / 2) ** sn * math.cos(lat1) / sn
    ro = re * sf / math.tan(math.pi / 4 + olat / 2) ** sn
    x, y = nx - 43, ro - ny + 136
    ra = math.hypot(x, y)
    lat = 2 * math.atan((re * sf / ra) ** (1 / sn)) - math.pi / 2
    lon = olon + math.atan2(x, y) / sn
    return math.degrees(lat), math.degrees(lon)


@router.get("/weather-map")
def weather_map(
    selected_date: date | None = Query(None, alias="date"),
    hour: int = Query(12, ge=0, le=23),
    model: Literal["gfs_global", "jma_gsm"] = "gfs_global",
    scope_id: str | None = Query(None, max_length=100),
    session: Session = Depends(get_session),
):
    selected = selected_date or (datetime.now(KST) + timedelta(days=1)).date()
    try:
        start, end = period_bounds("day", selected)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    target = start + timedelta(hours=hour)
    result = {"date": selected, "hour": hour, "target_at": target, "model": model,
              "provider": "Open-Meteo", "provider_url": "https://open-meteo.com/",
              "model_label": "NOAA GFS" if model == "gfs_global" else "JMA GSM",
              "live_api": "https://api.open-meteo.com/v1/forecast",
              "archive_api": "https://previous-runs-api.open-meteo.com/v1/forecast",
              "points": [], "hourly": [], "selected_location_id": None,
              "note": "수집된 기상모델 예보입니다. 실제 관측과 구분하며, 좌표가 연결되지 않은 발전기에 인근 도시 값을 대입하지 않습니다."}
    if not has_table(session, "api_weather_locations") or not has_table(session, "api_weather_hourly"):
        return result
    locations = session.execute(text(
        "SELECT location_id,latitude,longitude,members FROM api_weather_locations ORDER BY location_id"
    )).mappings().all()
    params = {"target": target, "model": model, "now": datetime.now(UTC)}
    # Prefer live snapshots; archived 24h and 48h leads are distinct, with 24h preferred.
    ranked = """SELECT request_id,location_id,target_at,received_at,reference_at,
        mode,lead_days,variables,units,missing_variables,
        row_number() OVER(PARTITION BY location_id,target_at ORDER BY
            CASE WHEN mode='live_forecast' THEN 0 ELSE 1 END,
            COALESCE(lead_days,0),received_at DESC,request_id DESC) AS rank
        FROM api_weather_hourly WHERE model=:model AND received_at<=:now """
    rows = session.execute(text("SELECT * FROM (" + ranked +
        " AND target_at=:target) ranked WHERE rank=1"), params).mappings().all()
    weather = {r.location_id: {k: document(r[k]) if k in ("variables", "units", "missing_variables")
                             else r[k] for k in r if k != "rank"} for r in rows}
    selected_location = None
    for location in locations:
        members = document(location.members)
        point = {**dict(location), "members": members,
                 "scope_ids": sorted({m["scope_id"] for m in members if m.get("scope_id")} | {"weatherloc:" + location.location_id}),
                 "weather": weather.get(location.location_id)}
        result["points"].append(point)
        if scope_id and scope_id in point["scope_ids"]:
            selected_location = location.location_id
    if selected_location:
        result["selected_location_id"] = selected_location
        params.update(start=start, end=end, location=selected_location)
        hours = session.execute(text("SELECT * FROM (" + ranked +
            " AND location_id=:location AND target_at>=:start AND target_at<:end) ranked "
            "WHERE rank=1 ORDER BY target_at"), params).mappings().all()
        result["hourly"] = [{k: document(r[k]) if k in ("variables", "units", "missing_variables")
                              else r[k] for k in r if k != "rank"} for r in hours]
    return result
