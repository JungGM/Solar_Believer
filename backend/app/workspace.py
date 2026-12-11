"""Read-only asset history and weather views; no inferred commissioning/closure dates."""

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .dashboard import KST, UTC, aware, period_bounds
from .db import get_session
from .generation_quality import annotate_generation_quality
from .models import Observation, Plant, VppMembership, VppPortfolio
from .collection import PROVIDERS, document, has_table, publication_status
from sqlalchemy import text

router = APIRouter(prefix="/api/v1/workspace", tags=["Workspace"])


@router.get("/plants")
def plants(session: Session = Depends(get_session)):
    now = datetime.now(UTC)
    history = (
        select(
            Observation.scope_id.label("plant_id"),
            Observation.source,
            func.min(Observation.observed_at).label("first_seen"),
            func.max(Observation.observed_at).label("last_seen"),
            func.max(Observation.collected_at).label("last_collected"),
            func.count().label("stored_rows"),
        )
        .where(
            ~Observation.is_demo, Observation.kind == "generation",
            Observation.available_at <= now, Observation.observed_at < now,
        )
        .group_by(Observation.scope_id, Observation.source)
        .subquery()
    )
    history_rows = session.execute(select(history)).mappings().all()
    histories = {(r.plant_id, r.source): r for r in history_rows}
    rows = session.execute(
        select(Plant)
        .where(~Plant.is_demo).order_by(Plant.name, Plant.id)
    ).scalars().all()
    memberships = session.execute(
        select(VppMembership, VppPortfolio.name)
        .join(VppPortfolio, VppMembership.portfolio_id == VppPortfolio.id)
        .where(~VppPortfolio.is_demo).order_by(VppMembership.valid_from.desc())
    ).all()
    grouped = {}
    for member, name in memberships:
        grouped.setdefault(member.plant_id, []).append({
            "portfolio_id": member.portfolio_id, "portfolio_name": name,
            "valid_from": aware(member.valid_from),
            "valid_to": aware(member.valid_to) if member.valid_to else None,
        })
    items = []
    for plant in rows:
        stats = histories.get((plant.id, plant.generation_source))
        first, last, collected, count = (
            (stats.first_seen, stats.last_seen, stats.last_collected, stats.stored_rows)
            if stats else (None, None, None, 0)
        )
        status = "no_data" if last is None else "stale" if aware(last) < now - timedelta(days=7) else "recent"
        items.append({
            "id": plant.id, "name": plant.name, "capacity_kw": float(plant.capacity_kw),
            "latitude": plant.latitude, "longitude": plant.longitude,
            "smp_zone": plant.smp_zone, "source": plant.generation_source,
            "first_seen": aware(first) if first else None,
            "last_seen": aware(last) if last else None,
            "last_collected": aware(collected) if collected else None,
            "stored_rows": count or 0, "status": status,
            "memberships": grouped.get(plant.id, []),
        })
    # Expose source resources even when capacity/technology is not yet verified.
    # Do not manufacture Plant rows or VPP membership to make data visible.
    if has_table(session, "api_resources"):
        from scripts.postgres_ingest import SERVICE_SOURCES, numeric

        known_items = {(p["id"], p["source"]): p for p in items}
        coordinates = {}
        location_links = {}
        if has_table(session, "api_location_points"):
            for point in session.execute(text("SELECT * FROM api_location_points")):
                provenance = document(point.provenance)
                location_links[(point.source, point.resource)] = {
                    "latitude": point.latitude, "longitude": point.longitude,
                    "source_url": provenance.get("coordinate_source"),
                    "coordinate_status": point.status,
                    "coordinate_provenance": provenance,
                    "weather_join_eligible": bool(provenance.get("coordinate_source")
                        and provenance.get("weather_join_eligible", True)
                        and point.status in {"provider_coordinates", "provider_coordinates_corrected", "site_representative"}),
                }
        if has_table(session, "api_weather_locations"):
            for row in session.execute(text("SELECT latitude,longitude,members FROM api_weather_locations")):
                for member in document(row.members):
                    coordinates[(member.get("source"), member.get("resource_id"))] = (
                        row.latitude, row.longitude, member.get("coordinate_source"))
        for row in session.execute(text("SELECT * FROM api_resources ORDER BY source,resource")):
            metadata = document(row.metadata)
            known = location_links.get((row.source, row.resource)) or metadata.get("location_metadata") or metadata.get("provider_metadata") or {}
            source = SERVICE_SOURCES.get(row.source, row.source)
            item = known_items.get((row.scope_id, source))
            stats = histories.get((row.scope_id, source))
            if item is None:
                last = stats.last_seen if stats else None
                item = {"id": row.scope_id, "name": row.name, "capacity_kw": None,
                        "latitude": None, "longitude": None, "smp_zone": None, "source": source,
                        "first_seen": stats.first_seen if stats else None, "last_seen": last,
                        "last_collected": stats.last_collected if stats else None,
                        "stored_rows": stats.stored_rows if stats else 0,
                        "status": "no_data" if last is None else "stale" if aware(last) < now - timedelta(days=7) else "recent",
                        "memberships": [], "resource_verification": "원천 자원 · 발전기 종류·용량 확인 필요"}
                items.append(item)
                known_items[(row.scope_id, source)] = item
            lat, lon = numeric(known.get("latitude")), numeric(known.get("longitude"))
            origin = "원천 식별자가 일치하는 등록 메타데이터"
            match = coordinates.get((row.source, row.resource)) if (row.source, row.resource) not in location_links else None
            if match:
                lat, lon, origin = match
            if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180:
                item.update(latitude=lat, longitude=lon, coordinate_source=origin)
                item["coordinate_source"] = known.get("source_url") or origin
                item["coordinate_status"] = known.get("coordinate_status", "registered_coordinates")
                item["coordinate_provenance"] = known.get("coordinate_provenance", {})
                item["weather_join_eligible"] = known.get("weather_join_eligible", False)
            item["provider_resource"] = row.resource
    polls = {}
    if has_table(session, "ops_collector_state"):
        polls = {r.name: document(r.document) for r in session.execute(text(
            "SELECT name,document FROM ops_collector_state WHERE name LIKE :pattern"
        ), {"pattern": "continuous_collection/%_status.json"})}
    for item in items:
        annotate_generation_quality(item)
        item["location_status"] = "linked" if item["latitude"] is not None and item["longitude"] is not None else "missing"
        item.setdefault("coordinate_source", "등록 발전기 좌표" if item["location_status"] == "linked" else None)
        provider = PROVIDERS.get(item["source"])
        poll = polls.get(f"continuous_collection/{provider}_status.json", {})
        state, label = publication_status(poll, now)
        item.update(publication_state=state, publication_label=label,
                    publication_checked_at=poll.get("finished_at_utc"))
    return {"plants": items, "as_of": now, "stale_after_days": 7,
            "history_policy": "DB에 저장된 발전 실측의 최초·최종 대상 시각입니다. 신규 설비·폐지·용량 변경을 확정하지 않습니다."}


