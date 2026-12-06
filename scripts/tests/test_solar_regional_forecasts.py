import joblib
import numpy as np
import pandas as pd
import pytest

from scripts.solar_patch_transformer import ForecastBank,CONTEXT_COLUMNS
from scripts.solar_regional_forecasts import FrozenRegionalForecasts,known_target_end_hours


def encoded(times):
    local=pd.DatetimeIndex(times).tz_convert("Asia/Seoul")
    return pd.DataFrame(dict(year=local.year,
        year_day_sin=np.sin(2*np.pi*local.dayofyear/365.2425).astype("float32"),
        year_day_cos=np.cos(2*np.pi*local.dayofyear/365.2425).astype("float32"),
        hour_sin=np.sin(2*np.pi*(local.hour+.5)/24).astype("float32"),
        hour_cos=np.cos(2*np.pi*(local.hour+.5)/24).astype("float32"),latitude=35.,longitude=127.))


def regional():
    hours=pd.date_range("2026-01-01 04:00",periods=3,freq="h",tz="UTC")
    blocks=[]
    for loc,value in (("A",10.),("B",30.),("C",50.)):
        block=pd.DataFrame(dict(location_id=loc,target_end=hours))
        for channel in CONTEXT_COLUMNS:
            block[channel]=[value,np.nan if loc=="B" else value,1e9]
        blocks.append(block)
    return FrozenRegionalForecasts(ForecastBank(pd.concat(blocks)),dict(A=(35.,127.),B=(35.,127.5),C=(35.,128.)))


def test_calendar_decodes_interval_end_across_year_and_leap_boundaries():
    local=pd.date_range("2022-01-01", "2026-12-31 23:00",freq="h",tz="Asia/Seoul")
    actual=known_target_end_hours(encoded(local))
    expected=(local.tz_convert("UTC")+pd.Timedelta(hours=1)).asi8//3600000000000
    np.testing.assert_array_equal(actual,expected)


def test_neighbors_use_same_hour_and_preserve_missing_forecasts_and_batch_invariance(tmp_path):
    context=regional()
    X=encoded(pd.date_range("2026-01-01 03:00",periods=2,freq="h",tz="UTC"))
    result=context.features(X,75.)
    assert result.regional_jma1_cloud_cover_mean.iloc[0]==30.
    assert result.regional_jma1_cloud_cover_minus_own.iloc[0]==20.
    assert result.regional_jma1_cloud_cover_valid_neighbors.iloc[0]==1.
    assert np.isnan(result.regional_jma1_cloud_cover_mean.iloc[1])
    assert result.regional_jma1_cloud_cover_valid_neighbors.iloc[1]==0.
    wider=context.features(X,150.)
    assert 30.<wider.regional_jma1_cloud_cover_mean.iloc[0]<50.
    assert wider.regional_jma1_cloud_cover_std.iloc[0]>0.
    assert wider.regional_jma1_cloud_cover_valid_neighbors.iloc[0]==2.
    # Later valid-hour forecasts and unrelated generation labels cannot enter.
    context.values[:,2,:]=-1e10
    X['generation_raw']=1e20
    pd.testing.assert_frame_equal(result,context.features(X,75.))
    chosen=[1,0,1]
    pd.testing.assert_frame_equal(result.iloc[chosen],context.features(X.iloc[chosen],75.))
    path=tmp_path/'context.joblib';joblib.dump(context,path)
    pd.testing.assert_frame_equal(result,joblib.load(path).features(X,75.))


def test_no_neighbors_no_time_coverage_and_source_ablation_are_explicit():
    context=regional()
    X=encoded(pd.DatetimeIndex(['2026-01-01 03:00'],tz='UTC'))
    empty=context.features(X,10.)
    assert empty.regional_neighbor_locations.iloc[0]==0.
    assert empty.regional_jma1_cloud_cover_valid_neighbors.iloc[0]==0.
    assert np.isnan(empty.regional_jma1_cloud_cover_mean.iloc[0])
    jma=context.features(X,75.,'jma_only')
    assert np.isnan(jma.regional_gfs1_shortwave_radiation_mean.iloc[0])
    assert jma.regional_gfs1_shortwave_radiation_valid_neighbors.iloc[0]==0.
    context.values[context.locations['B'],0,context.channels.index('gfs1_shortwave_radiation')]=0.
    zero=context.features(X,75.)
    assert zero.regional_gfs1_shortwave_radiation_mean.iloc[0]==0.
    assert zero.regional_gfs1_shortwave_radiation_valid_neighbors.iloc[0]==1.
    past=encoded(pd.DatetimeIndex(['2025-01-01 03:00'],tz='UTC'))
    absent=context.features(past,75.)
    assert absent.regional_jma1_cloud_cover_valid_neighbors.iloc[0]==0.
    assert np.isnan(absent.regional_jma1_cloud_cover_mean.iloc[0])
    X['latitude']=45.
    with pytest.raises(ValueError,match='does not match'):
        context.features(X,75.)
    X['latitude']=np.nan
    with pytest.raises(ValueError,match='Missing plant coordinates'):
        context.features(X,75.)


