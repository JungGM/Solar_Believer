"""Broad fresh-data model-family comparison with separate within-family tuning."""
import argparse
import gc
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from threadpoolctl import threadpool_limits

from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT,REPORT,load,build_bank,read
from scripts.solar_evaluation_cohort import evaluation_cohort
from scripts.solar_validation import macro_wape


def load_numeric():
    ready=read(ROOT/"data_ready.json")
    manifest=read(ROOT/"snapshot/snapshot.json")
    if not ready.get("strict_generation_qc_passed") or ready["snapshot_sha256"]!=manifest["sha256"]:
        raise ValueError("Strict source QC must finish before training")
    f=pd.read_parquet(ROOT/"snapshot/dataset.parquet",columns=["scope_id","target_start","generation_raw"])
    if set(f.scope_id)&set(manifest["source_quality_exclusions"]):
        raise ValueError("Excluded plant reached numeric training")
    names=[c for c in pq.read_schema(ROOT/"features.parquet").names if not c.startswith("plant_")]
    X=pd.read_parquet(ROOT/"features.parquet",columns=names)
    reference=pd.read_parquet(ROOT/"benchmark_reference.parquet")
    keys=["scope_id","target_start"]
    joined=reference[keys+["generation_raw","evaluation_eligible"]].merge(f.reset_index(names="fresh_index"),
        on=keys,suffixes=("_old","_new"),validate="one_to_one")
    if len(joined)!=len(reference) or len(f)!=len(X):
        raise ValueError("Fresh benchmark coverage changed")
    np.testing.assert_allclose(joined.generation_raw_old,joined.generation_raw_new,rtol=1e-12,atol=1e-9)
    scoring=np.zeros(len(f),dtype=bool)
    scoring[joined.fresh_index]=joined.evaluation_eligible
    return f,X,scoring


