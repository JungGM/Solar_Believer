"""Physical invariants and causal evaluation of PV-only storage policies."""
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.ess import Battery, SimulationRequest, simulate
from backend.app.main import app


def battery(**overrides):
    return Battery(**{**dict(capacity_kwh=20, charge_kw=10, discharge_kw=10,
        charge_efficiency=1, discharge_efficiency=1, min_soc=0, max_soc=1,
        degradation_krw_per_kwh=0), **overrides})


def test_known_two_hour_arbitrage_and_policy():
    result = simulate(SimulationRequest(battery=battery(), forecast_kwh=[10, 0],
        prices_krw_kwh=[10, 100], uncertainty_fraction=0))
    path = result["forecast"]
    assert path["immediate_revenue_krw"] == 100
    assert path["ess_net_krw"] == 1000
    assert path["incremental_profit_krw"] == 900
    assert path["initial_soc_pct"] == path["final_soc_pct"] == 0
    assert path["series"][0]["charge_kwh"] == 10
    assert result["expected_ess_net_krw"] == 1000


def test_flat_price_does_not_cycle_lossy_battery():
    result = simulate(SimulationRequest(battery=Battery(), forecast_kwh=[30] * 24,
        prices_krw_kwh=[100] * 24))
    assert result["forecast"]["charge_kwh"] == 0
    assert result["forecast"]["incremental_profit_krw"] == 0
    assert result["forecast"]["dispatch"]["reason_code"] == "not_profitable"


def test_large_pv_revenue_does_not_change_storage_actions_or_create_tie_cycles():
    result = simulate(SimulationRequest(battery=Battery(), forecast_kwh=[1e8,1e8,0],
        prices_krw_kwh=[100,100,100]))
    assert result["expected_incremental_profit_krw"] == 0
    assert result["forecast"]["charge_kwh"] == 0
    rows = [p for p in result["policy"] if p["hour_index"] == 0 and p["soc_pct"] == 10]
    assert all(p["action"] == "대기" for p in rows)


def test_cheap_night_without_pv_does_not_create_grid_charging():
    result = simulate(SimulationRequest(forecast_kwh=[0, 50000, 0],
        prices_krw_kwh=[100, 181, 190.49]))["forecast"]
    assert result["charge_kwh"] == result["discharge_kwh"] == 0
    diagnostics = result["dispatch"]
    assert diagnostics["status"] == "idle"
    assert diagnostics["reason_code"] == "not_profitable"
    assert diagnostics["best_pair"]["charge_hour"] == 1  # The cheap night hour has no PV.
    assert diagnostics["best_pair"]["break_even_sale_price_krw_kwh"] == pytest.approx(
        (181 + 1.9025 * 10) / 0.9025)
    assert diagnostics["min_soc_pct"] == diagnostics["max_soc_pct"] == 10


def test_dispatch_reports_soc_peak_even_when_initial_and_final_are_equal():
    result = simulate(SimulationRequest(forecast_kwh=[50, 0], prices_krw_kwh=[10, 100]))["forecast"]
    assert result["initial_soc_pct"] == result["final_soc_pct"] == 10
    assert result["dispatch"]["status"] == "cycling"
    assert result["dispatch"]["max_soc_pct"] == pytest.approx(33.75)
    assert result["dispatch"]["charge_hours"] == [0]
    assert result["dispatch"]["discharge_hours"] == [1]


