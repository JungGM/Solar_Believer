"""CPU Huber controls with and without a monotonic irradiance prior."""
import gc
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import lightgbm
from threadpoolctl import threadpool_limits

from scripts.solar_dataset import save_json
from scripts.solar_evaluation_cohort import evaluation_cohort
from scripts.solar_final_data import ROOT as SOURCE,read
from scripts.solar_monotone_expert import MonotonePhysicsExpert,input_columns,RADIATION_VARIABLES
from scripts.solar_validation import macro_wape
from scripts.solar_worker_lock import worker_lock

ROOT=Path('artifacts/jma_gfs_monotone_screen')
REPORT=Path('docs/reports/jma_gfs_monotone_screen')


def configurations():
    return [dict(name=f'일사{"단조" if constrained else "무제약"}_열효율_Huber_A{alpha}',family='lightgbm',
        monotone=constrained,alpha=alpha,leaves=31,iterations=500,constraint_method='basic')
        for alpha in (.9,.98) for constrained in (False,True)]


def direction_audit(model,X,plants):
    radiation=[c for c in X if c.startswith(('gfs1_','gfs2_')) and c.endswith(RADIATION_VARIABLES)]
    valid=(X.solar_elevation.to_numpy()>10)&X.gfs1_shortwave_radiation.between(20,1600).to_numpy()
    for c in radiation:valid&=(X[c].isna()|X[c].between(0,1800)).to_numpy()
    rows=np.flatnonzero(valid)
    rows=rows[np.linspace(0,len(rows)-1,min(256,len(rows)),dtype=int)] if len(rows) else rows
    if not len(rows):return dict(rows=0)
    before=X.iloc[rows];after=before.copy()
    for c in radiation:after[c]=after[c]*1.05
    first=model.predict(before,plants[rows]);second=model.predict(after,plants[rows])
    delta=second-first;tolerance=1e-6*np.maximum(first,1.)
    initial_features=model.matrix(before,plants[rows]);changed_features=model.matrix(after,plants[rows])
    columns=[model.columns.index(c) for c in model.radiation_columns]
    feature_delta=changed_features[:,columns]-initial_features[:,columns]
    finite=np.isfinite(feature_delta)
    return dict(rows=len(rows),input_change='all finite GFS 24/48h radiation components times 1.05; ambient weather, geometry and history fixed',
        violations_beyond_relative_1e_minus6=int((delta < -tolerance).sum()),
        decreasing_constrained_feature_cells=int(((feature_delta < -1e-6)&finite).sum()),
        minimum_prediction_delta_raw=float(delta.min()),accuracy_validation=False,
        interpretation='conditional response check, not a causal plant-operation certificate')


