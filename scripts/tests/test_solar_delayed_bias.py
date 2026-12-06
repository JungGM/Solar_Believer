import numpy as np
import pandas as pd
import pytest

from scripts.solar_delayed_bias import DelayedBiasBank


def test_interval_end_plus_96_hours_cutoff_excludes_current_and_future_labels():
    now=pd.Timestamp('2025-06-01',tz='Asia/Seoul')
    times=[now-pd.Timedelta(hours=h) for h in (98,97,96,0,-1)]
    plants=['A']*5;p=np.full(5,10.);y=np.array([20.,20.,999.,9999.,99999.])
    bank=DelayedBiasBank(plants,times,p,y)
    factor,count=bank.coefficients(['A'],[now],prior_hours=1.,bounds=(.1,4.))
    assert count[0]==2
    np.testing.assert_allclose(factor,[1+2/3])
    y[2:]=1e12
    updated=DelayedBiasBank(plants,times,p,y)
    np.testing.assert_array_equal(updated.coefficients(['A'],[now],prior_hours=1.,bounds=(.1,4.))[0],factor)


def test_scale_invariance_partial_batch_and_plant_isolation():
    times=pd.date_range('2025-01-01',periods=240,freq='h',tz='Asia/Seoul')
    plants=np.repeat(['A','B'],120);p=np.full(240,10.);y=np.where(plants=='A',20.,5.)
    query=pd.date_range('2025-02-01',periods=4,freq='h',tz='Asia/Seoul');qp=['A','B','A','new']
    a=DelayedBiasBank(plants,times,p,y);b=DelayedBiasBank(plants,times,p*1234,y*1234)
    result=a.coefficients(qp,query)[0]
    np.testing.assert_allclose(result,b.coefficients(qp,query)[0])
    np.testing.assert_array_equal(result[[2,0]],a.coefficients(['A','A'],query[[2,0]])[0])
    assert result[0]>1 and result[1]<1 and result[3]==1.


def test_empty_zero_and_duplicate_banks_are_handled_without_fake_actuals():
    time=pd.date_range('2025-01-01',periods=2,freq='h',tz='UTC')
    bank=DelayedBiasBank(['A','A'],time,[0.,0.],[0.,0.])
    pred,_=bank.correct(['A','new'],pd.date_range('2025-02-01',periods=2,freq='h',tz='UTC'),[0.,10.])
    np.testing.assert_array_equal(pred,[0.,10.])
    with pytest.raises(ValueError,match='Duplicate'):
        DelayedBiasBank(['A','A'],[time[0],time[0]],[1.,1.],[1.,1.])
