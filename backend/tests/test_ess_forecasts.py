from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest

from backend.app.auto_forecast import AutoForecastInput, AutoForecastOutput, AutoForecastRun
from backend.app.db import get_session
from backend.app.main import app
from backend.app.models import Observation, Plant

FIRST = datetime(2026, 1, 1, 15, tzinfo=timezone.utc)  # Jan 2, 00:00 KST.
TARGET = date(2026, 1, 2)


@pytest.fixture
def forecasts_client(factory, monkeypatch):
    monkeypatch.setattr("backend.app.ess_forecasts.utcnow", lambda: FIRST + timedelta(days=1, hours=1))
    with factory.begin() as session:
        session.add_all([
            Plant(id="a", name="발전소 A", capacity_kw=100, smp_zone="land", generation_source="ewp_solar"),
            Plant(id="b", name="발전소 B", capacity_kw=100, smp_zone="jeju", generation_source="ewp_solar"),
        ])
        for i, model in enumerate(("Ver2_1", "Ver10_1", "Ver10_1")):
            sha = str(i) * 64
            session.add(AutoForecastInput(sha256=sha, target_date=TARGET,
                cutoff_at=FIRST-timedelta(hours=3-i), payload={}))
            session.flush()
            session.add(AutoForecastRun(id=f"run-{i}", input_sha256=sha, model_sha256="a"*64,
                model_id=model, target_date=TARGET, status="completed"))
            session.flush()
            for scope in ("a", "b"):
                session.add(AutoForecastOutput(run_id=f"run-{i}", scope_id=scope, source="ewp_solar",
                    predictions=[{"target_start":(FIRST+timedelta(hours=h)).isoformat(),
                                  "prediction_raw":float((i+1)*1000) if h == 0 else 0.0} for h in range(24)]))
        for h in range(24):
            session.add(Observation(source="ewp_solar", record_key=f"actual-{h}", kind="generation", scope_id="a",
                observed_at=FIRST+timedelta(hours=h), available_at=FIRST,
                values={"generation_raw":1000 if h==0 else 0, "source_dataset":"15099650"}))
            session.add(Observation(source="other", record_key=f"wrong-{h}", kind="generation", scope_id="a",
                observed_at=FIRST+timedelta(hours=h), available_at=FIRST+timedelta(days=1),
                values={"generation_kwh":99999}))
            session.add(Observation(source="kpx_smp", record_key=f"price-{h}", kind="market", scope_id="market:land",
                observed_at=FIRST+timedelta(hours=h), available_at=FIRST,
                values={"smp_krw_kwh":10 if h==0 else 100}))
        for days in range(1, 7):
            for h in range(24):
                at = FIRST - timedelta(days=days) + timedelta(hours=h)
                session.add(Observation(source="ewp_solar", record_key=f"history-{days}-{h}",
                    kind="generation", scope_id="a", observed_at=at, available_at=at + timedelta(hours=1),
                    values={"generation_raw":1000 if h == 12 else 0, "source_dataset":"15099650"}))

    def override():
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            yield client, factory
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_index_groups_saved_plants_dates_and_models_with_latest_input(forecasts_client):
    client, _ = forecasts_client
    result = client.get("/api/v1/ess/forecasts/options").json()
    assert [p["name"] for p in result["plants"]] == ["발전소 A"]
    assert result["excluded_count"] == 1
    assert result["plants"][0]["actual_coverage"]["complete_hours"] == 168
    assert result["dates"] == ["2026-01-02"]
    assert result["model_ids"] == ["Ver10_1", "Ver2_1"]
    assert len(result["forecasts"]) == 2
    chosen = next(p for p in result["forecasts"] if p["scope_id"]=="a" and p["model_id"]=="Ver10_1")
    source = client.get(f"/api/v1/ess/forecasts/{chosen['key']}").json()
    assert source["run_id"] == "run-2"
    assert source["unit"] == "kWh"
    assert source["series"][0] == {"hour":"00:00", "forecast_kwh":3.0, "actual_kwh":1.0}
    assert source["actual_hours"] == 24
    assert client.get("/api/v1/ess/forecasts/999999").status_code == 404


