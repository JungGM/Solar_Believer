"""Fresh-data, sequential beam tuning of patch Transformer solar experts."""
import gc
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import torch
import torch_directml

from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT, REPORT, load, build_bank, read
from scripts.solar_neural_models import PortableAdamW
from scripts.solar_patch_transformer import PatchSolarExpert
from scripts.solar_validation import macro_wape
from scripts.train_solar_neural import balanced


OUT=ROOT/"patch"


def identity(spec):
    return hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()[:14]


def fit(spec,X,y,plants,times,bank,device,maximum=100000,full=False):
    torch.set_num_threads(2)
    torch.manual_seed(spec.get("seed",20261205))
    expert=PatchSolarExpert(spec,bank).prepare(X,y,plants,times,
        balanced(np.arange(len(y)),plants,50000))
    chosen=balanced(np.arange(len(y)),plants,0 if full else maximum)
    cache=OUT/"arrays"
    cache.mkdir(parents=True,exist_ok=True)
    shapes=[(len(chosen),24,26),(len(chosen),expert.static_count),(len(chosen),),(len(chosen),)]
    arrays=[np.lib.format.open_memmap(cache/f"array{i}.npy",mode="w+",shape=s,
        dtype="int64" if i==2 else "float32") for i,s in enumerate(shapes)]
    for a in range(0,len(chosen),8192):
        rows=chosen[a:a+8192]
        for dest,source in zip(arrays,expert.arrays(X.iloc[rows],plants[rows])):
            dest[a:a+len(rows)]=source
    for array in arrays:
        array.flush()
    scale=np.array([expert.scales[p] for p in plants[chosen]])
    factor=expert.factor(X.iloc[chosen])
    target=(y[chosen]/scale/factor).astype("float32")
    # Exact equal-plant WAPE weighting in raw output space (on sampled rows).
    totals=pd.Series(y[chosen]/scale).groupby(plants[chosen]).sum().to_dict()
    weights=np.array([factor[i]/totals[p] if totals[p]>0 else 0.
        for i,p in enumerate(plants[chosen])],dtype="float32")
    from scripts.solar_loss_reliability import plant_loss_reliability
    expert.loss_reliability=plant_loss_reliability(plants,y,times)
    weights*=np.array([expert.loss_reliability[p] for p in plants[chosen]],dtype="float32")
    weights/=max(float(weights.mean()),1e-12)
    model=expert.network().to(device)
    learning_rate=spec.get("learning_rate",.001)
    optimizer=PortableAdamW(model.parameters(),lr=learning_rate,weight_decay=spec.get("weight_decay",.01))
    epochs=spec.get("full_epochs",8) if full else spec.get("epochs",12)
    rng=np.random.default_rng(spec.get("seed",20261205))
    losses=[]
    for epoch in range(epochs):
        model.train()
        optimizer.lr=learning_rate*(.25 if epoch>=epochs*3//4 else 1.)
        total=0.
        shuffled=rng.permutation(len(chosen))
        for start in range(0,len(chosen),8192):
            order=shuffled[start:start+8192]
            for a in range(0,len(order),512):
                rows=order[a:a+512]
                seq,static,ids,day=[torch.from_numpy(np.array(array[rows])).to(device) for array in arrays]
                actual=torch.from_numpy(target[rows]).to(device)
                weight=torch.from_numpy(weights[rows]).to(device)
                optimizer.zero_grad()
                prediction=model(seq,static,ids)*day
                difference=prediction-actual
                if spec.get("loss","l1")=="huber":
                    delta=.05
                    absolute=torch.abs(difference)
                    error=torch.where(absolute<delta,.5*difference*difference/delta,absolute-.5*delta)
                else:
                    error=torch.abs(difference)
                loss=(error*weight).mean()
                loss.backward()
                # Elementwise clipping is supported on DirectML; no CUDA norm op.
                for parameter in model.parameters():
                    if parameter.grad is not None:
                        parameter.grad.clamp_(-2.,2.)
                optimizer.step()
                total+=float(loss.detach().cpu())*len(rows)
        losses.append(total/len(chosen))
        print(json.dumps(dict(stage="epoch",model=spec["name"],full=full,epoch=epoch+1,
            epochs=epochs,rows=len(chosen),loss=losses[-1])),flush=True)
    expert.store_network(model)
    expert.fitted_rows,expert.epochs,expert.training_loss=len(chosen),epochs,losses
    expert.training_device="AMD RX 5500 / DirectML"
    del model,arrays
    gc.collect()
    return expert


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    REPORT.mkdir(parents=True,exist_ok=True)
    device=torch_directml.device(next(i for i in range(torch_directml.device_count())
        if "RX 5500" in torch_directml.device_name(i)))
    f,X,scoring,_=load()
    bank=build_bank()
    y,plants,times=f.generation_raw.to_numpy(),f.scope_id.to_numpy(),f.target_start
    from scripts.solar_evaluation_cohort import evaluation_cohort
    eligibility,cohort=evaluation_cohort(f)
    save_json(REPORT/"evaluation_cohort.json",dict(**cohort,headline="source-QC retained common 2026 benchmark only",
        scored_rows=int(scoring.sum()),quality_cohort_revision=read(ROOT/"data_ready.json").get("quality_cohort_revision"),
        additional_rows_used_for_training_and_auxiliary_oof=True))
    source=hashlib.sha256(Path(__file__).read_bytes()+Path("scripts/solar_patch_transformer.py").read_bytes()+
        Path("scripts/solar_loss_reliability.py").read_bytes()+
        (ROOT/"snapshot/snapshot.json").read_bytes()).hexdigest()
    trials={}
    def fold(spec,year,quarter):
        key=identity(spec)
        path=OUT/f"{key}_{year}Q{quarter}.npz"
        a=pd.Timestamp(year=year,month=quarter*3-2,day=1,tz="Asia/Seoul")
        b=min(a+pd.DateOffset(months=3),pd.Timestamp("2026-11-01",tz="Asia/Seoul"))
        valid=np.flatnonzero((times>=a)&(times<b))
        if path.exists():
            cache=np.load(path)
            if str(cache["source"])==source and np.array_equal(cache["indices"],valid):
                return valid,cache["predictions"]
        train=np.flatnonzero(times<a-pd.Timedelta(hours=96))
        expert=fit(spec,X.iloc[train],y[train],plants[train],times.iloc[train],bank,device)
        values=expert.predict(X.iloc[valid],plants[valid])
        if not np.isfinite(values).all() or (values<0).any():
            raise ValueError("Invalid Transformer output")
        np.savez_compressed(path,indices=valid,predictions=values,source=source)
        save_json(path.with_suffix(".json"),dict(spec=spec,training_rows=len(train),fitted_rows=expert.fitted_rows,
            epochs=expert.epochs,training_start=expert.training_start,training_end=expert.training_end,
            source_signature=source,scored_backend="exported CPU model"))
        del expert
        gc.collect()
        print(json.dumps(dict(stage="fold",key=key,year=year,quarter=quarter)),flush=True)
        return valid,values
    def evaluate(spec):
        spec=dict(spec)
        spec["name"]="24시간예보_과거발전_패치Transformer_"+identity({k:v for k,v in spec.items() if k!="name"})[:8]
        key=identity(spec)
        if key in trials:
            return trials[key]
        chunks=[fold(spec,2025,q) for q in (1,2,3,4)]
        idx=np.concatenate([p[0] for p in chunks])
        values=np.concatenate([p[1] for p in chunks])
        keep=eligibility[idx]
        metric=macro_wape(plants[idx][keep],y[idx][keep],values[keep],times.iloc[idx[keep]])
        result=dict(spec=spec,selection_wape_pct=metric["macro_plant_wape_pct"])
        trials[key]=result
        save_json(REPORT/"patch_search_progress.json",dict(candidates=list(trials.values()),source_signature=source))
        print(json.dumps(dict(stage="candidate",**result),ensure_ascii=False),flush=True)
        return result
    def beam(results):
        unique={identity(v["spec"]):v for v in results}
        return sorted(unique.values(),key=lambda r:r["selection_wape_pct"])[:3]
    base=dict(architecture="patch_transformer",features="compact",width=64,heads=4,layers=2,patch=4,
        learning_rate=.001,weight_decay=.01,dropout=.1,response="clear_ratio",loss="l1",epochs=12,
        full_epochs=8,seed=20261205)
    save_json(REPORT/"patch_protocol.json",dict(base=base,tuning="sequential coordinate beam, retain top 3",
        selection_year=2025,common_comparison_year=2026,minimum_label_lag_hours=96,
        weather_context_hours=24,patch_tokens=6,full_training_rows=len(f),full_training_end="2026-10-31",
        final_training_subsampling=False,fresh_blind_test=False,source_signature=source,
        reference="https://arxiv.org/abs/2211.14730",channel_independence=False,
        training_only_credibility="min(positive-generation training days/90,1); scoring unchanged"))
    current=beam([evaluate(dict(base,learning_rate=lr)) for lr in (.0003,.001,.003)])
    # One-factor neighbors keep each setting's architecture/lr paired. Retain
    # several candidates; do not independently glue marginal best parameters.
    neighbors=list(current)
    for width,layers,features in [(128,2,"compact"),(64,1,"compact"),(64,2,"full")]:
        spec=dict(current[0]["spec"],width=width,layers=layers,features=features)
        neighbors.append(evaluate(spec))
    current=beam(neighbors)
    neighbors=list(current)
    for candidate in current:
        for patch in (dict(dropout=.25,weight_decay=.03),dict(response="raw"),dict(loss="huber")):
            neighbors.append(evaluate(dict(candidate["spec"],**patch)))
    current=beam(neighbors)
    selected=current
    save_json(REPORT/"patch_selection.json",dict(selected=selected,candidates=list(trials.values()),
        decision_uses_only_2025=True,source_signature=source))
    predictions=[]
    metrics={}
    for j,item in enumerate(selected):
        chunks=[fold(item["spec"],year,q) for year in (2025,2026) for q in (1,2,3,4)]
        indices=np.concatenate([p[0] for p in chunks])
        values=np.concatenate([p[1] for p in chunks])
        predictions.append(values)
        use=scoring[indices]
        metrics[item["spec"]["name"]]=macro_wape(plants[indices][use],y[indices][use],values[use],times.iloc[indices[use]])
        receipt=OUT/f"full_expert{j}.json"
        if receipt.exists() and read(receipt).get("source_signature")==source:
            continue
        expert=fit(item["spec"],X,y,plants,times,bank,device,full=True)
        if expert.fitted_rows!=len(f):
            raise ValueError("Full fit omitted labels")
        path=OUT/f"full_expert{j}.joblib"
        joblib.dump(expert,path,compress=3)
        save_json(receipt,dict(spec=item["spec"],training_rows=len(f),fitted_rows=expert.fitted_rows,
            epochs=expert.epochs,source_signature=source,sha256=hashlib.file_digest(path.open("rb"),"sha256").hexdigest()))
        del expert
        gc.collect()
    np.savez_compressed(OUT/"selected_oof.npz",indices=indices,predictions=np.column_stack(predictions))
    save_json(REPORT/"patch_individual_evaluation.json",dict(models=metrics,common_benchmark_rows=int(scoring.sum())))
    save_json(OUT/"experts_complete.json",dict(selected=selected,full_training_rows=len(f),source_signature=source))


if __name__=="__main__":
    main()
