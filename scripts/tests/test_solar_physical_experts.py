import joblib
import numpy as np

from scripts.solar_physical_experts import PhysicalDirectExpert
from scripts.tests.test_solar_spatial_residual import sample


def test_direct_forecaster_uses_physics_without_old_predictions(tmp_path):
    frame, X, _, signal = sample(200)
    X["jma1_cloud_cover_low"], X["jma1_cloud_cover_high"] = 20., 30.
    X["gfs1_relative_humidity_2m"], X["gfs1_precipitation"] = 50., 0.
    X["clear_ghi"] += signal*200
    model = PhysicalDirectExpert(dict(name="new", topic="all", family="lightgbm",
        iterations=15, leaves=7, min_leaf=10), maximum_rows=0).fit(
            X, frame.generation_raw, frame.scope_id, frame.target_start)
    assert model.fitted_rows == model.training_rows == len(X)
    assert not any(c.startswith("expert_") for c in model.columns)
    assert any(c.startswith("eng_") for c in model.columns)
    before = model.predict(X, frame.scope_id)
    chosen = np.arange(0, len(X), 5)
    np.testing.assert_allclose(before[chosen], model.predict(X.iloc[chosen], frame.scope_id.iloc[chosen]))
    path = tmp_path/"new.joblib"
    joblib.dump(model, path)
    np.testing.assert_allclose(before, joblib.load(path).predict(X, frame.scope_id))
    assert np.isfinite(before).all() and (before >= 0).all()


def test_balanced_thermal_model_retains_radiation_and_old_generation_state():
    from scripts.solar_balanced_physical import BalancedPhysicalDirectExpert
    frame, X, _, signal = sample(100)
    X["jma1_cloud_cover_low"], X["jma1_cloud_cover_high"] = 20., 30.
    X["gfs1_relative_humidity_2m"], X["gfs1_precipitation"] = 50., 0.
    X["gfs1_shortwave_radiation"] = 400+signal*100
    X["solar_azimuth_sin"], X["solar_azimuth_cos"] = signal, signal*.3
    for name in ["same_hour_median_shape", "recent_mean_ratio", "recent_scale_ratio",
                 "coverage7", "coverage30", "last_observation_age_days"]:
        X["state_history_"+name] = signal*.1+.5
    X["history_raw_p99"] = 20.
    expert = BalancedPhysicalDirectExpert(dict(topic="thermal", family="lightgbm", iterations=10,
        leaves=7, min_leaf=10), maximum_rows=0).fit(X, frame.generation_raw, frame.scope_id, frame.target_start)
    assert "baseline_thermal_gfs1_shortwave_radiation" in expert.columns
    assert "baseline_thermal_state_history_same_hour_median_shape" in expert.columns
    assert not any(column.startswith("expert_") for column in expert.columns)
