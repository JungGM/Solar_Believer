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


def test_forward_history_warmup_is_frozen_and_does_not_add_evaluation_rows(tmp_path,monkeypatch):
    import json
    from scripts import solar_forward_validation as forward
    snapshot = tmp_path/"snapshot"
    snapshot.mkdir()
    (snapshot/"snapshot.json").write_text(json.dumps({"end_exclusive":"2026-11-01T00:00:00+09:00"}),encoding="utf-8")
    first = pd.Timestamp("2026-11-03",tz="Asia/Seoul")
    actual = pd.DataFrame({"scope_id":["a"],"target_start":[first],"generation_raw":[99.]})
    before = actual.copy(deep=True)
    warmup = pd.DataFrame({"scope_id":["a"]*3,
        "target_start":pd.date_range("2026-11-01",periods=3,freq="h",tz="Asia/Seoul"),
        "generation_raw":[1.,2.,-1.]})
    calls=[]
    def read(frame,start,end):
        calls.append((start,end))
        return warmup.copy(),("snapshot","transaction")
    monkeypatch.setattr(forward,"read_labels",read)
    context,evidence = forward.forward_history_context(tmp_path,actual,actual,first)
    assert len(context)==3 and evidence["rows"]==2 and evidence["invalid_rows"]==1
    pd.testing.assert_frame_equal(actual,before)
    assert (context.target_start.iloc[:2]<first).all()
    again,_ = forward.forward_history_context(tmp_path,actual,actual,first)
    pd.testing.assert_frame_equal(context,again)
    assert len(calls)==1
    path = tmp_path/"forward_validation/history_warmup.parquet"
    path.write_bytes(path.read_bytes()+b"changed")
    with pytest.raises(ValueError,match="history changed"):
        forward.forward_history_context(tmp_path,actual,actual,first)


def test_constrained_lad_can_cancel_opposite_errors_without_negative_weights():
    from scripts.evaluate_solar_wape_blend import simplex_lad
    y = np.arange(1.,21.)
    P = np.column_stack([y*.5,y*1.5])
    weights = simplex_lad(P,y)
    assert np.allclose(weights,[.5,.5]) and np.isclose(weights.sum(),1.)
    assert (weights>=0).all() and np.allclose(P@weights,y)
    assert np.allclose(simplex_lad(P*1000,y*1000),weights)
    assert np.allclose(simplex_lad([[0.,1.],[0.,1.]],[0.,1.],[.9,.1]),[1.,0.])


def test_monthly_weight_fit_cannot_see_recent_or_future_labels():
    from scripts.evaluate_solar_rolling_blend import past_month_indices
    times = pd.Series(pd.date_range("2025-01-01",periods=24*150,freq="h",tz="Asia/Seoul"))
    first = pd.Timestamp("2025-04-01",tz="Asia/Seoul")
    selected = past_month_indices(times,first,30)
    assert times.iloc[selected].max()<first-pd.Timedelta(hours=96)
    assert times.iloc[selected].min()>=first-pd.Timedelta(hours=96,days=30)
    assert len(selected)==24*30


def test_full_lad_refinement_uses_all_rows_and_preserves_simplex():
    from scripts.evaluate_solar_wape_blend import refine_full_lad
    y = np.arange(1.,101.)
    P = np.column_stack([y*.5,y*1.5])
    w,audit = refine_full_lad(P,y,np.array([1.,0.]))
    assert (w>=0).all() and np.isclose(w.sum(),1.)
    assert np.allclose(w,[.5,.5],atol=1e-5)
    assert audit["rows"]==len(y) and audit["final_loss"]<=audit["initial_loss"]


def test_deployable_lad_tables_match_diagnostic_and_batch_subsets():
    from scripts.evaluate_solar_wape_blend import WapeTables
    from scripts.solar_wape_models import WapeTableStack,MonthlyCVTableStack
    tables = WapeTables()
    tables.global_weights = np.array([.5,.5])
    tables.tables = {"plant_cloud":{"a|0":(np.array([.8,.2]),100)}}
    X = pd.DataFrame({"gfs1_cloud_cover":[10.,90.,10.],"jma1_cloud_cover":[10.,90.,10.],"forecast_month":[1,1,2]})
    plants = np.array(["a","a","a"])
    P = np.array([[10.,20.],[20.,30.],[30.,40.]])
    stack = WapeTableStack(["one","two"],tables,"plant_cloud",100,{"a":1.})
    pred = stack.predict(P,X,plants)
    assert np.allclose(pred,tables.predict(P,plants,np.array([0,2,0]),"plant_cloud",100))
    assert np.allclose(stack.predict(P[[2]],X.iloc[[2]],plants[[2]]),pred[[2]])
    weights,correction = stack.contributions(P,X,plants)
    assert np.allclose(weights.sum(axis=1),1.) and (weights>=0).all() and (correction==0).all()
    monthly = MonthlyCVTableStack(["one","two"],{1:tables,2:tables},"plant_cloud",100,{"a":1.},90)
    assert np.allclose(monthly.predict(P,X,plants),pred)


def test_history_artifact_with_lad_weights_reload_and_subset(tmp_path):
    import joblib
    from scripts.solar_history_models import HistoryModel,LocalHistoryExpert,add_history
    from scripts.solar_wape_models import WapeTableStack,forecast_cloud_bins
    from scripts.evaluate_solar_wape_blend import WapeTables
    frame=sample_forecasts()
    weather=multi_features(frame)
    y=weather.clear_ghi.to_numpy()*np.where(frame.scope_id=="a",.1,10.)
    history=frame[["scope_id","target_start"]].copy()
    history["generation_raw"]=y
    X=add_history(frame,weather,history)
    params=dict(half_life=180,iterations=10,depth=3,leaves=8,min_leaf=5,
                learning_rate=.08,l2=1,feature_fraction=.9)
    experts={}
    for number,cls in ((40,HistoryExpert),(41,LocalHistoryExpert)):
        spec=HISTORY_SPECS[number]
        experts[spec["name"]]=cls(spec,params,2).fit(X,y,frame.scope_id,frame.target_start)
    P=np.column_stack([e.predict(X,frame.scope_id) for e in experts.values()])
    tables=WapeTables().fit(P,y,frame.scope_id.to_numpy(),forecast_cloud_bins(X),np.arange(len(y)),refine_full=True)
    stack=WapeTableStack(list(experts),tables,"plant_cloud",100,tables.scales)
    model=HistoryModel("test_lad",experts,stack,list(X.columns),[])
    joblib.dump(model,tmp_path/"model.joblib")
    model=joblib.load(tmp_path/"model.joblib")
    values,weights=model.predict(frame,history=history)
    subset=np.arange(200,len(frame),9)
    small,small_weights=model.predict(frame.iloc[subset],history=history)
    assert np.isfinite(values.prediction_raw).all() and (values.prediction_raw>=0).all()
    assert np.allclose(weights.sum(axis=1),1.) and (weights.to_numpy()>=0).all()
    assert np.allclose(values.prediction_raw.iloc[subset],small.prediction_raw)
    assert np.allclose(weights.iloc[subset],small_weights)
