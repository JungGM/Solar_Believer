from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.app.collection import generation_display, publication_status
from backend.app.db import get_session
from backend.app.main import app
from backend.app.models import Observation


@pytest.fixture
def client(factory):
    def session():
        with factory() as db:
            yield db
    app.dependency_overrides[get_session] = session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_publication_requires_explicit_fresh_response():
    now = datetime.now(timezone.utc)
    poll = {"state": "partial", "finished_at_utc": now.isoformat(),
            "errors": [{"code": "NO_DATA_YET"}]}
    assert publication_status(poll, now)[0] == "not_published"
    assert publication_status({}, now)[0] == "unknown"
    assert publication_status({**poll, "errors": [{"code": "02"}]}, now)[0] == "error"
    assert publication_status(poll, now + timedelta(days=2))[0] == "stale"


def test_collection_preserves_raw_units_filters_demo_and_future(factory, client):
    at = datetime(2026, 1, 1, 3, tzinfo=timezone.utc)
    with factory.begin() as db:
        for key, demo, available in [("ok", False, at), ("demo", True, at),
                                     ("future", False, at + timedelta(days=36500))]:
            db.add(Observation(source="koen_solar", record_key=key, kind="generation",
                scope_id="source:unregistered", observed_at=at, available_at=available,
                collected_at=at, values={"generation_raw": 12, "unit_status": "unverified"},
                is_demo=demo))
    result = client.get("/api/v1/collection").json()
    assert result["sources"][0]["rows"] == 1
    assert result["sources"][0]["publication_state"] == "unknown"
    rows = client.get("/api/v1/collection/records?source=koen_solar&date=2026-01-01").json()
    assert len(rows["records"]) == 1
    values = rows["records"][0]["values"]
    assert values["generation_raw"] == 12 and values["unit_status"] == "unverified"
    assert values["display_generation"] == 12 and values["display_unit"] == "kWh"
    assert values["display_unit_basis"] == "user_selected_kwh"
    assert client.get("/api/v1/collection/records?source=koen_solar&date=1999-01-01").status_code == 422
    assert client.get("/api/v1/collection/records?source=koen_solar&offset=-1").status_code == 422


def test_generation_display_converts_only_documented_dataset_and_preserves_missing():
    raw = {"generation_raw":12500,"source_dataset":"15099650","unit_status":"not_independently_verified"}
    display = generation_display("ewp_solar",raw)
    assert display["display_generation"] == 12.5 and display["display_unit"] == "kWh"
    assert display["display_power_kw"] == 12.5 and display["display_power_unit"] == "kW"
    assert generation_display("ewp_solar",{**raw,"interval_start_kst":"2026-01-01T00:00:00+09:00",
        "interval_end_kst":"2026-01-01T00:30:00+09:00"})["display_power_kw"] == 25
    assert display["generation_raw"] == raw["generation_raw"]
    assert "generation_kwh" not in display and "display_generation" not in raw
    assert generation_display("koen_solar",raw)["display_unit"] == "kWh"
    assert generation_display("koen_solar",raw)["display_generation"] == 12500
    assert generation_display("koen_solar",raw)["display_power_unit"] == "kW"
    assert generation_display("koen_solar",{"generation_raw":44900})["display_generation"] == 44900
    assert generation_display("koen_solar",{"generation_kwh":12.5})["display_power_kw"] == 12.5
    assert generation_display("ewp_solar",{**raw,"generation_raw":None})["display_generation"] is None
    assert generation_display("ewp_solar",{**raw,"generation_raw":0})["display_generation"] == 0


def test_generation_map_exact_day_hour_and_source_scope(factory, client):
    at = datetime(2026,1,1,3,tzinfo=timezone.utc)  # 12:00 KST
    with factory.begin() as db:
        for source,key,stamp,demo,available in [
            ("koen_solar","one",at,False,at),("kospo_solar","two",at,False,at),
            ("koen_solar","other-hour",at+timedelta(hours=1),False,at),
            ("koen_solar","demo",at,True,at),
            ("koen_solar","future",at,False,at+timedelta(days=36500))]:
            db.add(Observation(source=source,record_key=key,kind="generation",scope_id="same",
                observed_at=stamp,available_at=available,is_demo=demo,values={"generation_raw":12}))
    response = client.get("/api/v1/collection/generation-map?date=2026-01-01&hour=12")
    assert response.status_code == 200
    rows = response.json()["records"]
    assert len(rows) == 2 and {r["source"] for r in rows} == {"koen_solar","kospo_solar"}
    assert client.get("/api/v1/collection/generation-map?date=2026-01-02&hour=12").json()["records"] == []
    assert client.get("/api/v1/collection/generation-map?date=2026-01-01&hour=24").status_code == 422


def test_generation_activity_uses_calendar_months_and_historical_records(factory, client):
    available = datetime(2026,1,1,tzinfo=timezone.utc)
    with factory.begin() as db:
        for scope,stamp,value,demo,future in [
            ("boundary","2026-07-31T00:00:00+09:00",1,False,False),
            ("expired","2026-07-30T23:00:00+09:00",1,False,False),
            ("zero","2026-10-31T23:00:00+09:00",0,False,False),
            ("after-date","2026-11-01T00:00:00+09:00",1,False,False),
            ("missing","2026-10-01T12:00:00+09:00",None,False,False),
            ("demo","2026-10-01T12:00:00+09:00",1,True,False),
            ("unavailable","2026-10-01T12:00:00+09:00",1,False,True),
            ("feb-end","2026-02-28T00:00:00+09:00",1,False,False),
        ]:
            db.add(Observation(source="koen_solar",record_key=scope,scope_id=scope,kind="generation",
                observed_at=datetime.fromisoformat(stamp).astimezone(timezone.utc),available_at=available+timedelta(days=36500) if future else available,
                is_demo=demo,values={"generation_raw":value}))
    result = client.get("/api/v1/collection/generation-activity?date=2026-10-31").json()
    assert result["cutoff_date"] == "2026-07-31"
    assert {r["scope_id"] for r in result["records"]} == {"boundary","zero"}
    result = client.get("/api/v1/collection/generation-activity?date=2026-05-31").json()
    assert result["cutoff_date"] == "2026-02-28"
    assert {r["scope_id"] for r in result["records"]} == {"feb-end"}


