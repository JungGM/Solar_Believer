import hashlib
from types import SimpleNamespace

import joblib
import numpy as np
import pandas as pd
import pytest

import scripts.augment_solar_residual_final as residual
from scripts.solar_dataset import save_json
from scripts.solar_final_data import read


class FixtureEstimator:
    def get_params(self):
        return dict(fixture=True)


class FixtureResidual:
    direction=1.
    calls=[]
    def __init__(self,spec):
        self.spec=spec
    def fit(self,X,P,frame):
        self.delta=float(np.median(frame.generation_raw.to_numpy()-P.mean(axis=1)))*self.direction
        self.training_rows=self.fitted_rows_global=len(frame)
        self.training_start,self.training_end=str(frame.target_start.min()),str(frame.target_start.max())
        self.scales={str(p):100. for p in frame.scope_id.unique()}
        self.columns=list(X);self.group_audit=[];self.global_model=FixtureEstimator()
        self.calls.append(pd.Timestamp(frame.target_start.max()))
        return self
    def predict(self,X,P,plants):
        return np.full(len(X),self.delta)


@pytest.mark.parametrize('direction',[1.,-1.])
def test_residual_variant_requires_past_only_improvement_and_preserves_base_and_actuals(tmp_path,monkeypatch,direction):
    root=tmp_path/'jma_gfs_physics_v11';report=tmp_path/'report'
    (root/'snapshot').mkdir(parents=True);(root/'ensemble_oof').mkdir();report.mkdir()
    times=pd.DatetimeIndex([pd.Timestamp(year=y,month=m,day=1,tz='Asia/Seoul')+pd.Timedelta(hours=h)
        for y in (2025,2026) for m in (1,4,7,10) for h in range(6)])
    frame=pd.DataFrame(dict(scope_id='P',target_start=times,generation_raw=100.,latitude=35.,longitude=127.))
    frame.to_parquet(root/'snapshot/dataset.parquet',index=False)
    X=pd.DataFrame(dict(solar_elevation=np.full(len(frame),30.),history_raw_p99=np.full(len(frame),100.)))
    X.to_parquet(root/'features.parquet',index=False)
    save_json(root/'data_ready.json',dict(rows=len(frame),snapshot_sha256='fixture'))
    version='Ver11_3';base=SimpleNamespace(version=version,names=['base'],training_rows=len(frame),feature_names=list(X))
    path=root/f'{version}.joblib';joblib.dump(base,path)
    digest=hashlib.file_digest(path.open('rb'),'sha256').hexdigest()
    eligible=np.ones(len(frame),dtype=bool);headline=np.asarray(times.year==2026)
    np.savez_compressed(root/'ensemble_oof'/f'{version}.npz',indices=np.arange(len(frame)),
        predictions=np.full(len(frame),90.),names=np.array(['base']),base_artifact_sha256=digest,
        snapshot_sha256='fixture',evaluation_eligible=eligible,headline_scoring=headline)
    cv=frame.loc[headline,['scope_id','target_start','generation_raw']].copy()
    cv['evaluation_eligible']=True;cv[version]=90.;cv.to_parquet(root/'cv_final_predictions.parquet',index=False)
    save_json(report/'ensemble_selection.json',{version:dict(best=dict(wape_pct=10.,ceiling_ratio=None))})
    save_json(report/'evaluation.json',dict(scored_rows=int(headline.sum()),
        final_models={version:dict(macro_plant_wape_pct=10.,passes_target_10pct=False)}))
    save_json(report/'fitted_architecture.json',[dict(version=version,sha256=digest,experts=[])])
    save_json(root/'assembled.json',dict(versions=[version],artifact_sha256={version:digest}))
    monkeypatch.setattr(residual,'SpatialResidualExpert',FixtureResidual)
    monkeypatch.setattr(FixtureResidual,'direction',direction);monkeypatch.setattr(FixtureResidual,'calls',[])
    residual.augment(root,report)
    assert hashlib.file_digest(path.open('rb'),'sha256').hexdigest()==digest
    actual=pd.read_parquet(root/'cv_final_predictions.parquet')
    np.testing.assert_array_equal(actual.generation_raw,cv.generation_raw)
    selection=read(report/'residual_meta_selection.json')
    assert selection['new_variant_admitted']==(direction>0)
    starts=list(pd.date_range('2025-04-01','2025-10-01',freq='QS',tz='Asia/Seoul'))*2
    assert all(last<start-pd.Timedelta(hours=96) for last,start in zip(FixtureResidual.calls[:6],starts))
    if direction>0:
        result=read(report/'evaluation.json')
        assert result['final_models']['Ver11_4']['macro_plant_wape_pct']==0.
        assert (actual.Ver11_4==100.).all()
        assert read(root/'assembled.json')['versions']==[version,'Ver11_4']
        assert joblib.load(root/'Ver11_4.joblib').training_rows==len(frame)
        residual.augment(root,report)
        assert read(root/'assembled.json')['versions']==[version,'Ver11_4']
        assert len(pd.read_parquet(root/'cv_final_predictions.parquet'))==len(cv)
    else:
        assert 'Ver11_4' not in actual
        assert read(root/'assembled.json')['versions']==[version]


def test_admission_rejects_nonfinite_weak_and_zero_strength_trials():
    assert residual.admission([dict(wape_pct=float('nan'),strength=1.),
        dict(wape_pct=9.95,strength=1.),dict(wape_pct=0.,strength=0.)],10.) is None
