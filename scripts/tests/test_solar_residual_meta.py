from types import SimpleNamespace

import numpy as np
import pandas as pd

from scripts.solar_residual_meta import ensemble_replay,ResidualMetaFeedbackModel


def test_oof_replay_preserves_forward_outputs_and_causal_uniform_warmup():
    times=pd.Series(pd.to_datetime(['2025-01-01','2025-04-01','2026-01-01'],utc=True))
    X=pd.DataFrame(dict(history_raw_p99=[10.,10.,10.]))
    replay=ensemble_replay(np.array([[2.,6.],[99.,99.],[99.,99.]]),
        np.array([999.,20.,999.]),np.array([0.,0.,7.]),times,X,1.2)
    np.testing.assert_allclose(replay,[4.,12.,7.])


class FixtureCorrection:
    def predict(self,X,P,plants):
        return X.shift_value.to_numpy()


def test_residual_wrapper_keeps_base_weights_caps_output_and_preserves_batch_identity(monkeypatch):
    import scripts.solar_history_models as history_models
    import scripts.solar_multinwp_data as weather_models
    from scripts.solar_feedback_model import FeedbackFinalModel
    def base_predict(self,frame,history=None):
        output=frame[['scope_id','target_start']].reset_index(drop=True)
        output['prediction_raw']=frame.base_value.to_numpy()
        return output,pd.DataFrame(dict(expert=np.ones(len(frame))))
    monkeypatch.setattr(FeedbackFinalModel,'predict',base_predict)
    monkeypatch.setattr(weather_models,'multi_features',lambda frame:frame[['solar_elevation','history_raw_p99','shift_value']])
    monkeypatch.setattr(history_models,'add_history',lambda frame,X,history:X)
    frame=pd.DataFrame(dict(scope_id=['P']*3,target_start=pd.date_range('2026-11-03',periods=3,freq='h',tz='UTC'),
        solar_elevation=[30.,30.,-10.],history_raw_p99=[10.]*3,shift_value=[5.,-50.,2.],base_value=[10.,10.,3.]))
    original=SimpleNamespace(version='base',ceiling_ratio=1.2,
        feature_names=['solar_elevation','history_raw_p99','shift_value'])
    model=ResidualMetaFeedbackModel(original,FixtureCorrection(),1.,'corrected')
    history=pd.DataFrame(dict(past=[1.]))
    output,weights=model.predict(frame,history)
    np.testing.assert_allclose(output.prediction_raw,[12.,0.,0.])
    np.testing.assert_allclose(output.additive_correction_raw,[2.,-10.,-3.])
    np.testing.assert_allclose(weights.sum(axis=1),1.)
    subset,_=model.predict(frame.iloc[[2,0]],history)
    np.testing.assert_allclose(output.prediction_raw.iloc[[2,0]],subset.prediction_raw)
    assert original.version=='base'
