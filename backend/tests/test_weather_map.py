import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.app.db import get_session
from backend.app.main import app
from backend.app.models import Observation
from backend.app.weather_map import grid_coordinates


@pytest.fixture
def client(factory):
    def session():
        with factory() as db:
            yield db
    app.dependency_overrides[get_session] = session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_weather_map_empty_and_validation(client):
    result = client.get("/api/v1/workspace/weather-map?date=2026-01-01")
    assert result.status_code == 200
    assert result.json()["points"] == []
    assert result.json()["provider"] == "Open-Meteo"
    for query in ["hour=24", "model=wrong", "date=1999-01-01"]:
        assert client.get("/api/v1/workspace/weather-map?" + query).status_code == 422


def test_raw_weather_paging_date_and_grid_coordinates(factory, client):
    at = datetime(2026, 1, 1, 3, tzinfo=timezone.utc)
    with factory.begin() as db:
        for i in range(3):
            db.add(Observation(source="kma", record_key=str(i), kind="weather_forecast",
                scope_id="grid:60:127", observed_at=at, available_at=at, issued_at=at,
                collected_at=at, values={"category":"TMP","value_raw":str(i)},is_demo=False))
    first = client.get("/api/v1/workspace/weather?date=2026-01-01&limit=1").json()
    second = client.get("/api/v1/workspace/weather?date=2026-01-01&limit=1&offset=1").json()
    assert first["total"] == second["total"] == 3
    assert first["records"][0]["id"] != second["records"][0]["id"]
    assert first["has_more"]
    assert 37.5 < first["records"][0]["latitude"] < 37.7
    assert 126.9 < first["records"][0]["longitude"] < 127.1
    assert client.get("/api/v1/workspace/weather?date=2026-01-02&limit=1").json()["total"] == 0
    lat, lon = grid_coordinates(60,127)
    assert abs(lat - 37.579871) < 0.0001 and abs(lon - 126.989352) < 0.0001


def test_latest_weather_at_exact_registered_location_with_source(factory, client):
    with factory.begin() as db:
        db.execute(text("CREATE TABLE api_weather_locations (location_id TEXT,latitude FLOAT,"
                        "longitude FLOAT,members TEXT)"))
        db.execute(text("CREATE TABLE api_weather_hourly (request_id TEXT,location_id TEXT,model TEXT,"
            "mode TEXT,lead_days INT,target_at TIMESTAMP,received_at TIMESTAMP,reference_at TIMESTAMP,"
            "variables TEXT,units TEXT,missing_variables TEXT)"))
        db.execute(text("INSERT INTO api_weather_locations VALUES ('exact',35,127,:members),"
                        "('nearby',35.1,127.1,'[]')"),
                   {"members": json.dumps([{"scope_id": "plant:a"}])})
        for request, mode, lead, received, value in [
            ("old", "live_forecast", None, datetime(2025, 12, 31, tzinfo=timezone.utc), 9),
            ("new", "live_forecast", None, datetime(2026, 1, 1, tzinfo=timezone.utc), None),
            ("archive", "historical_fixed_lead", 1, datetime(2026, 1, 2, tzinfo=timezone.utc), 999),
            ("future", "live_forecast", None, datetime(2099, 1, 1, tzinfo=timezone.utc), 888),
        ]:
            db.execute(text("INSERT INTO api_weather_hourly VALUES "
                "(:request,'exact','gfs_global',:mode,:lead,:target,:received,:reference,"
                ":variables,:units,'[]')"),
                {"request": request, "mode": mode, "lead": lead,
                 "target": datetime(2026, 1, 1, 3, tzinfo=timezone.utc), "received": received,
                 "reference": datetime(2025, 12, 31, tzinfo=timezone.utc),
                 "variables": json.dumps({"temperature_2m": value}), "units": '{"temperature_2m":"°C"}'})
    result = client.get("/api/v1/workspace/weather-map?date=2026-01-01&hour=12&scope_id=plant:a").json()
    point = next(p for p in result["points"] if p["location_id"] == "exact")
    assert point["weather"]["request_id"] == "new"
    assert point["weather"]["variables"]["temperature_2m"] is None
    assert next(p for p in result["points"] if p["location_id"] == "nearby")["weather"] is None
    assert len(result["hourly"]) == 1
    assert result["selected_location_id"] == "exact"
    assert result["live_api"] == "https://api.open-meteo.com/v1/forecast"
    assert client.get("/api/v1/workspace/weather-map?date=2026-01-01&scope_id=unmapped").json()["hourly"] == []
    archive = client.get("/api/v1/workspace/weather?date=2026-01-01&scope_id=weatherloc:exact&limit=1").json()
    assert archive["total"] == 1
    record = archive["records"][0]
    assert record["source"] == "open_meteo_gfs_global"
    assert record["values"]["variables"]["temperature_2m"] == 999
    assert record["latitude"] == 35 and record["longitude"] == 127
    assert client.get("/api/v1/workspace/weather?date=2026-01-01&kind=weather_observation").json()["total"] == 0
    collected = client.get("/api/v1/collection").json()
    historical = [row for row in collected["sources"] if row["kind"] == "weather_archive"]
    assert len(historical) == 1 and historical[0]["rows"] == 1
    latest = client.get("/api/v1/collection/weather-archive?limit=1").json()
    assert latest["date"] == "2026-01-01" and latest["total"] == 3
