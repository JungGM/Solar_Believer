import joblib
import numpy as np
import pandas as pd

from scripts.solar_spatial_residual import SpatialResidualExpert, spatial_error_groups


def sample(n=800):
    times = pd.date_range("2024-01-01", periods=n, freq="h", tz="UTC")
    plants = np.tile(["a", "b"], n)
    signal = np.repeat(np.sin(np.arange(n)/15), 2)
    frame = pd.DataFrame(dict(scope_id=plants, target_start=np.repeat(times, 2),
        latitude=np.tile([35., 35.01], n), longitude=np.tile([127., 127.01], n),
        generation_raw=np.maximum(20+signal*10, 0)))
    X = pd.DataFrame(dict(latitude=frame.latitude, longitude=frame.longitude,
        clear_ghi=np.full(len(frame), 700.), solar_elevation=np.full(len(frame), 30.)))
    for lead in (1, 2):
        for var, value in dict(shortwave_radiation=400., diffuse_radiation=100., direct_radiation=300.,
            temperature_2m=20., wind_speed_10m=2., snow_depth=0., cloud_cover=30.).items():
            X[f"gfs{lead}_{var}"] = value
        X[f"jma{lead}_cloud_cover"] = 40.
    X["gfs1_shortwave_radiation"] = np.nan  # Genuine missing forecast.
    X["state_history_zero_fraction7"] = 0.
    P = np.column_stack([np.full(len(frame), 20.), np.full(len(frame), 19.)])
    return frame, X, P, signal


def test_regions_require_both_geography_and_error_similarity():
    n = 24*65
    frame, _, _, signal = sample(n)
    mapping, audit = spatial_error_groups(frame, signal)
    assert mapping["a"] == mapping["b"]
    assert audit[0]["minimum_common_days"] >= 60
    opposite = signal.copy()
    opposite[frame.scope_id == "b"] *= -1
    separated, _ = spatial_error_groups(frame, opposite)
    assert separated["a"] != separated["b"]
    frame.loc[frame.scope_id == "b", "latitude"] = 40.
    distant, _ = spatial_error_groups(frame, signal)
    assert distant["a"] != distant["b"]


def test_missing_overlap_does_not_create_a_region():
    frame, _, _, signal = sample(24*10)
    mapping, _ = spatial_error_groups(frame, signal, minimum_days=30)
    assert mapping["a"] != mapping["b"]


def test_new_local_day_boundary_keeps_legacy_utc_default_and_separates_korean_days():
    times=pd.to_datetime(['2025-01-01T14:00:00Z']*2+['2025-01-01T16:00:00Z']*2)
    frame=pd.DataFrame(dict(scope_id=['a','b','a','b'],target_start=times,
        latitude=[35.,35.01]*2,longitude=[127.,127.01]*2))
    error=np.array([1.,2.,2.,4.])
    legacy,_=spatial_error_groups(frame,error,minimum_days=2)
    utc,_=spatial_error_groups(frame,error,minimum_days=2,day_timezone='UTC')
    local,audit=spatial_error_groups(frame,error,minimum_days=2,day_timezone='Asia/Seoul')
    assert legacy==utc
    assert legacy['a']!=legacy['b']
    assert local['a']==local['b']
    assert audit[0]['minimum_common_days']==2
    assert audit[0]['day_timezone']=='Asia/Seoul'


def test_residual_predict_has_no_truth_dependency_and_is_batch_invariant(tmp_path):
    frame, X, P, _ = sample()
    model = SpatialResidualExpert(dict(name="test", sharing="local", family="lightgbm",
        topic="all", leaves=7, iterations=15, min_leaf=20)).fit(X, P, frame)
    prediction = model.predict(X, P, frame.scope_id)
    subset = np.arange(0, len(frame), 7)
    np.testing.assert_allclose(model.predict(X.iloc[subset], P[subset], frame.scope_id.iloc[subset]),
        prediction[subset], rtol=1e-6, atol=1e-6)
    assert "gfs1_shortwave_radiation" not in model.columns  # Entire training column absent.
    assert "state_history_zero_fraction7" in model.columns  # Recorded zero stays distinct.
    path = tmp_path/"model.joblib"
    joblib.dump(model, path)
    np.testing.assert_allclose(joblib.load(path).predict(X, P, frame.scope_id), prediction)
    assert np.isfinite(prediction).all()