@router.get("/weather")
def weather(
    selected_date: date | None = Query(default=None, alias="date"),
    scope_id: str | None = Query(default=None, max_length=100),
    kind: str | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=500),
    session: Session = Depends(get_session),
):
    selected = selected_date or datetime.now(KST).date()
    # Same year bounds as the existing dashboard.
    try:
        start, end = period_bounds("day", selected)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    now = datetime.now(UTC)
    kinds = ["weather_forecast", "weather_observation"]
    base = [~Observation.is_demo, Observation.kind.in_(kinds), Observation.available_at <= now]
    if kind:
        base.append(Observation.kind == kind)
    scopes = session.scalars(select(Observation.scope_id).where(*base)
                             .distinct().order_by(Observation.scope_id)).all()
    query = select(Observation).where(*base, Observation.observed_at >= start,
                                      Observation.observed_at < end)
    if scope_id:
        query = query.where(Observation.scope_id == scope_id)
    total = session.scalar(select(func.count()).select_from(query.subquery()))
    rows = session.scalars(query.order_by(Observation.observed_at,
                                         Observation.scope_id, Observation.id).limit(offset + limit + 1)).all()
    positions = {}
    if has_table(session, "api_weather_locations"):
        positions = {"weatherloc:" + r.location_id: (r.latitude, r.longitude)
                     for r in session.execute(text("SELECT location_id,latitude,longitude FROM api_weather_locations"))}
    from .weather_map import grid_coordinates

    for scope in scopes:
        if scope.startswith("grid:"):
            try:
                _, nx, ny = scope.split(":")
                positions[scope] = grid_coordinates(int(nx), int(ny))
            except (ValueError, ZeroDivisionError):
                pass
    records = [{"id": r.id, "scope_id": r.scope_id, "source": r.source,
                     "kind": r.kind, "target_at": aware(r.observed_at),
                     "issued_at": aware(r.issued_at) if r.issued_at else None,
                     "available_at": aware(r.available_at), "values": r.values,
                     "latitude": positions.get(r.scope_id, (None, None))[0],
                     "longitude": positions.get(r.scope_id, (None, None))[1]}
                    for r in rows]
    if kind in (None,"weather_forecast") and has_table(session,"api_weather_hourly"):
        archive_filter = "mode='historical_fixed_lead' AND received_at<=:now AND target_at>=:start AND target_at<:end"
        params = {"now":now,"start":start,"end":end,"count":offset+limit+1}
        if scope_id:
            archive_filter += " AND location_id=:location"
            params["location"] = scope_id.removeprefix("weatherloc:")
        total += session.execute(text("SELECT count(*) FROM api_weather_hourly WHERE "+archive_filter),params).scalar()
        archive = session.execute(text("SELECT * FROM api_weather_hourly WHERE "+archive_filter+
            " ORDER BY target_at,location_id,request_id,model,lead_days LIMIT :count"),params).mappings()
        def stamp(value):
            return aware(datetime.fromisoformat(value) if isinstance(value,str) else value)
        for row in archive:
            scope = "weatherloc:"+row.location_id
            records.append({"id":f"archive:{row.request_id}:{row.model}:{row.lead_days}:{scope}:{row.target_at}",
                "scope_id":scope,"source":"open_meteo_"+row.model,"kind":"weather_forecast",
                "target_at":stamp(row.target_at),"issued_at":stamp(row.reference_at) if row.reference_at else None,
                "available_at":stamp(row.received_at),"latitude":positions.get(scope,(None,None))[0],
                "longitude":positions.get(scope,(None,None))[1],"values":{"variables":document(row.variables),
                "units":document(row.units),"missing_variables":document(row.missing_variables),"lead_days":row.lead_days}})
        scopes = sorted(set(scopes) | {key for key in positions if key.startswith("weatherloc:")})
    records.sort(key=lambda row:(row["target_at"],row["scope_id"],
        "observation" if isinstance(row["id"],int) else "archive",row["id"]))
    records = records[offset:offset+limit]
    return {
        "date": selected, "scopes": scopes, "truncated": offset+limit < total,
        "has_more": offset+limit < total, "total": total, "records":records,
        "mapping_status": "발전소·예보 격자·관측소 연결 검증 전입니다. 동일 지점·시간·단위가 확인되기 전에는 오차를 계산하지 않습니다.",
    }
