from datetime import date, datetime, timedelta, timezone

import numpy as np
import pytest

from backend.app.auto_forecast import AutoForecastInput, AutoForecastOutput, AutoForecastRun
from backend.app.ess_distribution import centred_distribution, compare_actuals, saved_distribution
from backend.app.models import Observation


def test_forecast_100_is_distribution_centre_and_weights_sum_to_one():
    hour = centred_distribution([100], 0.3)["hours"][0]
    assert hour["p50_kwh"] == 100
    assert hour["expected_kwh"] == pytest.approx(100)
    assert sum(s["probability"] for s in hour["scenarios"]) == pytest.approx(1)
    variance = sum((s["generation_kwh"] - 100) ** 2 * s["probability"] for s in hour["scenarios"])
    assert variance == pytest.approx(30 ** 2)


def test_nonnegative_support_and_zero_forecast_do_not_invent_night_energy():
    hours = centred_distribution([0, 100], 1)["hours"]
    assert hours[0]["scenarios"] == [{"label": "중앙", "generation_kwh": 0.0, "probability": 1.0}]
    assert all(s["generation_kwh"] >= 0 for s in hours[1]["scenarios"])
    assert hours[1]["expected_kwh"] >= 100  # Censoring is disclosed, not silently re-centred.


def test_actual_comparison_keeps_missing_values_and_measures_interval_hits():
    distribution = centred_distribution([100, 100, 0], 0.1)
    result = compare_actuals([{"hour":"00:00", "actual_kwh":120},
        {"hour":"01:00", "actual_kwh":90}, {"hour":"02:00", "actual_kwh":None}], distribution)
    assert result["hours"] == 2
    assert result["mae_kwh"] == 15
    assert result["bias_kwh"] == 5
    assert result["rmse_kwh"] == pytest.approx(np.sqrt(250))
    assert result["interval_coverage_pct"] == 50
    assert result["rows"][2]["inside_interval"] is None


def test_prior_calibration_excludes_backfills_and_future_actual_revisions(factory):
    asof = datetime(2026, 1, 9, 23, 59, tzinfo=timezone.utc)
    with factory.begin() as session:
        for i, day in enumerate([date(2026,1,6), date(2026,1,7), date(2026,1,8), date(2026,1,9)]):
            first = datetime.combine(day, datetime.min.time(), timezone.utc) - timedelta(hours=9)
            created = first - timedelta(days=1) if i < 3 else asof  # Late backfill cannot calibrate.
            sha = str(i) * 64
            session.add(AutoForecastInput(sha256=sha, target_date=day, cutoff_at=created, payload={}))
            session.flush()
            session.add(AutoForecastRun(id=f"past-{i}", input_sha256=sha, model_id="test", model_sha256="m"*64,
                target_date=day, status="completed", created_at=created))
            session.flush()
            session.add(AutoForecastOutput(run_id=f"past-{i}", scope_id="plant", source="koen_solar",
                predictions=[{"target_start":(first+timedelta(hours=h)).isoformat(),"prediction_raw":100.0} for h in range(24)]))
            for h in range(24):
                at = first + timedelta(hours=h)
                session.add(Observation(source="koen_solar", scope_id="plant", kind="generation",
                    record_key=f"actual-{i}-{h}", observed_at=at, available_at=at+timedelta(hours=1),
                    values={"generation_raw":110 if i < 3 else 10000}))
                session.add(Observation(source="koen_solar", scope_id="plant", kind="generation",
                    record_key=f"future-{i}-{h}", observed_at=at, available_at=asof+timedelta(days=1),
                    values={"generation_raw":99999}))
        session.flush()
        saved = {"target_date":"2026-01-10", "cutoff_at":asof.isoformat(), "source":"koen_solar",
                 "model_id":"test", "model_sha256":"m"*64, "scope_id":"plant",
                 "series":[{"forecast_kwh":100}]*24}
        result = saved_distribution(session, saved)
        assert result["calibration"]["kind"] == "plant_prior_errors"
        assert result["calibration"]["sample_count"] == 72
        assert result["relative_sigma"] == pytest.approx(0.1)