def main():
    ROOT.mkdir(parents=True,exist_ok=True);REPORT.mkdir(parents=True,exist_ok=True)
    ready=read(SOURCE/'data_ready.json');manifest=read(SOURCE/'snapshot/snapshot.json')
    if not ready.get('strict_generation_qc_passed') or ready['snapshot_sha256']!=manifest['sha256']:
        raise ValueError('Monotonic screen requires the approved frozen source')
    f=pd.read_parquet(SOURCE/'snapshot/dataset.parquet',columns=['scope_id','target_start','generation_raw'])
    if len(f)!=ready['rows'] or set(f.scope_id)&set(manifest['source_quality_exclusions']):
        raise ValueError('Monotonic screen source differs')
    X=pd.read_parquet(SOURCE/'features.parquet',columns=input_columns(pq.read_schema(SOURCE/'features.parquet').names))
    if len(X)!=len(f):raise ValueError('Monotonic screen weather rows differ')
    files=['scripts/solar_monotone_expert.py','scripts/screen_solar_monotone.py',
        'scripts/solar_weather_quality.py','scripts/solar_v11_features.py','scripts/solar_macro_models.py',
        'scripts/solar_loss_reliability.py','scripts/solar_evaluation_cohort.py']
    signature=hashlib.sha256(b''.join(Path(p).read_bytes() for p in files)+manifest['sha256'].encode()).hexdigest()
    y=f.generation_raw.to_numpy();plants=f.scope_id.to_numpy();times=f.target_start
    eligible,_=evaluation_cohort(f);specs=configurations();candidates=[]
    save_json(REPORT/'protocol.json',dict(source_signature=signature,snapshot_sha256=manifest['sha256'],
        approved_snapshot_rows=len(f),configurations=specs,compute='CPU, one computational thread',
        lightgbm_version=lightgbm.__version__,constraint_method='basic',
        selection_year=2025,embargo_hours=96,maximum_search_fit_rows=150000,
        final_model_created=False,primary_2026_score_not_used_for_selection=True,
        surrogate_loss='Huber for BOTH controls; LightGBM rejects monotonic regression_l1',
        physical_derivative='d[G*(1-.004*(T+G/(25+6.84*w)-25))]/dG = 1-.004*(T-25)-.008*G/(25+6.84*w)',
        derivative_valid_bounds=dict(ghi=[0,2000],ambient_temperature=[-80,65],wind=[0,120]),
        derivative_lower_bound=.2,physics_check_is_not_accuracy_validation=True,
        current_target_generation_is_not_an_input=True,source_data_changed=False))
    for spec in specs:
        key=hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()[:14];chunks=[]
        for q in (1,2,3,4):
            a=pd.Timestamp(year=2025,month=3*q-2,day=1,tz='Asia/Seoul');b=a+pd.DateOffset(months=3)
            valid=np.flatnonzero((times>=a)&(times<b));train=np.flatnonzero(times<a-pd.Timedelta(hours=96))
            path=ROOT/f'{key}_2025Q{q}.npz';cache=np.load(path) if path.exists() else None
            if cache is not None and str(cache['source'])==signature and np.array_equal(cache['indices'],valid):
                prediction=cache['predictions'];cache.close()
            else:
                if cache is not None:cache.close()
                model=MonotonePhysicsExpert(spec,threads=1,maximum_rows=150000).fit(
                    X.iloc[train],y[train],plants[train],times.iloc[train])
                prediction=model.predict(X.iloc[valid],plants[valid])
                if not np.isfinite(prediction).all() or (prediction<0).any():raise ValueError('Invalid physics predictions')
                audit=direction_audit(model,X.iloc[valid],plants[valid])
                if spec['monotone'] and (audit.get('violations_beyond_relative_1e_minus6',0) or
                    audit.get('decreasing_constrained_feature_cells',0)):
                    save_json(REPORT/f'direction_rejection_{key}_2025Q{q}.json',dict(spec=spec,
                        source_signature=signature,quarter=q,audit=audit,admitted=False))
                    raise ValueError('Constrained physical response failed')
                np.savez_compressed(path,indices=valid,predictions=prediction,source=signature)
                save_json(path.with_suffix('.json'),dict(spec=spec,source_signature=signature,training_rows=len(train),
                    fitted_rows=model.fitted_rows,training_end=model.training_end,training_device='CPU',
                    input_features=model.columns,positive_constraints=model.radiation_columns if spec['monotone'] else [],
                    conditional_response_check=audit))
                del model;gc.collect()
            chunks.append((valid,prediction));print(dict(stage='physics_prior_fold',name=spec['name'],quarter=q),flush=True)
        indices=np.concatenate([c[0] for c in chunks]);prediction=np.concatenate([c[1] for c in chunks]);use=eligible[indices]
        score=macro_wape(plants[indices][use],y[indices][use],prediction[use],times.iloc[indices[use]])
        candidates.append(dict(spec=spec,selection_wape_pct=score['macro_plant_wape_pct'],metrics=score))
        save_json(REPORT/'progress.json',dict(candidates=candidates,total=len(specs),source_signature=signature,
            selection_year=2025,final_model_created=False))
        print(dict(stage='physics_prior_candidate',name=spec['name'],selection_wape_pct=score['macro_plant_wape_pct']),flush=True)
    save_json(ROOT/'screen_complete.json',dict(source_signature=signature,candidates=candidates,final_model_created=False))


if __name__=='__main__':
    ROOT.mkdir(parents=True,exist_ok=True)
    with worker_lock(ROOT/'worker.lock'),threadpool_limits(limits=1):main()
