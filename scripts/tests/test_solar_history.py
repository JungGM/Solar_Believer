import numpy as np
import pandas as pd
import pytest

from scripts.solar_history_models import history_features,HistoryExpert,HISTORY_SPECS
from scripts.solar_multinwp_data import multi_features
from scripts.tests.test_solar_multinwp import sample_forecasts


@pytest.fixture(autouse=True)
def isolated_collector_database():
    # These feature/estimator tests never create stores or touch the DB.
    yield


def sample_history():
    dates = pd.date_range("2025-01-01",periods=24*40,freq="h",tz="UTC")
    return pd.DataFrame(dict(scope_id="a",target_start=dates,generation_raw=np.arange(len(dates),dtype=float)+1))


def test_future_and_recent_96h_generation_cannot_change_features():
    history = sample_history()
    target = pd.DataFrame(dict(scope_id=["a"],target_start=[history.target_start.iloc[800]]))
    reference = history_features(target,history)
    changed = history.copy()
    changed.loc[changed.target_start>target.target_start.iloc[0]-pd.Timedelta(hours=96),"generation_raw"] = 1e15
    pd.testing.assert_frame_equal(reference,history_features(target,changed))
    expected = history.generation_raw.iloc[704]/reference.history_raw_p99.iloc[0]
    assert reference.state_history_lag96_shape.iloc[0]==pytest.approx(expected)


def test_missing_hours_are_missing_not_zero_and_late_records_are_excluded():
    history = sample_history()
    target = pd.DataFrame(dict(scope_id=["a"],target_start=[history.target_start.iloc[800]]))
    history = history.drop(index=704)
    reference = history_features(target,history)
    assert pd.isna(reference.state_history_lag96_shape.iloc[0])
    assert reference.state_history_zero_fraction7.iloc[0]==0
    history["available_at"] = history.target_start+pd.Timedelta(hours=200)
    assert history_features(target,history).isna().all().all()
    duplicate = pd.concat([history,history.iloc[:1]],ignore_index=True)
    with pytest.raises(ValueError,match="Duplicate"):
        history_features(target,duplicate)


def test_batch_membership_and_source_unit_change_do_not_change_state_ratios():
    history = sample_history()
    target = pd.DataFrame(dict(scope_id=["a"]*3,target_start=history.target_start.iloc[[700,800,900]].to_numpy()))
    result = history_features(target,history)
    pd.testing.assert_frame_equal(result.iloc[[1]],history_features(target.iloc[[1]],history))
    scaled = history.copy()
    scaled.generation_raw *= 1000
    compare = history_features(target,scaled)
    columns = [c for c in result if c!="history_raw_p99"]
    assert np.allclose(result[columns],compare[columns],equal_nan=True)


def test_history_expert_keeps_source_units_out_of_shared_feature_matrix():
    frame = sample_forecasts()
    X = multi_features(frame)
    h = frame[["scope_id","target_start"]].copy()
    h["generation_raw"] = X.clear_ghi.to_numpy()
    X = pd.concat([X,history_features(frame,h)],axis=1)
    params = dict(half_life=180,iterations=10,depth=3,leaves=8,min_leaf=5,
                  learning_rate=.08,l2=1,feature_fraction=.9)
    model = HistoryExpert(HISTORY_SPECS[40],params,2).fit(X,h.generation_raw,frame.scope_id,frame.target_start)
    assert "history_raw_p99" not in model.columns
    assert "state_history_scale_relative" in model.columns
    pred = model.predict(X,frame.scope_id)
    assert np.isfinite(pred).all()
    subset = np.arange(12,len(X),9)
    assert np.allclose(pred[subset],model.predict(X.iloc[subset],frame.scope_id.iloc[subset]))


