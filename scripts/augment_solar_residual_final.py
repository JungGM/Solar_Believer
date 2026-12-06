"""Admit an optional Ver11 residual stack using 2025-only past OOF trials."""
from copy import deepcopy
import gc
import hashlib
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from scripts.solar_dataset import save_json
from scripts.solar_feedback_model import apply_history_ceiling
from scripts.solar_final_data import read
from scripts.solar_residual_meta import ResidualMetaFeedbackModel
from scripts.solar_spatial_residual import SpatialResidualExpert
from scripts.solar_validation import macro_wape
from scripts.solar_weather_quality import clean_weather_frame,POLICY


def admission(trials, baseline, minimum_gain=.1):
    candidates=[v for v in trials if np.isfinite(v['wape_pct']) and v['strength']>0]
    best=min(candidates,key=lambda v:v['wape_pct']) if candidates else None
    return best if best is not None and baseline-best['wape_pct']>=minimum_gain else None


def past_rows(times,eligible,start):
    return np.flatnonzero((times<start-pd.Timedelta(hours=96)) & eligible)


def features_at(root,indices):
    if len(indices)>1 and not (np.diff(indices)>0).all():
        raise ValueError('Residual feature positions must be unique and chronological')
    names=[c for c in pq.read_schema(root/'features.parquet').names if not c.startswith('plant_')]
    parts=[];offset=0
    for block in pq.ParquetFile(root/'features.parquet').iter_batches(batch_size=32768,columns=names):
        rows=indices[(indices>=offset)&(indices<offset+len(block))]-offset
        if len(rows):
            parts.append(block.to_pandas().iloc[rows].reset_index(drop=True))
        offset+=len(block)
    result=pd.concat(parts,ignore_index=True)
    if len(result)!=len(indices):
        raise ValueError('Incomplete final residual design')
    return clean_weather_frame(result)