def test_deterministic_sdp_matches_independent_linear_program():
    from scipy.optimize import linprog

    b = battery(capacity_kwh=20, charge_kw=10, discharge_kw=10)
    pv, prices = [10, 10, 0, 0], [10, 20, 100, 80]
    n = len(pv)
    # Independent energy-balance formulation: [charge, discharge, stored energy].
    objective = np.array(prices + [-p for p in prices] + [0]*n, dtype=float)
    equations = np.zeros((n, 3*n))
    for h in range(n):
        equations[h, h] = -b.charge_efficiency
        equations[h, n+h] = 1/b.discharge_efficiency
        equations[h, 2*n+h] = 1
        if h:
            equations[h, 2*n+h-1] = -1
    bounds = ([(0, min(b.charge_kw, value)) for value in pv] + [(0,b.discharge_kw)]*n
              + [(0,b.capacity_kwh*(b.max_soc-b.min_soc))]*(n-1) + [(0,0)])
    optimum = linprog(objective, A_eq=equations, b_eq=np.zeros(n), bounds=bounds, method="highs")
    assert optimum.success
    result = simulate(SimulationRequest(battery=b, forecast_kwh=pv, prices_krw_kwh=prices,
        uncertainty_fraction=0))["forecast"]
    assert result["incremental_profit_krw"] == pytest.approx(-optimum.fun)


def test_sdp_expected_value_uses_the_displayed_probability_distribution():
    request = SimulationRequest(battery=battery(), forecast_kwh=[10, 0], prices_krw_kwh=[10, 100])
    result = simulate(request)
    # Current PV is observed before acting. With two hours and lossless storage,
    # the analytic action is to carry min(PV, 10) into the expensive second hour.
    scenarios = result["distribution"]["hours"][0]["scenarios"]
    expected = sum(s["probability"] * (s["generation_kwh"] * 10 + min(s["generation_kwh"], 10) * 90)
                   for s in scenarios)
    assert result["expected_ess_net_krw"] == pytest.approx(expected)
    assert len({row["pv_scenario"] for row in result["policy"] if row["hour_index"] == 0}) == 5


@pytest.mark.parametrize("generation,code", [([0, 0], "no_pv"), ([0, 10], "no_later_sale")])
def test_dispatch_explains_missing_pv_or_remaining_sale_window(generation, code):
    result = simulate(SimulationRequest(forecast_kwh=generation, prices_krw_kwh=[10, 100]))["forecast"]
    assert result["dispatch"]["reason_code"] == code


def test_no_pv_no_free_initial_inventory():
    result = simulate(SimulationRequest(forecast_kwh=[0] * 24, prices_krw_kwh=list(range(24))))
    assert result["forecast"]["ess_net_krw"] == 0
    assert result["forecast"]["discharge_kwh"] == 0
    assert result["forecast"]["initial_soc_pct"] == result["forecast"]["final_soc_pct"] == 10


def test_small_power_not_lost_in_large_soc_grid():
    result = simulate(SimulationRequest(battery=battery(capacity_kwh=1e6, charge_kw=0.1, discharge_kw=0.1),
        forecast_kwh=[0.1, 0], prices_krw_kwh=[1, 100], uncertainty_fraction=0))
    assert result["forecast"]["incremental_profit_krw"] == pytest.approx(9.9)


def test_realized_generation_never_enters_policy_training():
    request = SimulationRequest(forecast_kwh=[10, 3, 0], prices_krw_kwh=[10, 20, 100], battery=battery())
    first = simulate(request.model_copy(update={"actual_kwh": [2, 1, 0]}))
    second = simulate(request.model_copy(update={"actual_kwh": [18, 8, 0]}))
    assert first["policy"] == second["policy"]
    assert first["forecast"] == second["forecast"]
    assert first["expected_ess_net_krw"] == second["expected_ess_net_krw"]
    assert first["actual"]["immediate_revenue_krw"] == 40
    assert second["actual"]["immediate_revenue_krw"] == 340


