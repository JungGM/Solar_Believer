from types import SimpleNamespace

import joblib
import numpy as np
import pandas as pd
import pytest

from scripts.solar_dataset import WEATHER, features
from scripts.solar_multinwp_data import forecast_context, multi_features
from scripts.solar_multinwp_models import MultiExpert, MultiStack, MultiHistoryModel, MULTI_SPECS
from scripts.train_solar_full_history import FullRun
from scripts.train_solar_multinwp import MultiRun


@pytest.fixture(autouse=True)
def isolated_collector_database():
    yield


def sample_forecasts():
    dates = pd.date_range("2024-06-01", periods=192, freq="h", tz="Asia/Seoul")
    frame = pd.DataFrame(dict(target_start=dates.repeat(2), scope_id=["a", "b"]*192,
        location_id=["la", "lb"]*192, latitude=[35., 36.]*192, longitude=[127., 128.]*192))
    for lead in (1, 2):
        for variable in WEATHER:
            value = {"temperature_2m": 25., "relative_humidity_2m": 60., "cloud_cover": 40.}.get(variable, 0.)
            if "radiation" in variable or "irradiance" in variable:
                value = np.nan
            frame[f"jma{lead}_{variable}"] = value
    clear = features(frame).clear_ghi
    for lead in (1, 2):
        for variable in WEATHER:
            value = frame[f"jma{lead}_{variable}"]
            if "radiation" in variable or "irradiance" in variable:
                value = .8*clear
            frame[f"gfs{lead}_{variable}"] = value
        frame[f"gfs{lead}_diffuse_radiation"] = .16*clear
        frame[f"gfs{lead}_direct_radiation"] = .64*clear
        for lag in (1, 3):
            for variable in ("shortwave_radiation", "cloud_cover", "temperature_2m"):
                frame[f"gfs{lead}_past{lag}h_{variable}"] = frame[f"gfs{lead}_{variable}"]
    return frame


def test_forecast_context_never_uses_later_valid_times_or_crosses_gaps():
    times = pd.date_range("2024-01-01", periods=5, freq="h", tz="UTC")
    frame = pd.DataFrame(dict(location_id="site", target_end=times, reference_at=times-pd.Timedelta(days=1),
        gfs1_shortwave_radiation=[10., 20., 30., 40., 999.], gfs1_cloud_cover=40., gfs1_temperature_2m=25.))
    out = forecast_context(frame, 1)
    assert out.gfs1_past1h_shortwave_radiation.tolist()[1:] == [10., 20., 30., 40.]
    assert out.gfs1_past3h_shortwave_radiation.tolist()[3:] == [10., 20.]
    gap = forecast_context(frame.iloc[[0, 2, 4]], 1)
    assert gap.gfs1_past1h_shortwave_radiation.isna().all()
    frame.loc[0, "reference_at"] = times[0]
    with pytest.raises(ValueError, match="fixed-lead"):
        forecast_context(frame, 1)


def test_gfs_features_are_target_free_and_do_not_depend_on_batch_membership():
    frame = sample_forecasts()
    X = multi_features(frame)
    mask = X.clear_ghi > 20
    assert np.allclose(X.gfs1_diffuse_fraction[mask], .2)
    subset = frame.iloc[np.arange(23, len(frame), 17)].copy()
    subset["generation_raw"] = 1e12
    smaller = multi_features(subset).reindex(columns=X.columns, fill_value=0)
    pd.testing.assert_frame_equal(X.loc[subset.index], smaller)


def test_gfs_physical_residual_does_not_switch_to_untrained_radiation():
    frame = sample_forecasts()
    future = multi_features(frame)
    missing = frame.copy()
    for column in missing:
        if column.startswith("gfs") and ("radiation" in column or "irradiance" in column):
            missing[column] = np.nan
    X = multi_features(missing)
    y = X.clear_ghi.to_numpy()*.1
    spec = dict(family="ridge", topic="multi_physics", residual=True)
    model = MultiExpert(spec, dict(alpha=1., half_life=365), 2).fit(X, y, frame.scope_id, frame.target_start)
    assert not model.gfs_physical_available
    assert np.allclose(model.physical(future), future.jma1_cloud_clear_proxy/1000)


