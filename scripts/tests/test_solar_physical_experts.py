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
