import numpy as np
import pandas as pd

from scripts.solar_context_ensemble import conditions, condition_keys, ContextErrorTables
from scripts.solar_specialist_selection import specialist_regimes


def inputs():
    return pd.DataFrame(dict(gfs1_cloud_cover=[20.,80.,np.nan,50.],
        jma1_cloud_cover=[40.,10.,50.,50.],solar_elevation=[40.,20.,0.,-10.],
        state_history_zero_fraction7=[0.,1.,np.nan,.7],
        gfs1_temperature_2m=[30.,999.,np.nan,20.],jma1_temperature_2m=[0.,5.,np.nan,0.],
        gfs1_wind_speed_10m=[0.,8.,np.nan,3.],gfs1_shortwave_radiation=[1000.,200.,np.nan,0.],
        solar_azimuth_sin=[.8,-.8,np.nan,0.],gfs2_cloud_cover=[60.,75.,np.nan,10.]),
        index=[9,3,7,1])


def test_new_regimes_use_valid_forecast_fallback_and_are_batch_invariant():
    X=inputs(); result=conditions(X)
    np.testing.assert_array_equal(result['temperature'],[2,0,3,1])
    np.testing.assert_array_equal(result['thermal'],[2,0,3,0])
    np.testing.assert_array_equal(result['wind'],[0,2,3,1])
    np.testing.assert_array_equal(result['aspect'],[2,0,3,1])
    np.testing.assert_array_equal(result['revision'],[2,0,3,2])
    for key,value in result.items():
        np.testing.assert_array_equal(value[[2,0]],conditions(X.iloc[[2,0]])[key])
    for mode in ContextErrorTables.MODES:
        keys=condition_keys(np.repeat('plant',4),X,mode)
        np.testing.assert_array_equal(keys[[2,0]],condition_keys(['plant','plant'],X.iloc[[2,0]],mode))


def test_old_conditions_unchanged_and_optional_inputs_can_be_absent():
    X=inputs().iloc[:,:4]; result=conditions(X)
    for key,expected in dict(cloud=[0,2,1,1],sun=[2,1,0,0],spread=[1,2,3,0],history=[0,1,2,0]).items():
        np.testing.assert_array_equal(result[key],expected)
    for key in ('temperature','thermal','wind','aspect','revision'):
        np.testing.assert_array_equal(result[key],np.repeat(3,4))


def test_physical_specialist_masks_exclude_night_and_unknown_weather():
    result=specialist_regimes(inputs())
    assert result['temperature_2'].tolist()==[True,False,False,False]
    assert result['thermal_2'].tolist()==[True,False,False,False]
    assert all(not mask[-1] for mask in result.values())
    assert not any(name.endswith('_3') for name in result if name.startswith(('temperature','thermal','wind','aspect','revision')))


def test_temperature_gate_learns_complementary_experts_with_unknown_plant_fallback():
    X=pd.concat([inputs().iloc[[0]]]*240,ignore_index=True)
    X['gfs1_temperature_2m']=np.repeat([5.,30.],120)
    X['gfs1_cloud_cover']=20.
    y=np.full(240,10.)
    P=np.column_stack([np.repeat([10.,14.],120),np.repeat([14.,10.],120)])
    plants=np.repeat('site',240)
    fitted=ContextErrorTables().fit(P,y,plants,X,np.arange(240))
    weights=fitted.weights(plants,X,'plant_cloud_temperature',1.)
    assert np.mean(np.abs((P*weights).sum(axis=1)-y))<.1
    np.testing.assert_allclose(weights.sum(axis=1),1.)
    assert (weights>=0).all()
    np.testing.assert_allclose(fitted.weights(['unseen'],X.iloc[[0]],'plant_cloud_temperature',1.)[0],fitted.global_weights)


def test_selected_mode_only_fit_preserves_weights_and_full_refinement():
    X=pd.concat([inputs().iloc[[0]]]*160,ignore_index=True)
    X['gfs1_temperature_2m']=np.repeat([5.,30.],80)
    plants=np.repeat('site',len(X));y=np.linspace(5.,15.,len(X))
    P=np.column_stack([y*.7,y*1.3]);rows=np.arange(len(y))
    for full in (False,True):
        all_modes=ContextErrorTables().fit(P,y,plants,X,rows,full=full)
        chosen=ContextErrorTables().fit(P,y,plants,X,rows,full=full,modes=('plant_cloud_temperature',))
        assert set(chosen.tables)=={'plant','plant_cloud_temperature'}
        np.testing.assert_array_equal(chosen.global_weights,all_modes.global_weights)
        np.testing.assert_array_equal(chosen.weights(plants,X,'plant_cloud_temperature',500.),
            all_modes.weights(plants,X,'plant_cloud_temperature',500.))
        global_only=ContextErrorTables().fit(P,y,plants,X,rows,full=full,modes=('global',))
        np.testing.assert_array_equal(global_only.weights(plants,X,'global',0.),all_modes.weights(plants,X,'global',0.))
