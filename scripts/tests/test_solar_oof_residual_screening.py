import numpy as np
import pandas as pd

from scripts.diagnose_solar_oof_residual import split_rows,disagreement_features


def test_residual_screening_never_fits_current_quarter_or_embargo_rows():
    start=pd.Timestamp('2025-07-01',tz='Asia/Seoul')
    times=pd.Series(pd.DatetimeIndex([
        start-pd.Timedelta(hours=97),start-pd.Timedelta(hours=96),
        start-pd.Timedelta(hours=1),start,start+pd.Timedelta(hours=1),
        start+pd.DateOffset(months=3)]))
    train,valid=split_rows(times,start,start+pd.DateOffset(months=3))
    np.testing.assert_array_equal(train,[0])
    np.testing.assert_array_equal(valid,[3,4])


def test_disagreement_inputs_are_scale_and_batch_invariant_with_true_zero():
    X=pd.DataFrame(dict(solar_elevation=[-10.,30.,40.]))
    P=np.array([[0.,0.,0.],[1.,2.,4.],[4.,5.,3.]])
    first=disagreement_features(X,P)
    scaled=disagreement_features(X,P*np.array([3.,1000.,.001])[:,None])
    pd.testing.assert_frame_equal(first,scaled)
    subset=disagreement_features(X.iloc[[2]],P[[2]])
    pd.testing.assert_frame_equal(first.iloc[[2]],subset)
    assert np.isfinite(first.to_numpy()).all()
    assert first.loc[0,'expert_disagreement_relative_std']==0.
    assert list(X)==['solar_elevation']