def test_regional_expert_fits_and_reloads_without_live_database(tmp_path):
    from scripts.tests.test_solar_v11_experts import expert_data
    from scripts.solar_v11_experts import Ver11PhysicsExpert
    frame,X=expert_data()
    known=encoded(frame.target_start)
    for column in known:
        X[column]=known[column].to_numpy()
    X['longitude']=np.where(frame.scope_id=='a',127.,127.5)
    times=pd.date_range(frame.target_start.min()+pd.Timedelta(hours=1),
        frame.target_start.max()+pd.Timedelta(hours=1),freq='h')
    blocks=[]
    for location,offset in [('A',10.),('B',30.)]:
        block=pd.DataFrame(dict(location_id=location,target_end=times))
        for column in CONTEXT_COLUMNS:
            block[column]=offset+np.sin(np.arange(len(times))/6)
        blocks.append(block)
    context=FrozenRegionalForecasts(ForecastBank(pd.concat(blocks)),dict(A=(35.,127.),B=(35.,127.5)))
    model=Ver11PhysicsExpert(dict(name='인접지역_예보공간차이',family='lightgbm',topic='all',
        engineering_theme='all',response='raw',regional_radius_km=75.,future48_context=True,iterations=8,leaves=3,min_leaf=5),
        threads=1,maximum_rows=0)
    model.regional_context=context
    model.fit(X,frame.generation_raw,frame.scope_id,frame.target_start)
    assert model.fitted_rows==len(X)
    assert any(c.startswith('regional_') for c in model.columns)
    assert any(c.startswith('known48_') for c in model.columns)
    expected=model.predict(X,frame.scope_id)
    path=tmp_path/'expert.joblib';joblib.dump(model,path)
    restored=joblib.load(path)
    chosen=[2,10,1,2]
    np.testing.assert_allclose(expected[chosen],restored.predict(X.iloc[chosen],frame.scope_id.iloc[chosen]))


def test_outside_snapshot_fetches_all_weather_locations_without_mutating_weights_or_frozen_values(monkeypatch):
    import scripts.solar_feedback_model as feedback
    context=regional()
    old_values=context.values.copy()
    current=pd.DataFrame(dict(location_id=['A'],target_end=pd.to_datetime(['2027-01-01 04:00'],utc=True)))
    observed=[]
    def fetch(bank,request):
        observed.append(request)
        assert set(request.location_id)=={'A','B','C'}
        grid=request.copy()
        for column in CONTEXT_COLUMNS:
            grid[column]=grid.location_id.map(dict(A=10.,B=80.,C=90.))
        return ForecastBank(grid)
    monkeypatch.setattr(feedback,'bank_for_frame',fetch)
    refreshed=context.for_frame(current)
    X=encoded(pd.DatetimeIndex(['2027-01-01 03:00'],tz='UTC'))
    assert refreshed.features(X,75.).regional_jma1_cloud_cover_mean.iloc[0]==80.
    assert refreshed is not context and len(observed)==1
    np.testing.assert_array_equal(old_values,context.values)
    assert refreshed.for_frame(current) is refreshed


def test_known48_context_excludes_future_24h_lead_data_and_preserves_zero_and_missing_values():
    context=regional()
    X=encoded(pd.date_range('2026-01-01 03:00',periods=2,freq='h',tz='UTC'))
    before=context.future48_features(X)
    assert before.known48_jma2_cloud_cover_plus1h_value.iloc[0]==10.
    assert np.isnan(before.known48_jma2_cloud_cover_plus24h_value.iloc[0])
    # Current-target forecasts with a 24h lead cannot borrow later references.
    for j,c in enumerate(context.channels):
        if c.startswith(('jma1_','gfs1_')):
            context.values[:,1:,j]=1e20
    pd.testing.assert_frame_equal(before,context.future48_features(X))
    context.values[context.locations['A'],1,context.channels.index('gfs2_shortwave_radiation')]=0.
    actual=context.future48_features(X)
    assert actual.known48_gfs2_shortwave_radiation_plus1h_value.iloc[0]==0.
    assert actual.known48_valid_forecast_values.iloc[0]==5.
    chosen=[1,0,1]
    pd.testing.assert_frame_equal(actual.iloc[chosen],context.future48_features(X.iloc[chosen]))
    jma=context.future48_features(X,regime='jma_only')
    assert np.isnan(jma.known48_gfs2_shortwave_radiation_plus1h_value.iloc[0])
    assert jma.known48_valid_forecast_values.iloc[0]==2.
    with pytest.raises(ValueError,match='reference constraint'):
        context.future48_features(X,offsets=(25,))


def test_known48_runtime_refresh_includes_current_and_plus24_hour_without_changing_frozen_context(monkeypatch):
    import scripts.solar_feedback_model as feedback
    context=regional();original=context.values.copy()
    current=pd.DataFrame(dict(location_id=['A'],target_end=pd.to_datetime(['2027-01-01 04:00'],utc=True)))
    def fetch(bank,request):
        assert request.target_end.min()==current.target_end.iloc[0]
        assert request.target_end.max()==current.target_end.iloc[0]+pd.Timedelta(hours=24)
        grid=request.copy()
        for c in CONTEXT_COLUMNS:
            grid[c]=80.
        return ForecastBank(grid)
    monkeypatch.setattr(feedback,'bank_for_frame',fetch)
    refreshed=context.for_frame(current,future_hours=24)
    X=encoded(pd.DatetimeIndex(['2027-01-01 03:00'],tz='UTC'))
    assert refreshed.future48_features(X).known48_jma2_cloud_cover_plus24h_value.iloc[0]==80.
    np.testing.assert_array_equal(original,context.values)
