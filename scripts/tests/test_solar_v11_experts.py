import joblib
import numpy as np

from scripts.solar_v11_experts import Ver11PhysicsExpert
from scripts.tests.test_solar_spatial_residual import sample


def test_adaptive_specialist_uses_only_supplied_past_scale_and_serializes(tmp_path):
    frame, X, _, signal = sample(100)
    X["solar_azimuth_sin"], X["solar_azimuth_cos"] = signal, np.sqrt(1-signal**2)
    for lead in (1, 2):
        X[f"gfs{lead}_direct_normal_irradiance"] = 500.
        for source in ("jma", "gfs"):
            for layer in ("low", "mid", "high"):
                X[f"{source}{lead}_cloud_cover_{layer}"] = 30.
    X["gfs1_relative_humidity_2m"], X["gfs1_precipitation"] = 50., 0.
    X["history_raw_p99"] = np.where(frame.scope_id == "a", 25., 40.)
    for plant in ("a", "b"):
        X[f"plant_{plant}"] = (frame.scope_id == plant).astype("float32")
    model = Ver11PhysicsExpert(dict(name="경사면일사_과거규모보정_LightGBM", family="lightgbm",
        topic="all", engineering_theme="orientation", response="adaptive", iterations=15,
        leaves=7, min_leaf=10), threads=1, maximum_rows=0).fit(
            X, frame.generation_raw, frame.scope_id, frame.target_start)
    prediction = model.predict(X, frame.scope_id)
    assert model.fitted_rows == len(frame)
    assert any("v11_poa_" in c for c in model.columns)
    selected = np.arange(0, len(frame), 11)
    np.testing.assert_allclose(prediction[selected], model.predict(X.iloc[selected], frame.scope_id.iloc[selected]))
    path = tmp_path/"expert.joblib"
    joblib.dump(model, path)
    np.testing.assert_allclose(prediction, joblib.load(path).predict(X, frame.scope_id))
    factor = model.factor(X)
    changed = X.copy()
    changed["history_raw_p99"] *= 1.1
    np.testing.assert_allclose(model.factor(changed), factor*1.1)
    assert (prediction >= 0).all() and np.isfinite(prediction).all()
