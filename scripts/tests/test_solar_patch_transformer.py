import joblib
import numpy as np
import pandas as pd
import torch

from scripts.solar_patch_transformer import CONTEXT_COLUMNS, ForecastBank, PatchSolarExpert, power_context
from scripts.tests.test_solar_spatial_residual import sample


def test_hourly_context_preserves_missing_hours_and_ignores_future():
    times=pd.date_range("2025-01-01",periods=30,freq="h",tz="UTC")
    weather=pd.DataFrame(dict(location_id="L",target_end=times))
    for column in CONTEXT_COLUMNS:
        weather[column]=np.arange(30,dtype=float)
    weather=weather.drop(index=10)
    bank=ForecastBank(weather)
    hour=times.astype("int64")//3600000000000
    result=bank.gather(["L"],[hour[25]])
    assert result[0,0,0]==2
    assert result[0,-1,0]==25
    assert np.isnan(result[0,8]).all()
    weather.loc[weather.target_end>times[25],CONTEXT_COLUMNS]=99999
    np.testing.assert_allclose(result,ForecastBank(weather).gather(["L"],[hour[25]]),equal_nan=True)
    assert np.isnan(bank.gather(["unknown"],[hour[25]])).all()


def test_power_context_96h_cutoff_and_recorded_availability():
    times=pd.date_range("2025-01-01",periods=150,freq="h",tz="UTC")
    history=pd.DataFrame(dict(scope_id="P",target_start=times,generation_raw=np.arange(150,dtype=float)))
    frame=pd.DataFrame(dict(scope_id=["P"],target_start=[times[140]]))
    context=power_context(frame,history)
    assert context.patch_power_lag96.iloc[0]==44
    assert context.patch_power_lag119.iloc[0]==21
    history.loc[history.target_start>times[44],"generation_raw"]=99999
    pd.testing.assert_frame_equal(context,power_context(frame,history))
    history["available_at"]=history.target_start+pd.Timedelta(hours=1)
    history.loc[44,"available_at"]=times[44]+pd.Timedelta(hours=49)
    assert np.isnan(power_context(frame,history).patch_power_lag96.iloc[0])


def test_patch_serialization_and_batch_independence(tmp_path):
    torch.set_num_threads(1)
    frame,X,_,_=sample(50)
    for key in ["jma1_cloud_cover_low","jma1_cloud_cover_high","gfs1_relative_humidity_2m","gfs1_precipitation"]:
        X[key]=.1
    X["context_location"]="L"
    X["context_hour"]=frame.target_start.astype("int64")//3600000000000
    for lag in range(96,120):
        X[f"patch_power_lag{lag}"]=10.
    weather=pd.DataFrame(dict(location_id="L",target_end=frame.target_start.unique()))
    for column in CONTEXT_COLUMNS:
        weather[column]=1.
    bank=ForecastBank(weather)
    expert=PatchSolarExpert(dict(name="test",width=16,heads=4,layers=2,patch=4),bank).prepare(
        X,frame.generation_raw,frame.scope_id,frame.target_start,np.arange(len(frame)))
    assert not any(c.startswith(("context_","patch_power_")) for c in expert.columns)
    seq,static,ids,_=expert.arrays(X,frame.scope_id)
    assert seq.shape==(len(frame),24,26)
    model=expert.network()
    model(torch.from_numpy(seq),torch.from_numpy(static),torch.from_numpy(ids)).sum().backward()
    assert model.blocks[0].qkv.weight.grad.abs().sum()>0
    expert.store_network(model)
    full=expert.predict(X,frame.scope_id)
    chosen=np.arange(0,len(frame),7)
    np.testing.assert_allclose(full[chosen],expert.predict(X.iloc[chosen],frame.scope_id.iloc[chosen]),rtol=1e-5,atol=1e-6)
    path=tmp_path/"patch.joblib"
    joblib.dump(expert,path)
    np.testing.assert_allclose(full,joblib.load(path).predict(X,frame.scope_id),rtol=1e-6)