def test_ver3_round_trip_keeps_jma_controls_and_uses_gfs_inputs(tmp_path):
    frame = sample_forecasts()
    X = multi_features(frame)
    y = X.gfs1_shortwave_radiation.to_numpy()*np.where(frame.scope_id.to_numpy() == "a", .1, 1.)
    run = MultiRun(SimpleNamespace(output=str(tmp_path), threads=2))
    run.jma_columns = list(features(frame).columns)
    run.X, run.y, run.plants, run.times = X, y, frame.scope_id.to_numpy(), frame.target_start
    params = dict(alpha=1., half_life=365)
    old = run.fit(dict(name="JMA", nwp_mode="jma", family="ridge", topic="physics"),
                  params, np.arange(len(frame)), maximum=10000)
    new = MultiExpert(dict(name="GFS", family="ridge", topic="multi_physics"), params, 2)
    new.fit(X, y, frame.scope_id, frame.target_start)
    assert not any(c.startswith("gfs") for c in old.columns)
    assert "gfs1_shortwave_radiation" in new.columns
    P = np.column_stack([old.predict(X, run.plants), new.predict(X, run.plants)])
    stack = MultiStack(["JMA", "GFS"], correction=True, threads=2).fit(P, X, y, run.plants)
    model = MultiHistoryModel("Ver3_test_only", {"JMA": old, "GFS": new}, stack, list(X.columns), [])
    path = tmp_path / "test_only.joblib"
    joblib.dump(model, path)
    restored = joblib.load(path)
    all_values, _ = restored.predict(frame)
    indices = np.arange(23, len(frame), 17)
    values, weights = restored.predict(frame.iloc[indices])
    assert np.allclose(values.prediction_raw, all_values.prediction_raw.iloc[indices])
    assert np.allclose(weights.sum(axis=1), 1)
    assert FullRun.variants == (("Ver2_1", False), ("Ver2_2", True))
    assert MultiRun.variants == (("Ver3_1", False), ("Ver3_2", True))
    assert len(FullRun.specs) == 12 and len(MULTI_SPECS) == 24


def test_regional_sharing_preserves_own_units_and_serialized_subset_predictions(tmp_path):
    from scripts.solar_transfer_models import RegionalExpert, bounded_regions
    frame = sample_forecasts()
    frame.latitude,frame.longitude = 35.,127.
    for c in frame:
        if c.startswith("gfs"):
            frame[c] = np.repeat(frame[c].to_numpy()[::2],2)
    X = multi_features(frame)
    y = X.clear_ghi.to_numpy()*np.where(frame.scope_id == "a",.1,1.)
    spec = dict(name="region",family="lightgbm",topic="multi_revision",loss="regression_l1",expert_kind="regional")
    params = dict(iterations=15,depth=3,leaves=7,min_leaf=5,learning_rate=.1,l2=1.,feature_fraction=1.,radius_km=50.)
    model = RegionalExpert(spec,params,2).fit(X,y,frame.scope_id,frame.target_start)
    assert len(model.group_models) == 1
    assert not any(c.startswith("plant_") for c in model.columns)
    all_values = model.predict(X,frame.scope_id)
    assert np.allclose(all_values[1::2],10*all_values[::2],rtol=1e-5,atol=1e-5)
    path = tmp_path/"regional.joblib"
    joblib.dump(model,path)
    subset = np.arange(9,len(X),19)
    assert np.allclose(joblib.load(path).predict(X.iloc[subset],frame.scope_id.iloc[subset]),all_values[subset])
    assert np.all(model.predict(X.iloc[:2],["unknown","unknown"]) == 0)
    sites = pd.DataFrame(dict(latitude=[35.,35.,35.],longitude=[127.,127.3,127.6]),index=["a","b","c"])
    groups = bounded_regions(sites,40)
    assert groups["a"] != groups["c"]  # No chain merging beyond the diameter cap.
    zero_frame = frame[frame.scope_id == "a"].copy()
    zero_frame.scope_id = "zero"
    augmented = pd.concat([frame,zero_frame],ignore_index=True)
    ax = multi_features(augmented)
    ay = np.r_[y,np.zeros(len(zero_frame))]
    with_zero = RegionalExpert(spec,params,2).fit(ax,ay,augmented.scope_id,augmented.target_start)
    daytime = ax.clear_ghi > 500
    positive = augmented.scope_id != "zero"
    predictions = with_zero.predict(ax,augmented.scope_id)
    assert predictions[daytime & positive].mean() > 10
    assert np.all(predictions[augmented.scope_id == "zero"] == 0)
    assert next(iter(with_zero.group_support.values()))["plants"] == 2


def test_gru_uses_forecast_context_and_survives_label_free_round_trip(tmp_path):
    from scripts.solar_weather_gru import WeatherGRUExpert
    frame = sample_forecasts()
    X = multi_features(frame)
    y = X.clear_ghi.to_numpy()*np.where(frame.scope_id == "a",.1,1.)
    model = WeatherGRUExpert(dict(name="gru",family="gru"),
        dict(width=8,epochs=2,alpha=.001,learning_rate=.003),2).fit(X,y,frame.scope_id,frame.target_start)
    seq, _ = model.arrays(X)
    assert seq.shape == (len(X),3,13)
    assert np.allclose(seq[0,:,12],[1,1/3,0])
    path=tmp_path/"gru.joblib"
    joblib.dump(model,path)
    indices=np.arange(17,len(X),23)
    assert np.allclose(joblib.load(path).predict(X.iloc[indices],frame.scope_id.iloc[indices]),
                       model.predict(X,frame.scope_id)[indices],rtol=1e-5,atol=1e-5)
