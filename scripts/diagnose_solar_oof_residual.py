"""Past-only screening of additive residual correction; no final model claim."""
import gc
import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from threadpoolctl import threadpool_limits

from scripts.solar_dataset import save_json
from scripts.solar_evaluation_cohort import eligible_plants
from scripts.solar_final_data import ROOT, REPORT, read
from scripts.solar_spatial_residual import SpatialResidualExpert
from scripts.solar_validation import macro_wape


def split_rows(times, start, end):
    """Fit only past OOF rows, retaining the existing 96-hour embargo."""
    return (np.flatnonzero(times < start-pd.Timedelta(hours=96)),
            np.flatnonzero((times >= start) & (times < end)))


def disagreement_features(X, P):
    """Row-local, label-free relative disagreements, including real zeros."""
    result=X.copy()
    scale=np.maximum(np.max(np.abs(P),axis=1),1e-12)
    for i in range(P.shape[1]):
        result[f'expert_disagreement_ratio_{i}']=P[:,i]/scale
    result['expert_disagreement_relative_std']=P.std(axis=1)/scale
    result['expert_disagreement_relative_range']=(P.max(axis=1)-P.min(axis=1))/scale
    return result


def take_features(indices):
    columns=[c for c in pq.read_schema(ROOT/'features.parquet').names
             if not c.startswith('plant_')]
    pieces=[]; offset=0
    for batch in pq.ParquetFile(ROOT/'features.parquet').iter_batches(batch_size=32768,columns=columns):
        positions=indices[(indices>=offset)&(indices<offset+len(batch))]-offset
        if len(positions):
            pieces.append(batch.to_pandas().iloc[positions].reset_index(drop=True))
        offset+=len(batch)
    result=pd.concat(pieces,ignore_index=True)
    if len(result)!=len(indices):
        raise ValueError('Incomplete residual diagnostic feature sample')
    return result


def main():
    f=pd.read_parquet(ROOT/'snapshot/dataset.parquet',columns=[
        'scope_id','target_start','generation_raw','latitude','longitude'])
    matrices=[]; names=[]; indices=None
    for folder in ('variety_ml','architectures'):
        directory=ROOT/folder; selected=read(directory/'experts_complete.json')['selected']
        cached=np.load(directory/'selected_oof.npz')
        if indices is not None and not np.array_equal(indices,cached['indices']):
            raise ValueError('Residual diagnostic OOF keys differ')
        indices=cached['indices']
        checks=read(REPORT/'variety_dl_artifact_verification.json')['models'] if folder=='architectures' else []
        rejected={item['name'] for item in checks if not item.get('admitted_for_final',True)}
        keep=[i for i,item in enumerate(selected) if item['spec']['name'] not in rejected]
        matrices.append(cached['predictions'][:,keep])
        names.extend(selected[i]['spec']['name'] for i in keep)
    P=np.column_stack(matrices)
    a=pd.Timestamp('2025-01-01',tz='Asia/Seoul'); b=pd.Timestamp('2026-01-01',tz='Asia/Seoul')
    target=f.target_start.iloc[indices]
    use=((target>=a)&(target<b)).to_numpy()
    indices=indices[use]; P=P[use]
    X=disagreement_features(take_features(indices),P); frame=f.iloc[indices].reset_index(drop=True)
    eligible=np.zeros(len(frame),dtype=bool)
    for start in pd.date_range('2025-04-01','2025-10-01',freq='QS',tz='Asia/Seoul'):
        plants,_=eligible_plants(f,start)
        eligible|=((frame.target_start>=start)&(frame.target_start<start+pd.DateOffset(months=3))&
                   frame.scope_id.isin(plants)).to_numpy()
    del f; gc.collect()
    xgb=next(i for i,name in enumerate(names) if 'xgboost' in name)
    themes=[dict(name='전체입력_과거OOF공통오차_잔차보정',topic='all',sharing='global'),
            dict(name='일사구름_근접지역OOF오차_잔차보정',topic='radiation',sharing='region',
                 max_km=100.,correlation=.4)]
    specs=[dict(theme,name=theme['name']+'_'+base,base=base)
           for base in ('six_model_mean','xgboost') for theme in themes]
    records=[]
    for candidate in specs:
        spec=dict(candidate,family='lightgbm',iterations=200,leaves=15,maximum_rows=80000)
        base_P=P if spec['base']=='six_model_mean' else P[:,[xgb]]
        base=base_P.mean(axis=1)
        deltas=np.zeros(len(frame)); folds=[]
        for start in pd.date_range('2025-04-01','2025-10-01',freq='QS',tz='Asia/Seoul'):
            train,valid=split_rows(frame.target_start,start,start+pd.DateOffset(months=3))
            correction=SpatialResidualExpert(spec).fit(X.iloc[train],base_P[train],frame.iloc[train])
            deltas[valid]=correction.predict(X.iloc[valid],base_P[valid],frame.scope_id.to_numpy()[valid])
            folds.append(dict(start=str(start),fit_rows=len(train),fitted_global_rows=correction.fitted_rows_global,
                last_fit_target=str(frame.target_start.iloc[train].max()),
                region_groups=correction.group_audit))
            del correction; gc.collect()
            print(dict(stage='past_oof_residual_fold',name=spec['name'],start=str(start)),flush=True)
        trials=[]
        for strength in (0.,.25,.5,1.):
            prediction=np.maximum(base+strength*deltas,0.)
            prediction[X.solar_elevation.to_numpy() < -6]=0.
            trials.append(dict(strength=strength,metrics=macro_wape(frame.scope_id.to_numpy()[eligible],
                frame.generation_raw.to_numpy()[eligible],prediction[eligible],frame.target_start[eligible])))
        records.append(dict(spec=spec,folds=folds,trials=trials))
        save_json(REPORT/'oof_residual_screening_2025.json',dict(diagnostic_only=True,
            final_model_created=False,uses_2026_labels=False,selection_year=2025,
            evaluated_period='2025-04-01 through 2025-12-31',minimum_embargo_hours=96,
            snapshot_sha256=read(ROOT/'data_ready.json')['snapshot_sha256'],base_names=names,
            base_combinations=['unweighted mean of six completed, noncollapsed fresh candidates','XGBoost alone'],
            candidate_comparison_is_development_not_new_blind_test=True,
            source_sha256=hashlib.file_digest(Path(__file__).open('rb'),'sha256').hexdigest(),
            candidates=records))
        print(dict(stage='past_oof_residual_candidate',name=spec['name'],
            trials=[(t['strength'],t['metrics']['macro_plant_wape_pct']) for t in trials]),flush=True)


if __name__=='__main__':
    with threadpool_limits(limits=2):
        main()
