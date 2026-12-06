"""Optional past-OOF correction of a fully fitted conditional solar stack."""
import numpy as np
import pandas as pd

from scripts.solar_feedback_model import FeedbackFinalModel,apply_history_ceiling


def ensemble_replay(P, past_predictions, forward_predictions, times, X, ceiling):
    """Reproduce the base stack's OOF outputs without reading target labels."""
    times=pd.Series(times).reset_index(drop=True)
    result=np.asarray(forward_predictions,dtype=float).copy()
    first=pd.Timestamp('2025-04-01',tz='Asia/Seoul')
    last=pd.Timestamp('2026-01-01',tz='Asia/Seoul')
    initial=np.flatnonzero(times<first)
    later=np.flatnonzero((times>=first)&(times<last))
    result[initial]=apply_history_ceiling(np.asarray(P)[initial].mean(axis=1),X.iloc[initial],ceiling)
    result[later]=apply_history_ceiling(np.asarray(past_predictions)[later],X.iloc[later],ceiling)
    if not np.isfinite(result).all():
        raise ValueError('Invalid base-stack OOF replay')
    return result


class ResidualMetaFeedbackModel(FeedbackFinalModel):
    """Keep the fitted base experts and add a separately trained OOF regressor."""
    def __init__(self,base,correction,strength,version):
        self.__dict__.update(base.__dict__)
        self.base_version=base.version
        self.version=version
        self.residual_meta=correction
        self.residual_strength=float(strength)

    def predict(self,frame,history=None):
        from scripts.solar_history_models import load_recorded_history,add_history
        from scripts.solar_multinwp_data import multi_features
        from scripts.solar_context_ensemble import align_model_features
        if history is None:
            history=load_recorded_history(frame)
        output,weights=super().predict(frame,history=history)
        X=align_model_features(add_history(frame,multi_features(frame),history),self.feature_names)
        if getattr(self.residual_meta,'spec',{}).get('weather_quality_policy'):
            from scripts.solar_weather_quality import clean_weather_frame
            X=clean_weather_frame(X)
        base=output.prediction_raw.to_numpy().copy()
        delta=self.residual_meta.predict(X,base[:,None],frame.scope_id.to_numpy())*self.residual_strength
        before=np.maximum(base+delta,0.)
        values=apply_history_ceiling(before,X,getattr(self,'ceiling_ratio',None))
        values[X.solar_elevation.to_numpy() < -6]=0.
        if not np.isfinite(values).all():
            raise ValueError('Invalid residual-augmented final prediction')
        output['base_prediction_raw']=base
        output['prediction_raw']=values
        output['additive_correction_raw']=values-base
        output['pre_ceiling_prediction_raw']=before
        output['history_ceiling_applied']=values<before
        output['model_version']=self.version
        return output,weights
