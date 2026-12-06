"""Diagnose supported 2025-only conditional complements in completed bundles."""
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from scripts.finalize_solar_feedback import greedy_members
from scripts.solar_dataset import save_json
from scripts.solar_evaluation_cohort import eligible_plants
from scripts.solar_final_data import ROOT,REPORT,read
from scripts.solar_specialist_selection import conditional_specialists,specialist_regimes
from scripts.solar_pool_diagnostics import raw_convex_pool_diagnostics


def main():
    f=pd.read_parquet(ROOT/"snapshot/dataset.parquet",columns=['scope_id','target_start','generation_raw'])
    weather=pd.read_parquet(ROOT/"features.parquet",columns=['gfs1_cloud_cover','jma1_cloud_cover',
        'solar_elevation','state_history_zero_fraction7'])
    names=[];matrices=[];indices=None
    for folder in ('variety_ml','architectures'):
        bundle=ROOT/folder
        selected=read(bundle/'experts_complete.json')['selected']
        result=np.load(bundle/'selected_oof.npz')
        if indices is not None and not np.array_equal(indices,result['indices']):
            raise ValueError('Diagnostic OOF keys differ')
        indices=result['indices']
        admissions=read(REPORT/'variety_dl_artifact_verification.json')['models'] if folder=='architectures' else []
        rejected={a['name'] for a in admissions if not a.get('admitted_for_final',True)}
        keep=[i for i,v in enumerate(selected) if v['spec']['name'] not in rejected]
        matrices.append(result['predictions'][:,keep]);names.extend(selected[i]['spec']['name'] for i in keep)
    P=np.column_stack(matrices)
    target=f.target_start.iloc[indices]
    use=((target>=pd.Timestamp('2025-01-01',tz='Asia/Seoul'))&
         (target<pd.Timestamp('2026-01-01',tz='Asia/Seoul'))).to_numpy()
    indices=indices[use];P=P[use]
    frame=f.iloc[indices].reset_index(drop=True);X=weather.iloc[indices].reset_index(drop=True)
    eligible=np.zeros(len(frame),dtype=bool)
    for q in (1,2,3,4):
        a=pd.Timestamp(year=2025,month=q*3-2,day=1,tz='Asia/Seoul');b=a+pd.DateOffset(months=3)
        plants,_=eligible_plants(f,a)
        eligible|=((frame.target_start>=a)&(frame.target_start<b)&frame.scope_id.isin(plants)).to_numpy()
    selected,greedy=greedy_members(P,frame.generation_raw,frame.scope_id,np.flatnonzero(eligible),names)
    weights=np.array([greedy['weights'][names[i]] for i in selected])
    baseline=(P[:,selected]*weights).sum(axis=1)
    extra,audit=conditional_specialists(P,frame.generation_raw,frame.scope_id,frame.target_start,eligible,
        specialist_regimes(X),names,existing=selected,baseline=baseline)
    # Truth is used only to diagnose the existing pool's limitations. These
    # values are never model features, weights, selection criteria or scores.
    raw_pool=raw_convex_pool_diagnostics(P[eligible],frame.generation_raw.to_numpy()[eligible],
        frame.scope_id.to_numpy()[eligible],names)
    save_json(REPORT/'conditional_complement_diagnostic_2025.json',dict(
        diagnostic_only=True,selection_year=2025,uses_2026_labels=False,
        source_snapshot_sha256=read(ROOT/'data_ready.json')['snapshot_sha256'],
        global_greedy=greedy,conditional_extra_names=[names[i] for i in extra],conditional_audit=audit,
        raw_pool_hindsight_diagnostic=raw_pool))
    print(dict(global_members=greedy['selected'],conditional_extra_names=[names[i] for i in extra],
        diagnostic_only=True,year=2025,
        raw_convex_hindsight_lower_bound_pct=raw_pool['raw_convex_hull_wape_lower_bound_pct']),flush=True)


if __name__=='__main__':
    with threadpool_limits(limits=2):
        main()