def test_final_history_model_round_trip_weights_and_current_label_invariance(tmp_path):
    import joblib
    from scripts.solar_history_models import HistoryModel,HistoryStack,LocalHistoryExpert,add_history
    frame = sample_forecasts()
    weather = multi_features(frame)
    y = weather.clear_ghi.to_numpy()*np.where(frame.scope_id=="a",.1,10.)
    history = frame[["scope_id","target_start"]].copy()
    history["generation_raw"] = y
    X = add_history(frame,weather,history)
    params = dict(half_life=180,iterations=10,depth=3,leaves=8,min_leaf=5,
                  learning_rate=.08,l2=1,feature_fraction=.9)
    experts = {}
    for number,cls in ((40,HistoryExpert),(41,LocalHistoryExpert)):
        spec = HISTORY_SPECS[number]
        experts[spec["name"]] = cls(spec,params,2).fit(X,y,frame.scope_id,frame.target_start)
    P = np.column_stack([e.predict(X,frame.scope_id) for e in experts.values()])
    stack = HistoryStack(list(experts),depth=2,correction=False,threads=2)
    stack.fit(P,X,y,frame.scope_id.to_numpy())
    model = HistoryModel("test",experts,stack,list(X.columns),[])
    joblib.dump(model,tmp_path/"model.joblib")
    model = joblib.load(tmp_path/"model.joblib")
    values,weights = model.predict(frame,history=history)
    assert np.isfinite(values.prediction_raw).all() and (values.prediction_raw>=0).all()
    assert np.allclose(weights.sum(axis=1),1.) and (weights.to_numpy()>=0).all()
    subset = np.arange(200,len(frame),9)
    smaller,small_weights = model.predict(frame.iloc[subset],history=history)
    assert np.allclose(values.prediction_raw.iloc[subset],smaller.prediction_raw)
    assert np.allclose(weights.iloc[subset],small_weights)
    target = frame.iloc[[-1]]
    changed = history.copy()
    changed.loc[changed.target_start>target.target_start.iloc[0]-pd.Timedelta(hours=96),"generation_raw"] = 1e12
    a,_ = model.predict(target,history=history)
    b,_ = model.predict(target,history=changed)
    assert np.allclose(a.prediction_raw,b.prediction_raw)


def test_weather_controls_keep_original_input_schema(tmp_path):
    from types import SimpleNamespace
    from scripts.train_solar_history import HistoryRun
    run = HistoryRun(SimpleNamespace(output=str(tmp_path)))
    run.jma_columns,run.control_columns = ["jma"],["jma","gfs"]
    X = pd.DataFrame({"jma":[1.],"gfs":[2.],"state_history_recent_mean_ratio":[3.]})
    assert list(run.training_features({"nwp_mode":"jma"},X))==["jma"]
    assert list(run.training_features({},X))==["jma","gfs"]
    assert run.training_features({"history_features":True},X) is X


@pytest.mark.parametrize("number",range(40,48))
def test_each_history_candidate_can_fit_reload_and_predict(number,tmp_path):
    import joblib
    from scripts.solar_history_models import LocalHistoryExpert,add_history
    frame = sample_forecasts()
    weather = multi_features(frame)
    history = frame[["scope_id","target_start"]].copy()
    y = weather.clear_ghi.to_numpy()*np.where(frame.scope_id=="a",.1,10.)
    history["generation_raw"] = y
    X = add_history(frame,weather,history)
    spec = HISTORY_SPECS[number]
    cls = LocalHistoryExpert if spec.get("local") else HistoryExpert
    params = dict(half_life=180,iterations=10,depth=3,leaves=8,min_leaf=5,
                  learning_rate=.08,l2=1,feature_fraction=.9)
    model = cls(spec,params,2).fit(X,y,frame.scope_id,frame.target_start)
    joblib.dump(model,tmp_path/"candidate.joblib")
    model = joblib.load(tmp_path/"candidate.joblib")
    pred = model.predict(X,frame.scope_id)
    assert np.isfinite(pred).all() and (pred>=0).all()
    subset = np.arange(200,len(frame),7)
    assert np.allclose(pred[subset],model.predict(X.iloc[subset],frame.scope_id.iloc[subset]))
