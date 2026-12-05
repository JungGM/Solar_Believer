import joblib
import numpy as np
import pandas as pd
import pytest

from scripts.solar_v11_experts import Ver11PhysicsExpert
from scripts.tests.test_solar_spatial_residual import sample


def expert_data():
    frame, X, _, signal = sample(100)
    X["solar_azimuth_sin"], X["solar_azimuth_cos"] = signal, np.sqrt(1-signal**2)
    for lead in (1, 2):
        X[f"gfs{lead}_direct_normal_irradiance"] = 500.
        for source in ("jma", "gfs"):
            for layer in ("low", "mid", "high"):
                X[f"{source}{lead}_cloud_cover_{layer}"] = 30.
    X["gfs1_relative_humidity_2m"], X["gfs1_precipitation"] = 50., 0.
    X["history_raw_p99"] = np.where(frame.scope_id == "a", 25., 40.)
    X["revision_temperature_2m"]=signal
    X["revision_gfs_temperature_2m"]=signal*.5
    for plant in ("a", "b"):
        X[f"plant_{plant}"] = (frame.scope_id == plant).astype("float32")
    return frame,X


def test_adaptive_specialist_uses_only_supplied_past_scale_and_serializes(tmp_path):
    frame,X=expert_data()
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


@pytest.mark.parametrize("regime,excluded",[("jma_only","gfs"),("gfs_only","jma")])
def test_source_specific_expert_cannot_use_masked_provider(regime,excluded):
    frame,X=expert_data()
    model=Ver11PhysicsExpert(dict(name="source_ablation",family="lightgbm",topic="all",
        engineering_theme="all",input_regime=regime,response="adaptive",iterations=5,
        leaves=3,min_leaf=10),threads=1,maximum_rows=0).fit(
            X,frame.generation_raw,frame.scope_id,frame.target_start)
    assert not any(excluded in name or name.startswith("nwp_") for name in model.columns)
    if regime=="gfs_only":
        assert "revision_temperature_2m" not in model.columns
        assert "revision_gfs_temperature_2m" in model.columns
    before=model.predict(X,frame.scope_id)
    changed=X.copy()
    for name in changed:
        if excluded in name or name.startswith("nwp_"):
            changed[name]=1e10
    if regime=="gfs_only":
        changed["revision_temperature_2m"]=1e10
    np.testing.assert_array_equal(before,model.predict(changed,frame.scope_id))


def test_daylight_preconditioning_and_weekday_expert_retain_all_labels():
    frame,X=expert_data()
    local=pd.to_datetime(frame.target_start,utc=True).dt.tz_convert("Asia/Seoul")
    X["year"]=local.dt.year
    X["year_day_sin"]=np.sin(2*np.pi*local.dt.dayofyear/365.2425)
    X["year_day_cos"]=np.cos(2*np.pi*local.dt.dayofyear/365.2425)
    night=np.arange(0,len(X),6)
    X.loc[night,"solar_elevation"]=-10.
    frame.loc[night,"generation_raw"]=0.
    before=frame.generation_raw.copy()
    model=Ver11PhysicsExpert(dict(name="주간요일_대조군",family="lightgbm",topic="all",engineering_theme="all",
        response="raw",daylight_loss=True,calendar_features=True,leaves=7,iterations=10,min_leaf=10),
        threads=1,maximum_rows=0).fit(X,frame.generation_raw,frame.scope_id,frame.target_start)
    assert model.fitted_rows==len(frame)
    pd.testing.assert_series_equal(before,frame.generation_raw)
    factor=model.factor(X)
    np.testing.assert_array_equal(factor[night],np.full(len(night),1e-4))
    assert any(c.startswith("calendar_weekday_") for c in model.columns)
    prediction=model.predict(X,frame.scope_id)
    assert np.isfinite(prediction).all()
    np.testing.assert_array_equal(prediction[night],np.zeros(len(night)))
