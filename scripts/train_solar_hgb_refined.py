"""Ablate the stalled absolute-loss histogram baseline before rejecting it."""
import gc
import hashlib
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from scripts.solar_dataset import save_json
from scripts.solar_diverse_experts import DiverseSolarExpert
from scripts.solar_evaluation_cohort import evaluation_cohort
from scripts.solar_final_data import ROOT,REPORT,read
from scripts.solar_validation import macro_wape
from scripts.train_solar_variety import load_numeric


def source_signature():
    return hashlib.sha256(Path(__file__).read_bytes()+Path("scripts/solar_diverse_experts.py").read_bytes()+
        Path("scripts/solar_loss_reliability.py").read_bytes()+
        (ROOT/"snapshot/snapshot.json").read_bytes()).hexdigest()


def main():
    from scripts.run_solar_bounded_matrix import BoundedMatrices
    bounded=BoundedMatrices(ROOT/"matrix_scratch")
    bounded.install()
    output=ROOT/"hgb_refined"
    output.mkdir(parents=True,exist_ok=True)
    f,X,scoring=load_numeric()
    y,plants,times=f.generation_raw.to_numpy(),f.scope_id.to_numpy(),f.target_start
    qualified,_=evaluation_cohort(f)
    signature=source_signature()
    specs=[dict(name=f"기상물리_HistGB_{loss}_L{leaves}_R{regularization}",family="hist_gradient_boosting",
        topic="all",features="compact",response="raw",loss=loss,leaves=leaves,reg_lambda=regularization)
        for loss,leaves,regularization in [("squared_error",31,10.),("squared_error",63,10.),
            ("absolute_error",31,0.),("absolute_error",63,0.)]]
    save_json(REPORT/"hgb_refinement_protocol.json",dict(configurations=specs,source_signature=signature,
        reason="Initial archived weighting run stalled; compare loss and regularization after training credibility correction",
        benchmark_year_not_used_to_select_changes=True,final_training_rows=len(f)))
    def fold(i,spec,year,q):
        path=output/f"expert{i}_{year}Q{q}.npz"
        a=pd.Timestamp(year=year,month=q*3-2,day=1,tz="Asia/Seoul")
        b=min(a+pd.DateOffset(months=3),pd.Timestamp("2026-11-01",tz="Asia/Seoul"))
        valid=np.flatnonzero((times>=a)&(times<b))
        if path.exists():
            cache=np.load(path)
            if str(cache["source"])==signature and np.array_equal(cache["indices"],valid):
                return valid,cache["predictions"]
        train=np.flatnonzero(times<a-pd.Timedelta(hours=96))
        model=DiverseSolarExpert(spec,threads=4,maximum_rows=150000).fit(X.iloc[train],y[train],plants[train],times.iloc[train])
        prediction=model.predict(X.iloc[valid],plants[valid])
        np.savez_compressed(path,indices=valid,predictions=prediction,source=signature)
        print(dict(stage="hgb_refined_fold",model=spec["name"],year=year,quarter=q),flush=True)
        del model
        gc.collect()
        return valid,prediction
    candidates=[]
    for i,spec in enumerate(specs):
        chunks=[fold(i,spec,2025,q) for q in (1,2,3,4)]
        indices=np.concatenate([v[0] for v in chunks])
        prediction=np.concatenate([v[1] for v in chunks])
        use=qualified[indices]
        score=macro_wape(plants[indices][use],y[indices][use],prediction[use],times.iloc[indices[use]])
        candidates.append(dict(index=i,spec=spec,selection_wape_pct=score["macro_plant_wape_pct"]))
        save_json(REPORT/"hgb_refinement_progress.json",dict(candidates=candidates,total=len(specs)))
    best=min(candidates,key=lambda v:v["selection_wape_pct"])
    selected=[best] if best["selection_wape_pct"]<40 else []
    save_json(REPORT/"hgb_refinement_selection.json",dict(selected=selected,candidates=candidates,decision_uses_only_2025=True))
    indices=np.concatenate([np.flatnonzero((times>=pd.Timestamp(year=year,month=q*3-2,day=1,tz="Asia/Seoul"))&
        (times<min(pd.Timestamp(year=year,month=q*3-2,day=1,tz="Asia/Seoul")+pd.DateOffset(months=3),
            pd.Timestamp("2026-11-01",tz="Asia/Seoul")))) for year in (2025,2026) for q in (1,2,3,4)])
    prediction=np.empty((len(indices),0))
    if selected:
        chunks=[fold(best["index"],best["spec"],year,q) for year in (2025,2026) for q in (1,2,3,4)]
        np.testing.assert_array_equal(indices,np.concatenate([p[0] for p in chunks]))
        prediction=np.concatenate([p[1] for p in chunks])[:,None]
        use=scoring[indices]
        score=macro_wape(plants[indices][use],y[indices][use],prediction[use,0],times.iloc[indices[use]])
        save_json(REPORT/"hgb_refined_evaluation.json",dict(models={best["spec"]["name"]:score}))
        model=DiverseSolarExpert(best["spec"],threads=4,maximum_rows=0).fit(X,y,plants,times)
        if model.fitted_rows!=len(f):
            raise ValueError("Histogram expert omitted fresh labels")
        path=output/"full_expert0.joblib"
        joblib.dump(model,path,compress=3)
        save_json(path.with_suffix(".json"),dict(spec=best["spec"],source_signature=signature,training_rows=len(f),
            fitted_rows=model.fitted_rows,sha256=hashlib.file_digest(path.open("rb"),"sha256").hexdigest()))
    np.savez_compressed(output/"selected_oof.npz",indices=indices,predictions=prediction)
    save_json(output/"experts_complete.json",dict(selected=selected,source_signature=signature,full_training_rows=len(f)))


def run_locked():
    from scripts.solar_worker_lock import worker_lock
    with worker_lock(ROOT/"hgb_refined/training.lock"):
        marker=ROOT/"hgb_refined/experts_complete.json"
        if marker.exists():
            saved=read(marker)
            if (saved.get('source_signature')==source_signature() and
                saved.get('full_training_rows')==read(ROOT/'data_ready.json')['rows']):
                print(dict(stage='hgb_already_completed_same_snapshot'),flush=True)
                return
        with threadpool_limits(limits=4):
            main()


if __name__=="__main__":
    run_locked()
