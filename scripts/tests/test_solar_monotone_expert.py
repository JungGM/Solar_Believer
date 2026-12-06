import joblib
import numpy as np
import pandas as pd

from scripts.solar_monotone_expert import MonotonePhysicsExpert,thermal_radiation_derivative
from scripts.tests.test_solar_v11_features import inputs


def data():
    X=pd.concat([inputs()]*120,ignore_index=True)
    X['gfs1_shortwave_radiation']=np.linspace(0.,1600.,len(X))
    X['gfs2_shortwave_radiation']=X.gfs1_shortwave_radiation
    X['history_raw_p99']=100.
    y=np.maximum(.06*X.gfs1_shortwave_radiation.to_numpy()+10*np.sin(np.arange(len(X))*.8),0.)
    y[X.solar_elevation<0]=0.
    return X,y,np.repeat('A',len(X)),pd.date_range('2024-01-01',periods=len(X),freq='h')


def test_thermal_irradiance_derivative_matches_numeric_and_is_positive_on_bounds():
    g,t,w=np.meshgrid(np.linspace(0,2000,9),np.linspace(-80,65,7),np.linspace(0,120,5))
    def physical(z):return z*(1-.004*(t+z/(25+6.84*w)-25))
    numeric=(physical(g+.001)-physical(g-.001))/.002
    exact=thermal_radiation_derivative(g,t,w)
    np.testing.assert_allclose(numeric,exact,atol=1e-8)
    assert exact.min()>=.2-1e-12


def test_monotone_prediction_response_and_saved_batch_invariance(tmp_path):
    X,y,plants,times=data()
    model=MonotonePhysicsExpert(dict(monotone=True,iterations=40,leaves=15,min_leaf=8),maximum_rows=0).fit(X,y,plants,times)
    assert model.fitted_rows==model.training_rows==len(X)
    query=pd.concat([X.iloc[[0]]]*101,ignore_index=True)
    query['gfs1_shortwave_radiation']=np.linspace(0.,1800.,len(query))
    query['gfs2_shortwave_radiation']=query.gfs1_shortwave_radiation
    prediction=model.predict(query,np.repeat('A',len(query)))
    assert (np.diff(prediction)>=-1e-6).all()
    take=[70,10,30]
    np.testing.assert_array_equal(prediction[take],model.predict(query.iloc[take],['A']*len(take)))
    query['generation_raw']=99999.
    np.testing.assert_array_equal(prediction,model.predict(query,['A']*len(query)))
    path=tmp_path/'physics.joblib';joblib.dump(model,path)
    np.testing.assert_array_equal(prediction,joblib.load(path).predict(query,['A']*len(query)))
    assert model.model.get_params()['objective']=='huber'
    assert model.radiation_columns


def test_unconstrained_control_uses_same_surrogate_and_feature_contract():
    X,y,plants,times=data()
    models=[MonotonePhysicsExpert(dict(monotone=flag,iterations=10,leaves=7,min_leaf=8),maximum_rows=0).fit(X,y,plants,times)
        for flag in (False,True)]
    assert models[0].columns==models[1].columns
    assert models[0].model.get_params()['objective']==models[1].model.get_params()['objective']=='huber'
    for m in models:
        night=X.iloc[[0]].copy();night['solar_elevation']=-10.
        assert m.predict(night,['A'])[0]==0.


def test_asymmetric_forecast_leads_cannot_introduce_a_decreasing_constraint():
    X,y,plants,times=data()
    X['gfs2_direct_normal_irradiance']=X.gfs1_direct_normal_irradiance*1.5
    X['gfs2_diffuse_radiation']=X.gfs1_diffuse_radiation*1.3
    X['gfs2_shortwave_radiation']=X.gfs1_shortwave_radiation*1.1
    model=MonotonePhysicsExpert(dict(monotone=True,iterations=20,leaves=7,min_leaf=8),maximum_rows=0).fit(X,y,plants,times)
    after=X.copy()
    for c in after:
        if c.startswith(('gfs1_','gfs2_')) and c.endswith(('shortwave_radiation','direct_normal_irradiance','diffuse_radiation')):
            after[c]=after[c]*1.05
    assert 'v11_poa_lead_disagreement' not in model.columns
    positions=[model.columns.index(c) for c in model.radiation_columns]
    delta=model.matrix(after,plants)[:,positions]-model.matrix(X,plants)[:,positions]
    assert (delta[np.isfinite(delta)]>=-1e-6).all()
    assert (model.predict(after,plants)-model.predict(X,plants)>=-1e-6).all()
