"""Fresh compact/full feature ablations with model-specific tree tuning."""
import gc
import hashlib
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from scripts.solar_compact_expert import CompactPhysicalExpert
from scripts.solar_dataset import save_json
from scripts.solar_evaluation_cohort import evaluation_cohort
from scripts.solar_final_data import ROOT,REPORT,load,read
from scripts.solar_validation import macro_wape

OUT=ROOT/"trees"


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    f,X,scoring,_=load()
    y,plants,times=f.generation_raw.to_numpy(),f.scope_id.to_numpy(),f.target_start
    eligible,_=evaluation_cohort(f)
    specs=[dict(leaves=k,features="compact") for k in (63,127,255)]
    specs += [dict(leaves=127,features="full"),dict(leaves=127,learning_rate=.02,iterations=1000),
        dict(leaves=127,reg_lambda=30.,min_leaf=150),dict(leaves=127,quantile=.35),dict(leaves=127,quantile=.65)]
    specs=[dict(family="lightgbm",topic="all",iterations=600,response="raw",**s,
        name=f"물리기본특성_새학습_LightGBM_{i}") if "iterations" not in s else
        dict(family="lightgbm",topic="all",response="raw",**s,name=f"물리기본특성_새학습_LightGBM_{i}")
        for i,s in enumerate(specs)]
    digest=hashlib.sha256(Path(__file__).read_bytes()+Path("scripts/solar_compact_expert.py").read_bytes()+
        Path("scripts/solar_loss_reliability.py").read_bytes()+
        Path("scripts/solar_physical_experts.py").read_bytes()+(ROOT/"snapshot/snapshot.json").read_bytes()).hexdigest()
    save_json(REPORT/"tree_protocol.json",dict(configurations=specs,source_signature=digest,
        full_training_rows=len(f),final_training_subsampling=False,selection_year=2025,
        common_evaluation_year=2026,minimum_label_lag_hours=96,old_predictions_as_inputs=False,
        training_only_credibility="min(positive-generation training days/90,1); scoring unchanged"))
    def fold(spec,year,q):
        path=OUT/f"{spec['name']}_{year}Q{q}.npz"
        a=pd.Timestamp(year=year,month=q*3-2,day=1,tz="Asia/Seoul")
        b=min(a+pd.DateOffset(months=3),pd.Timestamp("2026-11-01",tz="Asia/Seoul"))
        valid=np.flatnonzero((times>=a)&(times<b))
        if path.exists():
            cache=np.load(path)
            if str(cache["source"])==digest and np.array_equal(cache["indices"],valid):
                return valid,cache["predictions"]
        train=np.flatnonzero(times<a-pd.Timedelta(hours=96))
        expert=CompactPhysicalExpert(spec,threads=4,maximum_rows=200000).fit(X.iloc[train],y[train],plants[train],times.iloc[train])
        values=expert.predict(X.iloc[valid],plants[valid])
        np.savez_compressed(path,indices=valid,predictions=values,source=digest)
        save_json(path.with_suffix(".json"),dict(spec=spec,training_rows=len(train),fitted_rows=expert.fitted_rows,
            training_end=expert.training_end,features=expert.columns,source_signature=digest))
        print(dict(stage="tree_fold",model=spec["name"],year=year,quarter=q),flush=True)
        del expert
        gc.collect()
        return valid,values
    candidates=[]
    for spec in specs:
        parts=[fold(spec,2025,q) for q in (1,2,3,4)]
        indices=np.concatenate([v[0] for v in parts])
        pred=np.concatenate([v[1] for v in parts])
        use=eligible[indices]
        score=macro_wape(plants[indices][use],y[indices][use],pred[use],times.iloc[indices[use]])
        candidates.append(dict(spec=spec,selection_wape_pct=score["macro_plant_wape_pct"]))
        save_json(REPORT/"tree_search_progress.json",dict(candidates=candidates,total=len(specs)))
        print(dict(stage="tree_candidate",**candidates[-1]),flush=True)
    candidates.sort(key=lambda item:item["selection_wape_pct"])
    selected=candidates[:3]
    for quantile in (.35,.65):
        value=next(v for v in candidates if v["spec"].get("quantile")==quantile)
        if value not in selected and value["selection_wape_pct"]<=candidates[0]["selection_wape_pct"]*1.25:
            selected.append(value)
    save_json(REPORT/"tree_selection.json",dict(selected=selected,candidates=candidates,decision_uses_only_2025=True))
    predictions=[]
    metrics={}
    for j,item in enumerate(selected):
        parts=[fold(item["spec"],year,q) for year in (2025,2026) for q in (1,2,3,4)]
        indices=np.concatenate([v[0] for v in parts])
        pred=np.concatenate([v[1] for v in parts])
        predictions.append(pred)
        use=scoring[indices]
        metrics[item["spec"]["name"]]=macro_wape(plants[indices][use],y[indices][use],pred[use],times.iloc[indices[use]])
        receipt=OUT/f"full_expert{j}.json"
        if receipt.exists() and read(receipt).get("source_signature")==digest:
            continue
        expert=CompactPhysicalExpert(item["spec"],threads=4,maximum_rows=0).fit(X,y,plants,times)
        if expert.fitted_rows!=len(f):
            raise ValueError("Final tree omitted rows")
        path=OUT/f"full_expert{j}.joblib"
        joblib.dump(expert,path,compress=3)
        save_json(receipt,dict(spec=item["spec"],training_rows=len(f),fitted_rows=expert.fitted_rows,
            source_signature=digest,sha256=hashlib.file_digest(path.open("rb"),"sha256").hexdigest()))
        del expert
        gc.collect()
    np.savez_compressed(OUT/"selected_oof.npz",indices=indices,predictions=np.column_stack(predictions))
    save_json(REPORT/"tree_individual_evaluation.json",dict(models=metrics,scored_rows=int(scoring.sum())))
    save_json(OUT/"experts_complete.json",dict(selected=selected,source_signature=digest,full_training_rows=len(f)))


if __name__=="__main__":
    with threadpool_limits(limits=4):
        main()