def augment(root,report):
    root,report=Path(root),Path(report)
    if root.name!='jma_gfs_physics_v11':
        raise ValueError('Residual augmentation is restricted to the new Ver11 experiment')
    evaluation=read(report/'evaluation.json');choices=read(report/'ensemble_selection.json')
    bases=[v for v in choices if v in ('Ver11_1','Ver11_2','Ver11_3')]
    base_version=min(bases,key=lambda v:choices[v]['best']['wape_pct'])
    base_path=root/f'{base_version}.joblib'
    digest=hashlib.file_digest(base_path.open('rb'),'sha256').hexdigest()
    cached=np.load(root/'ensemble_oof'/f'{base_version}.npz')
    ready=read(root/'data_ready.json')
    if str(cached['base_artifact_sha256'])!=digest or str(cached['snapshot_sha256'])!=ready['snapshot_sha256']:
        raise ValueError('Residual base artifact or input snapshot differs')
    indices=cached['indices'];base_prediction=cached['predictions']
    eligible=cached['evaluation_eligible'];headline=cached['headline_scoring']
    if int(headline.sum())!=evaluation['scored_rows']:
        raise ValueError('Residual primary evaluation cohort differs')
    frame=pd.read_parquet(root/'snapshot/dataset.parquet',columns=[
        'scope_id','target_start','generation_raw','latitude','longitude']).iloc[indices].reset_index(drop=True)
    X=features_at(root,indices); times=frame.target_start;plants=frame.scope_id.to_numpy();y=frame.generation_raw.to_numpy()
    meta=(times>=pd.Timestamp('2025-04-01',tz='Asia/Seoul'))&(times<pd.Timestamp('2026-01-01',tz='Asia/Seoul'))&eligible
    def score(pred):
        return macro_wape(plants[meta],y[meta],pred[meta],times[meta])['macro_plant_wape_pct']
    baseline=score(base_prediction)
    if not np.isclose(baseline,choices[base_version]['best']['wape_pct'],rtol=1e-8,atol=1e-8):
        raise ValueError('Residual replay differs from the base selection score')
    specs=[dict(name='조건별스태킹_전체기상_과거OOF잔차',topic='all',sharing='global'),
           dict(name='조건별스태킹_일사구름_근접오차지역잔차',topic='radiation',sharing='region',
                max_km=100.,correlation=.4,day_timezone='Asia/Seoul')]
    trials=[]
    for item in specs:
        spec=dict(item,family='lightgbm',leaves=15,iterations=200,maximum_rows=100000,weather_quality_policy=POLICY)
        delta=np.zeros(len(frame))
        for start in pd.date_range('2025-04-01','2025-10-01',freq='QS',tz='Asia/Seoul'):
            train=past_rows(times,eligible,start)
            valid=np.flatnonzero((times>=start)&(times<start+pd.DateOffset(months=3)))
            correction=SpatialResidualExpert(spec).fit(X.iloc[train],base_prediction[train,None],frame.iloc[train])
            delta[valid]=correction.predict(X.iloc[valid],base_prediction[valid,None],plants[valid])
            del correction;gc.collect()
        for strength in (.25,.5,1.):
            prediction=apply_history_ceiling(np.maximum(base_prediction+strength*delta,0.),X,
                choices[base_version]['best']['ceiling_ratio'])
            prediction[X.solar_elevation.to_numpy() < -6]=0.
            trials.append(dict(spec=spec,strength=strength,wape_pct=score(prediction)))
    selected=admission(trials,baseline)
    screening=dict(base_version=base_version,base_artifact_sha256=digest,baseline_2025_wape_pct=baseline,
        trials=trials,selected=selected,selection_uses_only_2025_scores=True,
        strict_nested_temporal_validation=False,minimum_gain_percentage_points=.1,
        new_variant_admitted=selected is not None,primary_evaluation_targets_changed=False)
    save_json(report/'residual_meta_selection.json',screening)
    if selected is None:
        print(dict(stage='residual_meta_not_admitted',baseline_wape_pct=baseline),flush=True)
        return
    prediction=base_prediction.copy()
    for start in pd.date_range('2026-01-01','2026-10-01',freq='QS',tz='Asia/Seoul'):
        train=past_rows(times,eligible,start)
        valid=np.flatnonzero((times>=start)&(times<start+pd.DateOffset(months=3)))
        correction=SpatialResidualExpert(selected['spec']).fit(X.iloc[train],base_prediction[train,None],frame.iloc[train])
        delta=correction.predict(X.iloc[valid],base_prediction[valid,None],plants[valid])*selected['strength']
        prediction[valid]=apply_history_ceiling(np.maximum(base_prediction[valid]+delta,0.),X.iloc[valid],
            choices[base_version]['best']['ceiling_ratio'])
        prediction[valid[X.solar_elevation.to_numpy()[valid] < -6]]=0.
        del correction;gc.collect()
    version='Ver11_4'
    metric=macro_wape(plants[headline],y[headline],prediction[headline],times[headline])
    metric['passes_target_10pct']=metric['macro_plant_wape_pct']<10.
    # All approved base rows remain fitted. Meta training uses available eligible
    # OOF rows; the daylight-only regression budget is stated separately.
    fit_rows=np.flatnonzero(eligible)
    correction=SpatialResidualExpert(dict(selected['spec'],maximum_rows=0)).fit(
        X.iloc[fit_rows],base_prediction[fit_rows,None],frame.iloc[fit_rows])
    base=joblib.load(base_path)
    if list(cached['names'])!=base.names or base.training_rows!=ready['rows']:
        raise ValueError('Residual model base experts changed')
    model=ResidualMetaFeedbackModel(base,correction,selected['strength'],version)
    target=root/f'{version}.joblib';joblib.dump(model,target,compress=3)
    sha=hashlib.file_digest(target.open('rb'),'sha256').hexdigest()
    cv=pd.read_parquet(root/'cv_final_predictions.parquet')
    keys=['scope_id','target_start']
    current=(times>=pd.Timestamp('2026-01-01',tz='Asia/Seoul')).to_numpy()
    pairs=frame.loc[current,keys].copy();pairs[version]=prediction[current]
    cv=cv.drop(columns=[version],errors='ignore').merge(pairs,on=keys,how='left',validate='one_to_one')
    if cv[version].isna().any():
        raise ValueError('Residual model missed a common evaluation key')
    cv.to_parquet(root/'cv_final_predictions.parquet',index=False)
    architectures=read(report/'fitted_architecture.json')
    structure=deepcopy(next(v for v in architectures if v['version']==base_version))
    structure.update(version=version,sha256=sha,model_class='scripts.solar_residual_meta.ResidualMetaFeedbackModel',
        meta_weight_method='conditional_error_lad_plus_past_oof_residual',
        output_equation='base conditional mixture + strength * past-OOF residual; nonnegative, past ceiling, solar night zero',
        mixture_weights_describe_base_only=True,residual_meta=dict(spec=selected['spec'],strength=selected['strength'],
            base_version=base_version,training_rows=correction.training_rows,
            global_daylight_fitted_rows=correction.fitted_rows_global,global_final_subsampling=False,
            regional_child_maximum_rows=100000,training_start=correction.training_start,training_end=correction.training_end,
            input_columns=correction.columns,groups=correction.group_audit,training_scales=correction.scales,
            regional_shrink=correction.spec.get('shrink',2000.),base_output_includes_history_ceiling=True,
            training_device='AMD OpenCL GPU' if correction.global_model.get_params().get('device_type')=='gpu' else 'CPU',
            global_params=correction.global_model.get_params()))
    architectures=[v for v in architectures if v['version']!=version]+[structure]
    save_json(report/'fitted_architecture.json',architectures)
    evaluation['final_models'][version]=metric
    evaluation['target_reached']=any(v['passes_target_10pct'] for v in evaluation['final_models'].values())
    choices[version]=deepcopy(choices[base_version])
    choices[version].update(base_version=base_version,selection_uses_only_2025=True,mixture_weights_describe_base_only=True)
    choices[version]['best'].update(wape_pct=selected['wape_pct'],residual_spec=selected['spec'],
        residual_strength=selected['strength'])
    evaluation['selected_from_2025_cv']=min(choices,key=lambda v:choices[v]['best']['wape_pct'])
    save_json(report/'ensemble_selection.json',choices);save_json(report/'evaluation.json',evaluation)
    assembled=read(root/'assembled.json')
    assembled['versions']=[v for v in assembled['versions'] if v!=version]+[version]
    assembled['artifact_sha256'][version]=sha;save_json(root/'assembled.json',assembled)
    print(dict(stage='residual_meta_final_model',version=version,wape_pct=metric['macro_plant_wape_pct']),flush=True)