def test_random_forecast_and_actual_paths_obey_physics():
    rng = np.random.default_rng(4)
    b = Battery(capacity_kwh=123, charge_kw=13, discharge_kw=9,
                charge_efficiency=0.93, discharge_efficiency=0.88, min_soc=0.15, max_soc=0.87)
    forecasts = rng.uniform(0, 100, 24).tolist()
    actuals = rng.uniform(0, 160, 24).tolist()
    result = simulate(SimulationRequest(battery=b, forecast_kwh=forecasts,
        actual_kwh=actuals, prices_krw_kwh=rng.uniform(-20, 200, 24).tolist()))
    for name in ("forecast", "actual"):
        path = result[name]
        energy = b.capacity_kwh * b.min_soc
        for row in path["series"]:
            c, d = row["charge_kwh"], row["discharge_kwh"]
            assert -1e-7 <= c <= min(b.charge_kw, row["generation_kwh"]) + 1e-7
            assert -1e-7 <= d <= b.discharge_kw + 1e-7
            assert c * d == 0
            energy += c * b.charge_efficiency - d / b.discharge_efficiency
            assert b.min_soc * b.capacity_kwh - 1e-7 <= energy <= b.max_soc * b.capacity_kwh + 1e-7
            assert row["soc_pct"] == pytest.approx(energy / b.capacity_kwh * 100)
            assert row["sold_kwh"] == pytest.approx(row["generation_kwh"] - c + d)
            assert row["ess_net_krw"] == pytest.approx(row["sold_kwh"] * row["price_krw_kwh"]
                - (c + d) * b.degradation_krw_per_kwh)
        assert path["final_soc_pct"] == pytest.approx(path["initial_soc_pct"])
        assert path["loss_kwh"] >= -1e-7
        assert path["incremental_profit_krw"] == pytest.approx(path["ess_net_krw"] - path["immediate_revenue_krw"])


@pytest.mark.parametrize("updates", [
    {"forecast_kwh": [-1, 0]}, {"forecast_kwh": [float("nan"), 0]},
    {"prices_krw_kwh": [1]}, {"actual_kwh": [1, 2, 3]},
    {"prices_krw_kwh": [float("inf"), 1]}, {"uncertainty_fraction": 1.1},
])
def test_invalid_inputs_rejected(updates):
    with pytest.raises(ValidationError):
        SimulationRequest(**{**dict(forecast_kwh=[1, 0], prices_krw_kwh=[10, 100]), **updates})


