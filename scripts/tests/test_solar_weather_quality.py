from types import SimpleNamespace

import numpy as np
import pandas as pd

from scripts.solar_weather_quality import clean_weather_frame,clean_values,POLICY
from scripts.solar_regional_forecasts import FrozenRegionalForecasts


def test_weather_mild_overshoot_severe_missing_and_zero_are_distinct_and_original_is_immutable():
    X=pd.DataFrame(dict(gfs1_cloud_cover=[-1.,101.,150.,np.nan,0.],
        jma1_precipitation=[-.1,0.,-1.,np.nan,3.],nwp_mean_cloud=[10.,20.,30.,40.,50.],
        revision_temperature_2m=[1,2,3,4,5],revision_gfs_temperature_2m=[1,2,3,4,5],
        history_raw_p99=[100.]*5))
    original=X.copy(deep=True);clean=clean_weather_frame(X)
    np.testing.assert_allclose(clean.gfs1_cloud_cover,[0.,100.,np.nan,np.nan,0.],equal_nan=True)
    np.testing.assert_allclose(clean.jma1_precipitation,[0.,0.,np.nan,np.nan,3.],equal_nan=True)
    np.testing.assert_array_equal(clean.forecast_qc_gfs1_cloud_cover_clipped,[1,1,0,0,0])
    np.testing.assert_array_equal(clean.forecast_qc_gfs1_cloud_cover_invalid,[0,0,1,0,0])
    np.testing.assert_allclose(clean.nwp_mean_cloud,[np.nan,np.nan,np.nan,40.,50.],equal_nan=True)
    np.testing.assert_allclose(clean.revision_temperature_2m,[np.nan,2.,np.nan,4.,5.],equal_nan=True)
    np.testing.assert_allclose(clean.revision_gfs_temperature_2m,[np.nan,np.nan,np.nan,4.,5.],equal_nan=True)
    pd.testing.assert_frame_equal(X,original)
    pd.testing.assert_frame_equal(clean_weather_frame(clean),clean)
    pd.testing.assert_frame_equal(clean_weather_frame(X.iloc[[4,0]]),clean.iloc[[4,0]])


def test_integer_input_and_nonfinite_forecasts_do_not_create_false_observed_zero():
    result,clipped,invalid=clean_values(np.array([-1,101,9999]),'cloud_cover')
    np.testing.assert_allclose(result,[0.,100.,np.nan],equal_nan=True)
    result,clipped,invalid=clean_values(np.array([0.,np.inf,np.nan]),'temperature_2m')
    np.testing.assert_allclose(result,[0.,np.nan,np.nan],equal_nan=True)
    np.testing.assert_array_equal(invalid,[False,True,False])


def test_new_forecast_context_quality_is_opt_in_and_applies_to_runtime_refresh(monkeypatch):
    from scripts.solar_patch_transformer import CONTEXT_COLUMNS
    import scripts.solar_feedback_model as feedback
    original=FrozenRegionalForecasts.__new__(FrozenRegionalForecasts)
    original.channels=['gfs1_cloud_cover','gfs2_shortwave_radiation']
    original.values=np.array([[[-1.,-.1],[101.,9999.]]],dtype='float32')
    original.first_hour=0;original.locations={'L':0}
    before=original.values.copy();clean=original.with_weather_quality()
    np.testing.assert_array_equal(original.values,before)
    np.testing.assert_allclose(clean.values,[[[0.,0.],[100.,np.nan]]],equal_nan=True)
    assert clean.weather_quality_policy==POLICY
    assert clean.with_weather_quality() is clean
    frame=pd.DataFrame(dict(target_end=pd.to_datetime(['2026-11-01T00:00:00Z'])))
    values=np.zeros((1,24,len(CONTEXT_COLUMNS)),dtype='float32')
    values[:,:,CONTEXT_COLUMNS.index('gfs1_cloud_cover')]=101.
    values[:,:,CONTEXT_COLUMNS.index('gfs2_shortwave_radiation')]=-.1
    hour=int(np.datetime64('2026-11-01T00','h').astype('int64'))
    monkeypatch.setattr(feedback,'bank_for_frame',lambda bank,frame:SimpleNamespace(
        first_hour=hour-23,locations={'L':0},values=values))
    refreshed=clean.for_frame(frame)
    np.testing.assert_allclose(refreshed.values[:,:,0],100.)
    np.testing.assert_allclose(refreshed.values[:,:,1],0.)
    np.testing.assert_array_equal(clean.values,[[[0.,0.],[100.,np.nan]]])
    raw=original.for_frame(frame)
    np.testing.assert_allclose(raw.values[:,:,0],101.)
