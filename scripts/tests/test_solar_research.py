import joblib
import numpy as np
import pytest
from types import SimpleNamespace
import pandas as pd

from scripts.solar_multinwp_data import multi_features
from scripts.solar_research_models import RESEARCH_SPECS, ResearchExpert, LocalResearchExpert
from scripts.tests.test_solar_multinwp import sample_forecasts
from scripts.train_solar_research import ResearchRun


@pytest.mark.parametrize("number",range(24,40))
def test_research_algorithms_preserve_units_and_batch_independence(number,tmp_path):
    frame = sample_forecasts()
    X = multi_features(frame)
    plants = frame.scope_id.to_numpy()
    y = X.clear_ghi.to_numpy()*np.where(plants=="a",.1,10.)
    params = dict(half_life=180,iterations=12,depth=3,leaves=8,min_leaf=5,
                  learning_rate=.08,l2=1,feature_fraction=.9,trees=8)
    spec = RESEARCH_SPECS[number]
    cls = LocalResearchExpert if spec.get("local") else ResearchExpert
    model = cls(spec,params,2).fit(X,y,plants,frame.target_start)
    pred = model.predict(X,plants)
    subset = np.arange(13,len(X),11)
    assert np.isfinite(pred).all() and (pred>=0).all()
    assert np.allclose(pred[subset],model.predict(X.iloc[subset],plants[subset]),rtol=1e-5,atol=1e-5)
    assert np.median(pred[plants=="b"][pred[plants=="b"]>0]) > 20*np.median(pred[plants=="a"][pred[plants=="a"]>0])
    assert model.training_rows==len(X)
    path = tmp_path/"model.joblib"
    joblib.dump(model,path)
    assert np.allclose(pred,joblib.load(path).predict(X,plants))
    children = list(model.models.values()) if spec.get("local") else [model]
    for child in children:
        assert "year" not in child.columns
        if spec.get("weather")=="jma":
            assert not any("gfs" in c or "disagreement" in c for c in child.columns)
        if spec.get("weather")=="gfs":
            assert not any("jma" in c or "disagreement" in c for c in child.columns)
        if spec.get("weather")=="lead2":
            assert not any("gfs1_" in c or "jma1_" in c for c in child.columns)


@pytest.mark.parametrize("cls",[ResearchExpert,LocalResearchExpert])
def test_zero_only_and_unknown_plant_receive_no_neighbor_scale(cls):
    frame = sample_forecasts()
    X = multi_features(frame)
    plants = frame.scope_id.to_numpy()
    y = np.where(plants=="a",X.clear_ghi*.1,0.)
    params = dict(half_life=180,iterations=10,depth=3,leaves=8,min_leaf=5,
                  learning_rate=.08,l2=1,feature_fraction=.9)
    model = cls(RESEARCH_SPECS[29],params,2).fit(X,y,plants,frame.target_start)
    assert (model.predict(X,plants)[plants=="b"]==0).all()
    assert (model.predict(X,np.repeat("unfitted",len(X)))==0).all()


def test_hpo_sampling_keeps_embargo_and_leaves_full_cv_untouched(tmp_path):
    run = ResearchRun(SimpleNamespace(output=str(tmp_path),hpo_validation_rows=40))
    run.times = pd.Series(pd.date_range("2023-12-01",periods=24*100,freq="h",tz="UTC"))
    run.plants = np.array(["a","b"]*(len(run.times)//2))
    run.in_hpo = True
    train,sample = run.indices("2024-01-01T00:00:00Z","2024-02-01T00:00:00Z")
    assert len(sample)==40 and set(run.plants[sample])=={"a","b"}
    assert run.times.iloc[train].max()<pd.Timestamp("2023-12-30",tz="UTC")
    run.in_hpo = False
    _,full = run.indices("2024-01-01T00:00:00Z","2024-02-01T00:00:00Z")
    assert len(full)==24*31 and set(sample).issubset(full)


@pytest.mark.parametrize("number",[24,29,31,34,35,39])
def test_production_plant_identifiers_are_safe_for_native_models(number):
    frame = sample_forecasts()
    frame["scope_id"] = frame.scope_id.map({"a":"kospo:plant_a","b":"iwest:plant_b"})
    X = multi_features(frame)
    plants = frame.scope_id.to_numpy()
    y = X.clear_ghi.to_numpy()*.1
    params = dict(half_life=180,iterations=10,depth=3,leaves=8,min_leaf=5,
                  learning_rate=.08,l2=1,feature_fraction=.9,trees=8)
    spec = RESEARCH_SPECS[number]
    cls = LocalResearchExpert if spec.get("local") else ResearchExpert
    model = cls(spec,params,2).fit(X,y,plants,frame.target_start)
    assert np.isfinite(model.predict(X,plants)).all()
