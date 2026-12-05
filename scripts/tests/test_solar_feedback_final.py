import numpy as np

from scripts.finalize_solar_feedback import greedy_members
from scripts.solar_compact_expert import CompactPhysicalExpert
from scripts.solar_feedback_model import apply_history_ceiling
from scripts.tests.test_solar_spatial_residual import sample


def test_greedy_keeps_complementary_biases_and_rejects_useless_expert():
    actual=np.array([10.,20.,100.,200.])
    plants=np.array(["small","small","large","large"])
    P=np.column_stack([actual*.9,actual*1.1,actual*5])
    selected,audit=greedy_members(P,actual,plants,np.arange(4),["under","over","bad"])
    assert set(selected)=={0,1}
    assert audit["excluded"]==["bad"]
    assert audit["past_oof_wape_pct"]<1e-10
    assert abs(sum(audit["weights"].values())-1)<1e-12


def test_reduced_tree_preserves_past_scale_change_and_real_missing_values():
    frame,X,_,_=sample(100)
    for key in ["jma1_cloud_cover_low","jma1_cloud_cover_high","gfs1_relative_humidity_2m","gfs1_precipitation"]:
        X[key]=.1
    X["history_raw_p99"]=np.linspace(5.,40.,len(X))
    X["solar_azimuth_sin"]=np.linspace(-1.,1.,len(X))
    X["context_location"]="L"
    X["context_hour"]=0
    expert=CompactPhysicalExpert(dict(name="test",leaves=7,iterations=10),threads=1).fit(
        X,frame.generation_raw,frame.scope_id.to_numpy(),frame.target_start)
    assert "history_scale_relative" in expert.columns
    assert "solar_azimuth_sin" in expert.columns
    assert not any(c.startswith("context_") for c in expert.columns)
    # Entirely absent radiation is not an observed physical zero.
    assert "gfs1_shortwave_radiation" not in expert.columns
    prediction=expert.predict(X,frame.scope_id)
    keep=np.arange(0,len(X),13)
    np.testing.assert_allclose(prediction[keep],expert.predict(X.iloc[keep],frame.scope_id.iloc[keep]),rtol=1e-6)


def test_output_ceiling_uses_past_scale_only_and_preserves_unknown_scale():
    import pandas as pd
    X=pd.DataFrame(dict(history_raw_p99=[10.,np.nan,0.,20.]))
    values=np.array([100.,50.,20.,5.])
    np.testing.assert_allclose(apply_history_ceiling(values,X,1.2),[12.,50.,20.,5.])
    np.testing.assert_array_equal(apply_history_ceiling(values,X,None),values)


def test_single_surviving_expert_can_be_fitted_with_full_row_refinement():
    from scripts.solar_context_ensemble import ContextErrorTables
    frame,X,_,_=sample(100)
    values=frame.generation_raw.to_numpy()[:,None]*1.1
    tables=ContextErrorTables().fit(values,frame.generation_raw,frame.scope_id,X,np.arange(len(X)),full=True)
    weights=tables.weights(frame.scope_id,X,"plant_cloud",500.)
    np.testing.assert_allclose(weights,1.)


def test_final_stack_refreshes_shared_regional_weather_once_without_mutating_fitted_experts(monkeypatch):
    import pandas as pd
    from types import SimpleNamespace
    import scripts.solar_feedback_model as feedback
    import scripts.solar_history_models as history_models
    import scripts.solar_multinwp_data as weather_models
    calls=[]
    class Context:
        source_bank_sha256="same-frozen-bank"
        marker=1.
        def for_frame(self,frame):
            calls.append(len(frame))
            return SimpleNamespace(marker=5.)
    class Expert:
        scales={"P":1.}
        def __init__(self):
            self.regional_context=Context()
        def predict(self,X,plants):
            return np.full(len(X),self.regional_context.marker)
    X=pd.DataFrame(dict(solar_elevation=[30.,-10.],history_raw_p99=[np.nan,np.nan]))
    monkeypatch.setattr(weather_models,"multi_features",lambda frame:X.copy())
    monkeypatch.setattr(history_models,"add_history",lambda frame,weather,history:weather)
    monkeypatch.setattr(feedback,"enrich",lambda frame,weather,history:weather)
    tables=SimpleNamespace(weights=lambda plants,X,mode,shrink:np.full((len(X),2),.5))
    experts=[Expert(),Expert()]
    model=feedback.FeedbackFinalModel("test",experts,["a","b"],list(X),[],tables,"global",500.,bank=None)
    frame=pd.DataFrame(dict(scope_id=["P","P"],target_start=pd.date_range("2027-01-01",periods=2,freq="h",tz="UTC")))
    output,weights=model.predict(frame,history=pd.DataFrame(dict(nonempty=[1.])))
    np.testing.assert_allclose(output.prediction_raw,[5.,0.])
    np.testing.assert_allclose(weights.sum(axis=1),1.)
    assert calls==[2]
    assert all(e.regional_context.marker==1. for e in experts)