def test_optional_collectors_do_not_break_clean_database(client):
    for path in ["datasets?dataset=missing", "weather-archive?date=2026-01-01",
                 "forecast-grids?date=2026-01-01"]:
        result = client.get("/api/v1/collection/" + path)
        assert result.status_code == 200
        assert result.json()["records"] == []


def test_new_generators_use_first_record_in_six_calendar_months(factory, client):
    available = datetime(2026,1,1,tzinfo=timezone.utc)
    with factory.begin() as db:
        for index,(scope,stamp,value,demo,future) in enumerate([
            ("boundary","2026-04-30T00:00:00+09:00",1,False,False),
            ("old","2026-04-29T23:00:00+09:00",1,False,False),
            ("existing","2026-01-01T00:00:00+09:00",1,False,False),
            ("existing","2026-10-30T12:00:00+09:00",1,False,False),
            ("zero","2026-10-30T12:00:00+09:00",0,False,False),
            ("after-date","2026-11-01T00:00:00+09:00",1,False,False),
            ("missing","2026-06-01T12:00:00+09:00",None,False,False),
            ("demo","2026-06-01T12:00:00+09:00",1,True,False),
            ("unavailable","2026-06-01T12:00:00+09:00",1,False,True),
        ]):
            db.add(Observation(source="koen_solar",record_key=f"new-{index}",scope_id=scope,kind="generation",
                observed_at=datetime.fromisoformat(stamp).astimezone(timezone.utc),
                available_at=available+timedelta(days=36500) if future else available,
                is_demo=demo,values={"generation_raw":value}))
    result = client.get("/api/v1/collection/generation-activity?date=2026-10-31").json()
    assert result["new_cutoff_date"] == "2026-04-30"
    assert {r["scope_id"] for r in result["new_records"]} == {"boundary","zero"}
    assert {r["scope_id"] for r in result["records"]} == {"existing","zero"}


def test_latest_lists_need_no_date_or_source_and_show_each_forecast_provider(factory, client):
    with factory.begin() as db:
        for source, day, count in [("kma_vilage_forecast", 5, 5), ("open_meteo_gfs_global", 2, 1)]:
            for index in range(count):
                at = datetime(2026, 1, day, 3, index, tzinfo=timezone.utc)
                db.add(Observation(source=source, record_key=str(index), kind="weather_forecast",
                    scope_id="grid:a", observed_at=at, available_at=at, collected_at=at,
                    values={"temperature_c": 5}, is_demo=False))
        db.add(Observation(source="kpx_smp", record_key="smp", kind="market", scope_id="market:land",
            observed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            available_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            values={"smp_krw_kwh": 100}, is_demo=False))
    forecasts = client.get("/api/v1/collection/records?kind=weather_forecast&limit=2").json()
    assert {r["source"] for r in forecasts["records"]} == {"kma_vilage_forecast", "open_meteo_gfs_global"}
    assert forecasts["source_dates"] == {"kma_vilage_forecast": "2026-01-05", "open_meteo_gfs_global": "2026-01-02"}
    assert forecasts["has_more"]
    assert forecasts["total"] == 6
    next_page = client.get("/api/v1/collection/records?kind=weather_forecast&limit=2&offset=2").json()
    assert {r["id"] for r in forecasts["records"]}.isdisjoint(r["id"] for r in next_page["records"])
    dated = client.get("/api/v1/collection/records?kind=weather_forecast&date=2026-01-02&limit=2").json()
    assert dated["total"] == 1 and dated["records"][0]["source"] == "open_meteo_gfs_global"
    prices = client.get("/api/v1/collection/records?kind=market").json()
    assert len(prices["records"]) == 1
    assert prices["records"][0]["provider"] == "전력거래소 SMP"


def test_unregistered_resource_uses_exact_location_identity(factory, client):
    with factory.begin() as db:
        db.execute(text("CREATE TABLE collector_resource_registry (source TEXT,resource TEXT,"
                        "scope_id TEXT,name TEXT,metadata TEXT)"))
        db.execute(text("CREATE TABLE collector_resource_locations (source TEXT,resource TEXT,"
                        "latitude FLOAT,longitude FLOAT,status TEXT,provenance TEXT)"))
        db.execute(text("INSERT INTO collector_resource_registry VALUES "
            "('kospo','plant:1','raw:one','발전기 1','{}'),"
            "('kospo','plant:21','raw:other','발전기 21','{}')"))
        db.execute(text("INSERT INTO collector_resource_locations VALUES "
            "('kospo','plant:1',35.1,128.2,'provider_coordinates',"
            "'{\"coordinate_source\":\"https://example.com/official\"}')"))
    response = client.get("/api/v1/workspace/plants")
    assert response.status_code == 200
    plants = {p["id"]: p for p in response.json()["plants"]}
    assert plants["raw:one"]["latitude"] == 35.1
    assert plants["raw:one"]["coordinate_source"] == "https://example.com/official"
    assert plants["raw:one"]["capacity_kw"] is None
    assert plants["raw:other"]["latitude"] is None
    assert plants["raw:other"]["location_status"] == "missing"