def configurations(kind):
    if kind=="dl":
        return [dict(name=f"전체기상_24시간문맥_{architecture.upper()}_W{width}",architecture=architecture,
            features="full" if architecture in {"mlp","resnet"} else "compact",width=width,dropout=.1,
            learning_rate=.001,weight_decay=.01,response="clear_ratio",loss="l1",epochs=12,full_epochs=8,
            seed=20261205) for architecture in ("gru","tcn","mlp","resnet")
            for width in ((128,256) if architecture in {"mlp","resnet"} else (64,128))]
    return [dict(name=f"물리기상_새학습_{family}_{parameter}{value}",family=family,topic="all",response="raw",
        features="full" if family in {"xgboost","catboost"} else "compact",**{parameter:value})
        for family,parameter,values in [("xgboost","depth",(4,7)),("catboost","depth",(5,7)),
            ("extra_trees","depth",(12,18)),("random_forest","depth",(10,16)),
            ("hist_gradient_boosting","leaves",(31,63))] for value in values]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind",choices=["ml","dl"],required=True)
    args=parser.parse_args()
    kind=args.kind
    output=ROOT/("architectures" if kind=="dl" else "variety_ml")
    output.mkdir(parents=True,exist_ok=True)
    if kind=="dl":
        import torch_directml
        import scripts.train_solar_patch_final as trainer
        from scripts.solar_architecture_models import SolarArchitectureExpert
        trainer.PatchSolarExpert=SolarArchitectureExpert
        trainer.OUT=output
        device=torch_directml.device(next(i for i in range(torch_directml.device_count())
            if "RX 5500" in torch_directml.device_name(i)))
        f,X,scoring,_=load()
        bank=build_bank()
        def fit(spec,rows,full=False):
            return trainer.fit(spec,X.iloc[rows],y[rows],plants[rows],times.iloc[rows],bank,device,full=full)
    else:
        from scripts.solar_diverse_experts import DiverseSolarExpert
        f,X,scoring=load_numeric()
        def fit(spec,rows,full=False):
            return DiverseSolarExpert(spec,threads=4,maximum_rows=0 if full else 150000).fit(
                X.iloc[rows],y[rows],plants[rows],times.iloc[rows])
    y,plants,times=f.generation_raw.to_numpy(),f.scope_id.to_numpy(),f.target_start
    eligible,_=evaluation_cohort(f)
    specs=configurations(kind)
    paths=[Path(__file__),Path("scripts/solar_architecture_models.py" if kind=="dl" else "scripts/solar_diverse_experts.py"),
        Path("scripts/solar_loss_reliability.py"),ROOT/"snapshot/snapshot.json"]
    if kind=="dl":
        paths += [Path("scripts/train_solar_patch_final.py"),Path("scripts/solar_patch_transformer.py")]
    signature=hashlib.sha256(b"".join(p.read_bytes() for p in paths)).hexdigest()
    save_json(REPORT/f"variety_{kind}_protocol.json",dict(configurations=specs,source_signature=signature,
        selection_year=2025,common_evaluation_year=2026,final_training_rows=len(f),final_subsampling=False,
        minimum_label_lag_hours=96,tuning="two predeclared capacities per family; select within family using 2025 four seasons",
        neural_device="AMD RX 5500 DirectML" if kind=="dl" else None,
        cpu_families="NVIDIA CUDA-only training is not claimed as AMD GPU training" if kind=="ml" else None,
        training_only_credibility="min(positive-generation training days/90,1); scoring unchanged"))
    def key(spec):
        return hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()[:14]
    def fold(spec,year,q):
        path=output/f"{key(spec)}_{year}Q{q}.npz"
        a=pd.Timestamp(year=year,month=q*3-2,day=1,tz="Asia/Seoul")
        b=min(a+pd.DateOffset(months=3),pd.Timestamp("2026-11-01",tz="Asia/Seoul"))
        valid=np.flatnonzero((times>=a)&(times<b))
        if path.exists():
            cache=np.load(path)
            if str(cache["source"])==signature and np.array_equal(cache["indices"],valid):
                return valid,cache["predictions"]
        train=np.flatnonzero(times<a-pd.Timedelta(hours=96))
        expert=fit(spec,train)
        prediction=expert.predict(X.iloc[valid],plants[valid])
        if not np.isfinite(prediction).all() or (prediction<0).any():
            raise ValueError("Invalid candidate output")
        np.savez_compressed(path,indices=valid,predictions=prediction,source=signature)
        save_json(path.with_suffix(".json"),dict(spec=spec,source_signature=signature,training_rows=len(train),
            fitted_rows=expert.fitted_rows,training_end=expert.training_end,scored_backend="exported CPU inference"))
        print(dict(stage="variety_fold",kind=kind,model=spec["name"],year=year,quarter=q),flush=True)
        del expert
        gc.collect()
        return valid,prediction
    candidates=[]
    for spec in specs:
        chunks=[fold(spec,2025,q) for q in (1,2,3,4)]
        indices=np.concatenate([v[0] for v in chunks])
        prediction=np.concatenate([v[1] for v in chunks])
        keep=eligible[indices]
        score=macro_wape(plants[indices][keep],y[indices][keep],prediction[keep],times.iloc[indices[keep]])
        candidates.append(dict(spec=spec,selection_wape_pct=score["macro_plant_wape_pct"]))
        save_json(REPORT/f"variety_{kind}_progress.json",dict(candidates=candidates,total=len(specs)))
        print(dict(stage="variety_candidate",kind=kind,**candidates[-1]),flush=True)
    candidates.sort(key=lambda v:v["selection_wape_pct"])
    reference=candidates[0]["selection_wape_pct"]
    peer=REPORT/("patch_selection.json" if kind=="dl" else "tree_selection.json")
    if peer.exists():
        reference=min(reference,min(v["selection_wape_pct"] for v in read(peer)["selected"]))
    selected=[]
    families=set()
    for candidate in candidates:
        family=candidate["spec"].get("architecture",candidate["spec"].get("family"))
        if family not in families and candidate["selection_wape_pct"]<=min(40.,reference*1.3):
            selected.append(candidate)
            families.add(family)
    save_json(REPORT/f"variety_{kind}_selection.json",dict(selected=selected,candidates=candidates,
        admission_wape_pct=min(40.,reference*1.3),decision_uses_only_2025=True))
    columns=[]
    metrics={}
    indices=np.concatenate([np.flatnonzero((times>=pd.Timestamp(year=year,month=q*3-2,day=1,tz="Asia/Seoul"))&
        (times<min(pd.Timestamp(year=year,month=q*3-2,day=1,tz="Asia/Seoul")+pd.DateOffset(months=3),
            pd.Timestamp("2026-11-01",tz="Asia/Seoul")))) for year in (2025,2026) for q in (1,2,3,4)])
    for i,candidate in enumerate(selected):
        parts=[fold(candidate["spec"],year,q) for year in (2025,2026) for q in (1,2,3,4)]
        actual_indices=np.concatenate([p[0] for p in parts])
        np.testing.assert_array_equal(indices,actual_indices)
        prediction=np.concatenate([p[1] for p in parts])
        columns.append(prediction)
        keep=scoring[indices]
        metrics[candidate["spec"]["name"]]=macro_wape(plants[indices][keep],y[indices][keep],prediction[keep],times.iloc[indices[keep]])
        receipt=output/f"full_expert{i}.json"
        if receipt.exists() and read(receipt).get("source_signature")==signature:
            continue
        expert=fit(candidate["spec"],np.arange(len(f)),full=True)
        if expert.fitted_rows!=len(f):
            raise ValueError("Final family expert omitted fresh labels")
        path=output/f"full_expert{i}.joblib"
        joblib.dump(expert,path,compress=3)
        save_json(receipt,dict(spec=candidate["spec"],source_signature=signature,training_rows=len(f),
            fitted_rows=expert.fitted_rows,sha256=hashlib.file_digest(path.open("rb"),"sha256").hexdigest()))
        del expert
        gc.collect()
    np.savez_compressed(output/"selected_oof.npz",indices=indices,
        predictions=np.column_stack(columns) if columns else np.empty((len(indices),0)))
    save_json(REPORT/f"variety_{kind}_individual_evaluation.json",dict(models=metrics,scored_rows=int(scoring.sum())))
    save_json(output/"experts_complete.json",dict(selected=selected,source_signature=signature,full_training_rows=len(f)))


if __name__=="__main__":
    with threadpool_limits(limits=4):
        main()