def test_unmeasured_plant_is_rejected_by_detail_and_simulation(forecasts_client):
    from sqlalchemy import select

    client, factory = forecasts_client
    with factory() as session:
        key = session.scalar(select(AutoForecastOutput.id).where(AutoForecastOutput.scope_id == "b"))
    detail = client.get(f"/api/v1/ess/forecasts/{key}")
    assert detail.status_code == 409 and "실측" in detail.json()["detail"]
    assert client.post("/api/v1/ess/simulate", json={"forecast_id":key,
        "forecast_kwh":[1]*24, "prices_krw_kwh":[1]*24}).status_code == 409


@pytest.mark.parametrize("damage", ["missing_hour", "zero_day", "negative_revision", "stale", "wrong_source"])
def test_partial_zero_stale_or_wrong_source_history_cannot_be_ess_candidate(forecasts_client, monkeypatch, damage):
    from sqlalchemy import select

    client, factory = forecasts_client
    with factory.begin() as session:
        row = session.scalar(select(Observation).where(Observation.record_key == "history-2-12"))
        if damage == "missing_hour":
            session.delete(row)
        elif damage == "wrong_source":
            row.source = "other"
        elif damage == "zero_day":
            row.values = {"generation_raw":0}
        elif damage == "negative_revision":
            session.add(Observation(source="ewp_solar", scope_id="a", record_key="new-invalid",
                kind="generation", observed_at=row.observed_at, available_at=FIRST + timedelta(hours=1),
                values={"generation_raw":-1}))
        elif damage == "stale":
            monkeypatch.setattr("backend.app.ess_forecasts.utcnow", lambda: FIRST + timedelta(days=4))
        key = session.scalar(select(AutoForecastOutput.id).where(AutoForecastOutput.scope_id == "a"))
    assert client.get("/api/v1/ess/forecasts/options").json()["plants"] == []
    assert client.get(f"/api/v1/ess/forecasts/{key}").status_code == 409


def test_simulation_pins_saved_forecast_actual_and_region(forecasts_client):
    client, _ = forecasts_client
    index = client.get("/api/v1/ess/forecasts/options").json()
    chosen = next(p for p in index["forecasts"] if p["scope_id"]=="a" and p["model_id"]=="Ver10_1")
    response = client.post("/api/v1/ess/simulate", json={"forecast_id":int(chosen["key"]),
        "forecast_kwh":[999]*24, "actual_kwh":[999]*24, "prices_krw_kwh":[999]*24,
        "market_zone":"jeju", "market_date":"2026-01-01"})
    assert response.status_code == 200
    result = response.json()
    assert result["forecast_source"]["model_id"] == "Ver10_1"
    assert result["price_source"]["zone"] == "land"
    assert result["price_source"]["target_date"] == "2026-01-02"
    assert result["forecast"]["immediate_revenue_krw"] == 30
    assert result["actual"]["immediate_revenue_krw"] == 10


def test_rejects_duplicate_forecast_hours(forecasts_client):
    client, factory = forecasts_client
    index = client.get("/api/v1/ess/forecasts/options").json()
    key = int(index["forecasts"][0]["key"])
    with factory.begin() as session:
        output = session.get(AutoForecastOutput, key)
        values = list(output.predictions)
        values[1] = values[0]
        output.predictions = values
    assert client.get(f"/api/v1/ess/forecasts/{key}").status_code == 409


def test_collector_only_plant_uses_linked_coordinates_for_jeju(factory):
    from sqlalchemy import Column, Float, JSON, MetaData, Table
    from backend.app.ess_forecasts import plant_catalog

    locations = Table("api_weather_locations", MetaData(), Column("latitude", Float),
                      Column("longitude", Float), Column("members", JSON))
    with factory.begin() as session:
        locations.create(session.connection())
        session.execute(locations.insert(), {"latitude":33.4, "longitude":126.5,
            "members":[{"scope_id":"collector-jeju"}]})
        assert plant_catalog(session)["collector-jeju"]["smp_zone"] == "jeju"
