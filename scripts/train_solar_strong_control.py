"""Fresh all-input control using the strongest preexisting 2025 tree setting."""
import gc
import argparse
import hashlib
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from scripts.solar_compact_expert import CompactPhysicalExpert
from scripts.solar_physical_experts import LocalPhysicalDirectExpert
from scripts.solar_patch_transformer import static_frame
from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT,REPORT,read
from scripts.train_solar_variety import load_numeric
from scripts.solar_validation import macro_wape


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-only",action="store_true")
    args=parser.parse_args()
    output=ROOT/"strong_control"
    output.mkdir(parents=True,exist_ok=True)
    # Both estimator matrices discard existing plant dummy columns and rebuild
    # their fitted indicator set, so the numeric loader preserves their inputs.
    f,X,scoring=load_numeric()
    y,plants,times=f.generation_raw.to_numpy(),f.scope_id.to_numpy(),f.target_start
    specs=[dict(name="전체입력_새학습_대용량_LightGBM_L511",family="lightgbm",topic="all",features="full",
        leaves=511,iterations=600,response="raw")]
    for quantile in (None,.35,.65):
        title="중앙값" if quantile is None else f"Q{int(quantile*100)}"
        spec=dict(name=f"발전소개별_기상발전이력_{title}_LightGBM",family="lightgbm",topic="all",local=True,
            leaves=15,iterations=400,min_leaf=20,response="raw")
        if quantile is not None:
            spec["quantile"]=quantile
        specs.append(spec)
    signature=hashlib.sha256(Path(__file__).read_bytes()+Path("scripts/solar_compact_expert.py").read_bytes()+
        Path("scripts/solar_loss_reliability.py").read_bytes()+
        Path("scripts/solar_physical_experts.py").read_bytes()+(ROOT/"snapshot/snapshot.json").read_bytes()).hexdigest()
    save_json(REPORT/"strong_control_protocol.json",dict(specs=specs,selection_origin="strong Ver8 2025-only global/local settings",
        tuning_rows=500000,final_training_rows=len(f),final_subsampling=False,source_signature=signature,
        reason="Retain a strong full-input control while testing feature reduction; no old fitted weights reused"))
    def factory(spec,full=False):
        cls=LocalPhysicalDirectExpert if spec.get("local") else CompactPhysicalExpert
        return cls(spec,threads=4,maximum_rows=0 if full or spec.get("local") else 500000)
    columns=[]
    metrics={}
    if args.local_only:
        save_json(output/"locals_started.json",dict(source_signature=signature))
    for i,spec in enumerate(specs):
        if args.local_only and not spec.get("local"):
            continue
        if not args.local_only and spec.get("local") and (output/"locals_started.json").exists():
            started=read(output/"locals_started.json")
            while started.get("source_signature")==signature and not (
                (output/"locals_complete.json").exists() and read(output/"locals_complete.json").get("source_signature")==signature):
                time.sleep(15)
        indices,predictions=[],[]
        for year in (2025,2026):
            for quarter in (1,2,3,4):
                a=pd.Timestamp(year=year,month=quarter*3-2,day=1,tz="Asia/Seoul")
                b=min(a+pd.DateOffset(months=3),pd.Timestamp("2026-11-01",tz="Asia/Seoul"))
                valid=np.flatnonzero((times>=a)&(times<b))
                path=output/f"expert{i}_{year}Q{quarter}.npz"
                cache=np.load(path) if path.exists() else None
                if cache is not None and str(cache["source"])==signature and np.array_equal(cache["indices"],valid):
                    pred=cache["predictions"]
                else:
                    train=np.flatnonzero(times<a-pd.Timedelta(hours=96))
                    expert=factory(spec).fit(X.iloc[train],y[train],plants[train],times.iloc[train])
                    pred=expert.predict(X.iloc[valid],plants[valid])
                    np.savez_compressed(path,indices=valid,predictions=pred,source=signature)
                    save_json(path.with_suffix(".json"),dict(training_rows=len(train),fitted_rows=expert.fitted_rows,
                        training_end=expert.training_end,source_signature=signature))
                    del expert
                    gc.collect()
                indices.append(valid)
                predictions.append(pred)
                print(dict(stage="strong_control_fold",model=spec["name"],year=year,quarter=quarter),flush=True)
        indices=np.concatenate(indices)
        predictions=np.concatenate(predictions)
        columns.append(predictions)
        use=scoring[indices]
        metrics[spec["name"]]=macro_wape(plants[indices][use],y[indices][use],predictions[use],times.iloc[indices[use]])
        save_json(REPORT/"strong_control_evaluation.json",dict(models=metrics))
        receipt=output/f"full_expert{i}.json"
        if receipt.exists():
            if read(receipt).get("source_signature")==signature:
                continue
        expert=factory(spec,full=True).fit(X,y,plants,times)
        if expert.fitted_rows!=len(f):
            raise ValueError("Strong control omitted fresh labels")
        path=output/f"full_expert{i}.joblib"
        joblib.dump(expert,path,compress=3)
        save_json(receipt,dict(spec=spec,source_signature=signature,training_rows=len(f),fitted_rows=expert.fitted_rows,
            sha256=hashlib.file_digest(path.open("rb"),"sha256").hexdigest()))
        del expert
        gc.collect()
    if args.local_only:
        save_json(output/"locals_complete.json",dict(source_signature=signature,full_training_rows=len(f),
            models=[dict(spec=s) for s in specs if s.get("local")],
            expected_per_plant_models=3*f.scope_id.nunique()))
        return
    np.savez_compressed(output/"selected_oof.npz",indices=indices,predictions=np.column_stack(columns))
    save_json(output/"experts_complete.json",dict(selected=[dict(spec=s) for s in specs],source_signature=signature,full_training_rows=len(f)))


if __name__=="__main__":
    with threadpool_limits(limits=4):
        main()
