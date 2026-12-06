"""Fresh coupled capacity/LR trials after observed full-fit output collapse."""
import argparse
import gc
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from scripts.solar_dataset import save_json
from scripts.solar_evaluation_cohort import evaluation_cohort
from scripts.solar_final_data import ROOT,REPORT,load,build_bank,read
from scripts.solar_stable_architectures import StableSolarArchitectureExpert
from scripts.solar_validation import macro_wape


def configurations():
    return [dict(name=f"전체기상_선형출력안정화_{architecture.upper()}_W{width}_LR{rate}",
        architecture=architecture,features="full",width=width,dropout=.1,
        learning_rate=rate,weight_decay=.01,response="clear_ratio",loss="l1",epochs=12,full_epochs=8,
        output_activation="linear during training; nonnegative inference clamp",seed=20261205)
        for architecture in ("resnet","mlp") for width in (128,256) for rate in (.0001,.0003)]


def source_signature(backend):
    paths=[Path(__file__),Path("scripts/solar_stable_architectures.py"),
        Path("scripts/solar_architecture_models.py"),Path("scripts/solar_patch_transformer.py"),
        Path("scripts/train_solar_patch_final.py"),Path("scripts/solar_loss_reliability.py"),
        ROOT/"snapshot/snapshot.json"]
    return hashlib.sha256(backend.encode()+b"".join(p.read_bytes() for p in paths)).hexdigest()


