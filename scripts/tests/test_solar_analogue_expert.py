import joblib
import numpy as np
import pandas as pd

from scripts.solar_analogue_expert import WeatherAnalogueExpert


def inputs(n=80):
    return pd.DataFrame(dict(solar_elevation=np.tile([20.,40.],n//2),
        solar_azimuth_sin=.5,solar_azimuth_cos=-.5,clear_ghi=600.,
        history_raw_p99=100.,state_history_zero_fraction7=0.,
        gfs1_cloud_cover=np.tile([20.,80.],n//2),jma1_cloud_cover=40.,
        gfs1_shortwave_radiation=500.),index=np.arange(n)[::-1])


def test_analogue_full_fit_serialization_and_batch_invariance(tmp_path):
    X=inputs();y=np.tile([50.,20.],40);plants=np.repeat('A',len(X))
    times=pd.date_range('2024-01-01',periods=len(X),freq='h',tz='Asia/Seoul')
    expert=WeatherAnalogueExpert(dict(neighbors=1),maximum_rows=0).fit(X,y,plants,times)
    assert expert.training_rows==expert.fitted_rows==len(X)
    baseline=expert.predict(X,plants)
    np.testing.assert_allclose(baseline,y)
    take=[7,2,15]
    np.testing.assert_array_equal(baseline[take],expert.predict(X.iloc[take],plants[take]))
    path=tmp_path/'analogue.joblib';joblib.dump(expert,path)
    np.testing.assert_array_equal(baseline,joblib.load(path).predict(X,plants))
    changed=X.copy();changed['generation_raw']=999999.
    np.testing.assert_array_equal(baseline,expert.predict(changed,plants))
    changed['history_raw_p99']=200.
    np.testing.assert_allclose(expert.predict(changed,plants),2*baseline)


def test_weighted_median_mean_and_night_handling():
    X=pd.concat([inputs(2).iloc[[0]]]*4,ignore_index=True)
    y=np.array([10.,10.,10.,1000.]);plants=np.repeat('A',4)
    times=pd.date_range('2024-01-01',periods=4,freq='h',tz='Asia/Seoul')
    median=WeatherAnalogueExpert(dict(neighbors=4,half_life=1e9),maximum_rows=0).fit(X,y,plants,times)
    mean=WeatherAnalogueExpert(dict(neighbors=4,aggregation='mean',half_life=1e9),maximum_rows=0).fit(X,y,plants,times)
    np.testing.assert_allclose(median.predict(X,plants),10.)
    np.testing.assert_allclose(mean.predict(X,plants),257.5,rtol=1e-6)
    query=X.iloc[[0]].copy();query['solar_elevation']=-10.
    assert median.predict(query,['A'])[0]==0.
    assert median.predict(X.iloc[[0]],['new'])[0]==0.


def test_missing_forecast_masks_are_not_real_zero_or_future_imputation():
    X=inputs();X['gfs2_shortwave_radiation']=np.nan
    expert=WeatherAnalogueExpert(dict(neighbors=3),maximum_rows=0).fit(
        X,np.full(len(X),20.),np.repeat('A',len(X)),pd.date_range('2024-01-01',periods=len(X),freq='h'))
    before=expert.medians.copy()
    missing,names=expert.features(X.iloc[[0]])
    real_zero=X.iloc[[0]].copy();real_zero['gfs2_shortwave_radiation']=0.
    actual,_=expert.features(real_zero)
    pos=names.index('gfs2_clearness')
    assert np.isnan(missing[0,pos]) and actual[0,pos]==0.
    assert expert._complete(missing)[0,len(names)+pos]==.5
    assert expert._complete(actual)[0,len(names)+pos]==0.
    expert.predict(real_zero,['A'])
    np.testing.assert_array_equal(expert.medians,before)
