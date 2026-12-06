"""Small CPU-only chronological analogue screen beside Ver11 GPU training."""
import argparse
import gc
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from threadpoolctl import threadpool_limits

from scripts.solar_analogue_expert import WeatherAnalogueExpert, INPUT_COLUMNS
from scripts.solar_dataset import save_json
from scripts.solar_evaluation_cohort import evaluation_cohort
from scripts.solar_final_data import ROOT as SOURCE, read
from scripts.solar_validation import macro_wape
from scripts.solar_worker_lock import worker_lock

ROOT=Path('artifacts/jma_gfs_analogue_screen')
REPORT=Path('docs/reports/jma_gfs_analogue_screen')


def configurations():
    return [dict(name=name,family='weather_analogue',features=features,response=response,
        aggregation=aggregation,neighbors=64,half_life=365.) for name,features,response,aggregation in (
        ('전체기상_과거유사사례_중앙값_KNN64','full','adaptive','median'),
        ('구름일사_과거유사사례_중앙값_KNN64','radiation','adaptive','median'),
        ('전체기상_과거유사사례_평균_KNN64','full','adaptive','mean'),
        ('청천비율_과거유사사례_중앙값_KNN64','full','adaptive_clear_ratio','median'))]


def main(dense=False):
    global ROOT,REPORT
    maximum_rows=100000
    specs=configurations()
    parent_selection=None
    if dense:
        parent=read(REPORT/'progress.json')
        if len(parent['candidates'])!=parent['total']:
            raise ValueError('Finish all sampled analogue trials before dense follow-up')
        parent_selection=dict(source_signature=parent['source_signature'],selection_year=2025,
            candidates=parent['candidates'])
        specs=[dict(v['spec'],name=v['spec']['name']+'_과거전량') for v in sorted(
            parent['candidates'],key=lambda v:v['selection_wape_pct'])[:2]]
        ROOT=ROOT.with_name('jma_gfs_analogue_dense_screen')
        REPORT=REPORT.with_name('jma_gfs_analogue_dense_screen')
        maximum_rows=0
    ROOT.mkdir(parents=True,exist_ok=True);REPORT.mkdir(parents=True,exist_ok=True)
    ready=read(SOURCE/'data_ready.json');manifest=read(SOURCE/'snapshot/snapshot.json')
    if not ready.get('strict_generation_qc_passed') or ready['snapshot_sha256']!=manifest['sha256']:
        raise ValueError('Analogue screen requires the approved frozen snapshot')
    f=pd.read_parquet(SOURCE/'snapshot/dataset.parquet',columns=['scope_id','target_start','generation_raw'])
    if len(f)!=ready['rows'] or set(f.scope_id)&set(manifest['source_quality_exclusions']):
        raise ValueError('Analogue screen source contract differs')
    columns=[c for c in INPUT_COLUMNS if c in pq.read_schema(SOURCE/'features.parquet').names]
    X=pd.read_parquet(SOURCE/'features.parquet',columns=columns)
    if len(X)!=len(f):raise ValueError('Analogue weather/label alignment differs')
    files=['scripts/solar_analogue_expert.py','scripts/screen_solar_analogues.py',
        'scripts/solar_weather_quality.py','scripts/solar_v11_features.py','scripts/solar_macro_models.py']
    signature=hashlib.sha256(b''.join(Path(p).read_bytes() for p in files)+manifest['sha256'].encode()+
        json.dumps(dict(configurations=specs,maximum_rows=maximum_rows),sort_keys=True).encode()).hexdigest()
    y=f.generation_raw.to_numpy();plants=f.scope_id.to_numpy();times=f.target_start
    eligible,_=evaluation_cohort(f)
    candidates=[]
    save_json(REPORT/'protocol.json',dict(source_signature=signature,snapshot_sha256=manifest['sha256'],
        approved_snapshot_rows=len(f),approved_plants=f.scope_id.nunique(),configurations=specs,
        compute='CPU only, one computational thread; independent of Ver11 GPU workers',
        evaluation_year=2025,embargo_hours=96,maximum_search_fit_rows=maximum_rows or None,
        search_fit_uses_all_past_rows=dense,parent_selection=parent_selection,
        final_model_created=False,primary_2026_score_not_used_for_selection=True,
        method='plant-specific nearest historical weather/solar states, missing masks, distance and recency weights, adaptive past-p99 output scale',
        future_current_generation_input=False,source_weather_or_labels_changed=False))
    for spec in specs:
        key=hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()[:14]
        chunks=[]
        for q in (1,2,3,4):
            a=pd.Timestamp(year=2025,month=3*q-2,day=1,tz='Asia/Seoul');b=a+pd.DateOffset(months=3)
            valid=np.flatnonzero((times>=a)&(times<b));train=np.flatnonzero(times<a-pd.Timedelta(hours=96))
            path=ROOT/f'{key}_2025Q{q}.npz'
            cache=np.load(path) if path.exists() else None
            if cache is not None and str(cache['source'])==signature and np.array_equal(cache['indices'],valid):
                predictions=cache['predictions'];cache.close()
            else:
                if cache is not None:cache.close()
                model=WeatherAnalogueExpert(spec,threads=1,maximum_rows=maximum_rows).fit(
                    X.iloc[train],y[train],plants[train],times.iloc[train])
                if dense and model.fitted_rows!=len(train):raise ValueError('Dense analogue fit omitted past rows')
                predictions=model.predict(X.iloc[valid],plants[valid])
                if not np.isfinite(predictions).all() or (predictions<0).any():raise ValueError('Invalid analogue predictions')
                np.savez_compressed(path,indices=valid,predictions=predictions,source=signature)
                save_json(path.with_suffix('.json'),dict(spec=spec,source_signature=signature,
                    training_rows=len(train),fitted_rows=model.fitted_rows,training_end=model.training_end,
                    target_start=a,target_end_exclusive=b,input_features=model.columns))
                del model;gc.collect()
            chunks.append((valid,predictions))
            print(dict(stage='analogue_screen_fold',name=spec['name'],year=2025,quarter=q),flush=True)
        indices=np.concatenate([c[0] for c in chunks]);predictions=np.concatenate([c[1] for c in chunks])
        use=eligible[indices]
        score=macro_wape(plants[indices][use],y[indices][use],predictions[use],times.iloc[indices[use]])
        candidates.append(dict(spec=spec,selection_wape_pct=score['macro_plant_wape_pct'],metrics=score))
        save_json(REPORT/'progress.json',dict(candidates=candidates,total=len(specs),source_signature=signature,
            selected_year=2025,final_model_created=False))
        print(dict(stage='analogue_screen_candidate',name=spec['name'],selection_wape_pct=score['macro_plant_wape_pct']),flush=True)
    save_json(ROOT/'screen_complete.json',dict(source_signature=signature,candidates=candidates,
        final_model_created=False,scope='2025 chronological development screening only'))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--dense',action='store_true')
    args=parser.parse_args()
    ROOT.mkdir(parents=True,exist_ok=True)
    lock_root=ROOT.with_name('jma_gfs_analogue_dense_screen') if args.dense else ROOT
    lock_root.mkdir(parents=True,exist_ok=True)
    with worker_lock(lock_root/'worker.lock'),threadpool_limits(limits=1):main(dense=args.dense)