def main(backend='directml'):
    if backend not in ('cpu','directml'):
        raise ValueError('Unsupported stabilized neural training backend')
    import scripts.train_solar_patch_final as trainer
    output=ROOT/"architectures_stable";output.mkdir(parents=True,exist_ok=True)
    trainer.OUT=output
    trainer.PatchSolarExpert=StableSolarArchitectureExpert
    if backend=='cpu':
        import torch
        device=torch.device('cpu')
        training_device='CPU / PyTorch, 2 threads'
    else:
        import torch_directml
        device=torch_directml.device(next(i for i in range(torch_directml.device_count())
            if "RX 5500" in torch_directml.device_name(i)))
        training_device='AMD RX 5500 / DirectML'
    f,X,scoring,_=load();bank=build_bank()
    y,plants,times=f.generation_raw.to_numpy(),f.scope_id.to_numpy(),f.target_start
    eligible,_=evaluation_cohort(f)
    signature=source_signature(backend)
    specs=configurations()
    save_json(REPORT/"stable_architecture_protocol.json",dict(configurations=specs,source_signature=signature,
        reason="Observed full-data ResNet softplus output near zero despite valid sampled OOF; do not reuse its weights",
        selection_year=2025,evaluation_year=2026,maximum_search_and_oof_fit_rows=100000,
        final_training_rows=len(f),final_subsampling=False,old_networks_modified=False,
        training_output="linear; preserves gradient at negative logits",inference_output="nonnegative clamp",
        minimum_generation_lag_hours=96,decision_uses_only_2025=True,
        training_backend=backend,actual_training_device=training_device))
    def identity(spec):
        return hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()[:14]
    def fold(spec,year,quarter):
        a=pd.Timestamp(year=year,month=quarter*3-2,day=1,tz="Asia/Seoul")
        b=min(a+pd.DateOffset(months=3),pd.Timestamp("2026-11-01",tz="Asia/Seoul"))
        valid=np.flatnonzero((times>=a)&(times<b))
        path=output/f"{identity(spec)}_{year}Q{quarter}.npz"
        if path.exists():
            cache=np.load(path)
            if str(cache["source"])==signature and np.array_equal(cache["indices"],valid):
                return valid,cache["predictions"]
        rows=np.flatnonzero(times<a-pd.Timedelta(hours=96))
        expert=trainer.fit(spec,X.iloc[rows],y[rows],plants[rows],times.iloc[rows],bank,device)
        expert.training_device=training_device
        prediction=expert.predict(X.iloc[valid],plants[valid])
        if not np.isfinite(prediction).all() or (prediction<0).any():
            raise ValueError("Invalid stabilized neural output")
        np.savez_compressed(path,indices=valid,predictions=prediction,source=signature)
        save_json(path.with_suffix(".json"),dict(spec=spec,source_signature=signature,training_rows=len(rows),
            fitted_rows=expert.fitted_rows,training_end=expert.training_end,training_device=training_device))
        print(dict(stage="stable_neural_fold",model=spec["name"],year=year,quarter=quarter),flush=True)
        del expert;gc.collect()
        return valid,prediction
    candidates=[]
    for spec in specs:
        chunks=[fold(spec,2025,q) for q in (1,2,3,4)]
        indices=np.concatenate([v[0] for v in chunks]);values=np.concatenate([v[1] for v in chunks])
        keep=eligible[indices]
        score=macro_wape(plants[indices][keep],y[indices][keep],values[keep],times.iloc[indices[keep]])
        candidates.append(dict(spec=spec,selection_wape_pct=score["macro_plant_wape_pct"]))
        save_json(REPORT/"stable_architecture_search_progress.json",dict(candidates=candidates,total=len(specs)))
    candidates.sort(key=lambda v:v["selection_wape_pct"])
    selected=[]
    for architecture in ("resnet","mlp"):
        candidate=next(v for v in candidates if v["spec"]["architecture"]==architecture)
        if candidate["selection_wape_pct"]<=min(40.,candidates[0]["selection_wape_pct"]*1.3):
            selected.append(candidate)
    save_json(REPORT/"stable_architecture_selection.json",dict(selected=selected,candidates=candidates,decision_uses_only_2025=True))
    columns=[];metrics={}
    indices=np.concatenate([np.flatnonzero((times>=pd.Timestamp(year=year,month=q*3-2,day=1,tz="Asia/Seoul"))&
        (times<min(pd.Timestamp(year=year,month=q*3-2,day=1,tz="Asia/Seoul")+pd.DateOffset(months=3),
            pd.Timestamp("2026-11-01",tz="Asia/Seoul")))) for year in (2025,2026) for q in (1,2,3,4)])
    for i,candidate in enumerate(selected):
        parts=[fold(candidate["spec"],year,q) for year in (2025,2026) for q in (1,2,3,4)]
        actual=np.concatenate([v[0] for v in parts]);np.testing.assert_array_equal(actual,indices)
        values=np.concatenate([v[1] for v in parts]);columns.append(values);keep=scoring[indices]
        metrics[candidate["spec"]["name"]]=macro_wape(plants[indices][keep],y[indices][keep],values[keep],times.iloc[indices[keep]])
        path=output/f"full_expert{i}.joblib";receipt=path.with_suffix(".json")
        if receipt.exists() and read(receipt).get("source_signature")==signature:
            continue
        expert=trainer.fit(candidate["spec"],X,y,plants,times,bank,device,full=True)
        expert.training_device=training_device
        if expert.fitted_rows!=len(f):
            raise ValueError("Stabilized final expert omitted approved rows")
        joblib.dump(expert,path,compress=3)
        save_json(receipt,dict(spec=candidate["spec"],source_signature=signature,training_rows=len(f),
            fitted_rows=expert.fitted_rows,training_device=training_device,
            sha256=hashlib.file_digest(path.open("rb"),"sha256").hexdigest()))
        del expert;gc.collect()
    np.savez_compressed(output/"selected_oof.npz",indices=indices,
        predictions=np.column_stack(columns) if columns else np.empty((len(indices),0)))
    save_json(REPORT/"stable_architecture_individual_evaluation.json",dict(models=metrics,scored_rows=int(scoring.sum())))
    save_json(output/"experts_complete.json",dict(selected=selected,source_signature=signature,
        full_training_rows=len(f),training_backend=backend))


def run_locked(backend):
    from scripts.solar_worker_lock import worker_lock
    with worker_lock(ROOT/'architectures_stable/training.lock'):
        marker=ROOT/'architectures_stable/experts_complete.json'
        if marker.exists():
            saved=read(marker); trained_backend=saved.get('training_backend','directml')
            if (trained_backend in ('cpu','directml') and
                saved.get('source_signature')==source_signature(trained_backend) and
                saved.get('full_training_rows')==read(ROOT/'data_ready.json')['rows']):
                print(dict(stage='stable_already_completed_same_snapshot',training_backend=trained_backend),flush=True)
                return
        with threadpool_limits(limits=2):
            main(backend)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend',choices=('cpu','directml'),default='directml')
    run_locked(parser.parse_args().backend)
