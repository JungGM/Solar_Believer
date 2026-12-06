"""Reproduce a rejected prototype's direction check without altering studies."""
import argparse
import json
from pathlib import Path

import joblib
import lightgbm
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from threadpoolctl import threadpool_limits

from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT
from scripts.solar_monotone_expert import MonotonePhysicsExpert,input_columns,RADIATION_VARIABLES
from scripts.screen_solar_monotone import configurations,direction_audit


def main(method='advanced'):
    f=pd.read_parquet(ROOT/'snapshot/dataset.parquet',columns=['scope_id','target_start','generation_raw'])
    X=pd.read_parquet(ROOT/'features.parquet',columns=input_columns(pq.read_schema(ROOT/'features.parquet').names))
    a=pd.Timestamp('2025-01-01',tz='Asia/Seoul');b=a+pd.DateOffset(months=3)
    train=np.flatnonzero(f.target_start<a-pd.Timedelta(hours=96));valid=np.flatnonzero((f.target_start>=a)&(f.target_start<b))
    spec=dict(configurations()[1],constraint_method=method)
    plants=f.scope_id.to_numpy();model=MonotonePhysicsExpert(spec,threads=1,maximum_rows=150000).fit(
        X.iloc[train],f.generation_raw.to_numpy()[train],plants[train],f.target_start.iloc[train])
    out=Path('artifacts/jma_gfs_monotone_screen/direction_debug')/method;out.mkdir(parents=True,exist_ok=True)
    joblib.dump(model,out/'rejected_prototype.joblib',compress=3)
    query=X.iloc[valid];ps=plants[valid]
    audit=direction_audit(model,query,ps)
    radiation=[c for c in query if c.startswith(('gfs1_','gfs2_')) and c.endswith(RADIATION_VARIABLES)]
    good=(query.solar_elevation.to_numpy()>10)&query.gfs1_shortwave_radiation.between(20,1600).to_numpy()
    for c in radiation:good&=(query[c].isna()|query[c].between(0,1800)).to_numpy()
    rows=np.flatnonzero(good);rows=rows[np.linspace(0,len(rows)-1,min(256,len(rows)),dtype=int)]
    first=query.iloc[rows];after=first.copy()
    for c in radiation:after[c]=after[c]*1.05
    A=model.matrix(first,ps[rows]);B=model.matrix(after,ps[rows]);delta=B-A
    changes=[]
    for j,c in enumerate(model.columns):
        finite=np.isfinite(delta[:,j]);changed=((np.abs(delta[:,j])>1e-8)&finite)| (np.isfinite(A[:,j])!=np.isfinite(B[:,j]))
        if changed.any():changes.append(dict(name=c,constrained=c in model.radiation_columns,
            minimum_delta=float(np.nanmin(delta[:,j])) if finite.any() else None,
            decreased_cells=int(((delta[:,j]<-1e-6)&finite).sum()),missing_pattern_changes=int((np.isfinite(A[:,j])!=np.isfinite(B[:,j])).sum())))
    pred1=model.predict(first,ps[rows]);pred2=model.predict(after,ps[rows]);violations=np.flatnonzero(pred2<pred1-1e-6*np.maximum(pred1,1))
    result=dict(audit=audit,changed_features=changes,constraint_method=method,lightgbm_version=lightgbm.__version__,
        library_constraints=model.model.get_params().get('monotone_constraints'),
        model_features=model.columns,violations=[dict(scope_id=ps[rows[i]],target_start=f.target_start.iloc[valid[rows[i]]],
            before=float(pred1[i]),after=float(pred2[i])) for i in violations],
        scope='rejected CPU prototype diagnostic; no primary scores or active studies modified')
    save_json(Path(f'docs/reports/jma_gfs_monotone_screen/direction_failure_diagnostic_{method}.json'),result)
    print(json.dumps(dict(audit=audit,changed_features=changes,violation_count=len(violations)),ensure_ascii=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--method',choices=('basic','intermediate','advanced'),default='advanced')
    args=parser.parse_args()
    with threadpool_limits(limits=1):main(args.method)