def test_api_persists_completed_dispatch_and_checks_soc(factory):
    from backend.app.db import get_session
    from backend.app.ess_storage import OptimizationRun, DispatchStep
    from sqlalchemy import select

    def override():
        with factory() as session:
            yield session
    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            request = {"forecast_kwh": [10, 0], "prices_krw_kwh": [10, 100], "battery": battery().model_dump()}
            response = client.post("/api/v1/ess/simulate", json=request)
            assert response.status_code == 200
            result=response.json()
            assert result["is_simulation"] is True
            assert result["actual"] is None
            assert result["status"] == "completed"
            saved=client.get("/api/v1/ess/runs/"+result["run_id"]).json()
            assert saved["status"] == "completed"
            assert len(saved["steps"]) == 2
            assert saved["distribution"] == result["distribution"]
            with factory() as session:
                assert session.get(OptimizationRun,result["run_id"]).finished_at is not None
                assert len(session.scalars(select(DispatchStep)).all()) == 2
            request["battery"]["min_soc"] = 0.9
            request["battery"]["max_soc"] = 0.1
            assert client.post("/api/v1/ess/simulate", json=request).status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_source_preserves_raw_units_and_requires_complete_model(factory):
    from datetime import date

    from backend.app.db import get_session
    from backend.app.prediction_lab import ForecastExperiment, ForecastExperimentModel

    with factory.begin() as session:
        session.add(ForecastExperiment(id="ess-source", scope_id="plant", plant={"name": "시험 발전소"},
            target_date=date(2026, 1, 1), input_mode="archive", status="completed",
            configuration={"model_ids": ["model"]}))
        session.flush()
        session.add(ForecastExperimentModel(experiment_id="ess-source", model_id="model", definition={"revision": 1},
            status="completed", predictions=[{"hour": f"{h:02d}:00", "prediction_raw": float(h)} for h in range(24)]))

    def override():
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/ess/source/ess-source")
            assert response.status_code == 200
            result = response.json()
            assert result["requires_kwh_conversion"] is True
            assert result["series"][12]["model"] == 12
            assert result["actual_hours"] == 0
            assert all(p["actual"] is None for p in result["series"])
            assert client.get("/api/v1/ess/source/missing").status_code == 404
        with factory.begin() as session:
            from sqlalchemy import select
            row = session.scalar(select(ForecastExperimentModel))
            row.predictions = row.predictions[:23]
        with TestClient(app) as client:
            assert client.get("/api/v1/ess/source/ess-source").status_code == 409
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_db_smp_region_time_revision_and_server_side_calculation(factory):
    from datetime import datetime, timedelta, timezone

    from backend.app.db import get_session
    from backend.app.models import Observation, utcnow

    start = datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=9))).astimezone(timezone.utc)
    with factory.begin() as session:
        for zone in ("land", "jeju"):
            for h in range(24):
                session.add(Observation(source="kpx_smp", record_key=f"{zone}-{h}", kind="market",
                    scope_id=f"market:{zone}", observed_at=start + timedelta(hours=h),
                    available_at=start - timedelta(hours=1),
                    values={"smp_krw_kwh": (10 if h == 0 else 100) if zone == "land" else 200}))
        session.add(Observation(source="kpx_smp", record_key="correction", kind="market", scope_id="market:land",
            observed_at=start + timedelta(hours=12), available_at=start + timedelta(days=1), values={"smp_krw_kwh": -3}))
        session.add(Observation(source="kpx_smp", record_key="future", kind="market", scope_id="market:land",
            observed_at=start, available_at=utcnow() + timedelta(days=1), values={"smp_krw_kwh": 9999}))

    def override():
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            data = client.get("/api/v1/ess/prices?target_date=2026-01-01&zone=land").json()
            assert data["complete"] and data["hours"] == 24
            assert data["prices_krw_kwh"][0] == 10  # KST midnight, not UTC midnight.
            assert data["prices_krw_kwh"][12] == -3  # Latest available correction, negative prices allowed.
            assert client.get("/api/v1/ess/prices?target_date=2026-01-01&zone=jeju").json()["prices_krw_kwh"] == [200] * 24
            missing = client.get("/api/v1/ess/prices?target_date=2026-01-02&zone=land").json()
            assert missing["hours"] == 0 and missing["prices_krw_kwh"] == [None] * 24
            request = {"battery": battery().model_dump(), "forecast_kwh": [10] + [0] * 23,
                       "prices_krw_kwh": [999] * 24, "market_date": "2026-01-01", "market_zone": "land"}
            result = client.post("/api/v1/ess/simulate", json=request)
            assert result.status_code == 200
            assert result.json()["forecast"]["immediate_revenue_krw"] == 100
            assert result.json()["price_source"]["source"] == "kpx_smp"
            request["market_date"] = "2026-01-02"
            assert client.post("/api/v1/ess/simulate", json=request).status_code == 409
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_failed_calculation_never_exposes_partial_dispatch(factory,monkeypatch):
    from backend.app.db import get_session
    from backend.app import ess
    from backend.app.ess_storage import OptimizationRun, DispatchStep
    from sqlalchemy import select
    def override():
        with factory() as session:
            yield session
    def broken(*args):
        raise RuntimeError("calculation failed")
    app.dependency_overrides[get_session]=override
    monkeypatch.setattr(ess,"simulate",broken)
    try:
        with TestClient(app,raise_server_exceptions=False) as client:
            assert client.post("/api/v1/ess/simulate",json={"forecast_kwh":[10,0],"prices_krw_kwh":[10,100]}).status_code==500
            with factory() as session:
                row=session.scalar(select(OptimizationRun))
                assert row.status=="failed" and row.finished_at is not None
                assert session.scalar(select(DispatchStep)) is None
                identifier=row.id
            body=client.get("/api/v1/ess/runs/"+identifier).json()
            assert body["status"]=="failed" and "steps" not in body
    finally:
        app.dependency_overrides.clear()
