import numpy as np
import pandas as pd

from scripts.evaluate_legacy_chronological import LegacyExpert
from scripts.solar_validation import macro_wape
from backend.app.model_cv_evaluation import metric_summary,fixed_preview


def test_legacy_fold_scales_and_dates_are_fitted_only_on_supplied_past():
    X = pd.DataFrame(dict(clear_ghi=np.arange(40)*20.,solar_elevation=45.,plant_a=1.))
    times = pd.date_range("2023-01-01",periods=40,freq="h",tz="UTC")
    y = np.arange(40,dtype=float)
    m = LegacyExpert(dict(name="태양주기_Ridge"),dict(alpha=1),2).fit(X,y,["a"]*40,times)
    assert m.training_end==times[-1]
    assert m.scales["a"]==np.quantile(y,.99)
    assert np.isfinite(m.predict(X,["a"]*40)).all()
    assert (m.predict(X,["unknown"]*40)==0).all()


def test_cv_preview_uses_same_raw_predictions_and_normalization(tmp_path,monkeypatch):
    actual = np.array([0.,10.,0.,100.])
    plants = np.array(["a","a","b","b"])
    P = np.column_stack([actual,actual*.5])
    np.savez_compressed(tmp_path/"chronological_cv_predictions.npz",actual=actual,plants=plants,
        predictions=P,columns=np.array(["x","y"]))
    d = dict(experts=[dict(id="x"),dict(id="y")])
    result = fixed_preview(d,dict(x=.5,y=.5),tmp_path)["cv"]
    expected = metric_summary(macro_wape(plants,actual,actual*.75))
    assert result==expected
    assert result["normalized_mae"]==.25 and result["wape"]==25.
    assert result["per_plant"]["a"]["rmse"]>result["per_plant"]["a"]["mae"]
    from backend.app import model_analysis
    monkeypatch.setattr(model_analysis,"data_directory",lambda:tmp_path)
    definition = {**d,"evaluation_protocol":"chronological_cv_v1"}
    _,routed = model_analysis.fixed_metrics(definition,dict(x=50.,y=50.))
    assert routed["cv"]==expected
    assert model_analysis.PreviewRequest(model_id="Ver1_1",weights=dict(x=50.,y=50.),scope="cv").scope=="cv"
