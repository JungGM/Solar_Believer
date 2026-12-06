"""Check analogue signed-error niches against actual past meta predictions."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from scripts.solar_analogue_expert import INPUT_COLUMNS
from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT, read
from scripts.solar_specialist_selection import specialist_regimes, conditional_specialists
from scripts.solar_validation import macro_wape


def main(folders=('jma_gfs_analogue_screen','jma_gfs_analogue_dense_screen'),report_folder='jma_gfs_analogue_screen'):
    base=np.load(ROOT/'ensemble_oof/Ver10_2.npz')
    digest=hashlib.file_digest((ROOT/'Ver10_2.joblib').open('rb'),'sha256').hexdigest()
    snapshot=read(ROOT/'data_ready.json')['snapshot_sha256']
    if str(base['base_artifact_sha256'])!=digest or str(base['snapshot_sha256'])!=snapshot:
        raise ValueError('Past ensemble replay changed')
    f=pd.read_parquet(ROOT/'snapshot/dataset.parquet',columns=['scope_id','target_start','generation_raw'])
    indices=base['indices'];times=f.target_start.iloc[indices]
    own=(base['evaluation_eligible']&(times>=pd.Timestamp('2025-04-01',tz='Asia/Seoul')).to_numpy()&
         (times<pd.Timestamp('2026-01-01',tz='Asia/Seoul')).to_numpy())
    rows=indices[own]
    frame=f.iloc[rows].reset_index(drop=True)
    X=pd.read_parquet(ROOT/'features.parquet',columns=INPUT_COLUMNS).iloc[rows].reset_index(drop=True)
    names=['Ver10_2_과거OOF기본결합']
    values=[base['predictions'][own]];sources=[]
    for folder in folders:
        directory=Path('artifacts')/folder;report=Path('docs/reports')/folder
        if not (directory/'screen_complete.json').exists():raise ValueError('Finish all candidate screens first')
        protocol=read(report/'protocol.json')
        if protocol['snapshot_sha256']!=snapshot:raise ValueError('Analogue snapshot differs')
        for spec in protocol['configurations']:
            key=hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()[:14]
            prediction=np.full(len(f),np.nan)
            for quarter in (1,2,3,4):
                cached=np.load(directory/f'{key}_2025Q{quarter}.npz')
                if str(cached['source'])!=protocol['source_signature']:raise ValueError('Analogue source cache differs')
                prediction[cached['indices']]=cached['predictions']
            current=prediction[rows]
            if not np.isfinite(current).all():raise ValueError('Analogue does not cover paired past rows')
            names.append(spec['name']);values.append(current)
            sources.append(dict(name=spec['name'],family=spec.get('family'),source_signature=protocol['source_signature'],
                all_past_fit_rows=protocol.get('search_fit_uses_all_past_rows',False)))
    P=np.column_stack(values);y=frame.generation_raw.to_numpy();plants=frame.scope_id.to_numpy()
    selected,audit=conditional_specialists(P,y,plants,frame.target_start,np.ones(len(frame),bool),
        specialist_regimes(X),names,existing=[0],baseline=P[:,0])
    global_blends=[]
    for j in range(1,len(names)):
        trials=[dict(strength=alpha,wape_pct=macro_wape(plants,y,
            (1-alpha)*P[:,0]+alpha*P[:,j])['macro_plant_wape_pct'])
            for alpha in (0.,.05,.1,.2,.35,.5,1.)]
        global_blends.append(dict(name=names[j],trials=trials,best=min(trials,key=lambda v:v['wape_pct'])))
    output=dict(scope='2025 April-December development selection evidence only; not 2026 final accuracy',
        snapshot_sha256=snapshot,base_artifact_sha256=digest,paired_rows=len(frame),
        current_target_labels_used_for_inference=False,source_data_or_primary_cohort_changed=False,
        sources=sources,admitted_as_possible_specialists=[names[j] for j in selected],conditional_audit=audit,
        global_blend_screen=global_blends,global_blend_weights_fitted_on_same_2025_selection_rows=True,
        individual_metrics={name:macro_wape(plants,y,P[:,j],frame.target_start) for j,name in enumerate(names)})
    save_json(Path('docs/reports')/report_folder/'conditional_complement_audit.json',output)
    print(dict(stage='analogue_complement_audit',paired_rows=len(frame),
        admitted_as_possible_specialists=output['admitted_as_possible_specialists'],
        global_blend_best={v['name']:v['best'] for v in global_blends},
        individual_wape_pct={k:v['macro_plant_wape_pct'] for k,v in output['individual_metrics'].items()}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--study',choices=('analogue','monotone'),default='analogue')
    args=parser.parse_args()
    with threadpool_limits(limits=1):
        if args.study=='monotone':main(('jma_gfs_monotone_screen',),'jma_gfs_monotone_screen')
        else:main()
