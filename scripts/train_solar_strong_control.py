"""Fresh all-input control using the strongest preexisting 2025 tree setting."""
import gc
import hashlib
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from scripts.solar_compact_expert import CompactPhysicalExpert
from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT,REPORT,load
from scripts.solar_validation import macro_wape


def main():
    output=ROOT/"strong_control"
    output.mkdir(parents=True,exist_ok=True)
    f,X,scoring,_=load()
    y,plants,times=f.generation_raw.to_numpy(),f.scope_id.to_numpy(),f.target_start
    spec=dict(name="전체입력_새학습_대용량_LightGBM_L511",family="lightgbm",topic="all",features="full",
        leaves=511,iterations=600,response="raw")
    signature=hashlib.sha256(Path(__file__).read_bytes()+Path("scripts/solar_compact_expert.py").read_bytes()+
        Path("scripts/solar_physical_experts.py").read_bytes()+(ROOT/"snapshot/snapshot.json").read_bytes()).hexdigest()
    save_json(REPORT/"strong_control_protocol.json",dict(spec=spec,selection_origin="strongest Ver8 2025-only setting",
        tuning_rows=500000,final_training_rows=len(f),final_subsampling=False,source_signature=signature,
        reason="Retain a strong full-input control while testing feature reduction; no old fitted weights reused"))
    indices,predictions=[],[]
    for year in (2025,2026):
        for quarter in (1,2,3,4):
            a=pd.Timestamp(year=year,month=quarter*3-2,day=1,tz="Asia/Seoul")
            b=min(a+pd.DateOffset(months=3),pd.Timestamp("2026-11-01",tz="Asia/Seoul"))
            valid=np.flatnonzero((times>=a)&(times<b))
            path=output/f"{year}Q{quarter}.npz"
            cache=np.load(path) if path.exists() else None
            if cache is not None and str(cache["source"])==signature and np.array_equal(cache["indices"],valid):
                pred=cache["predictions"]
            else:
                train=np.flatnonzero(times<a-pd.Timedelta(hours=96))
                expert=CompactPhysicalExpert(spec,threads=4,maximum_rows=500000).fit(
                    X.iloc[train],y[train],plants[train],times.iloc[train])
                pred=expert.predict(X.iloc[valid],plants[valid])
                np.savez_compressed(path,indices=valid,predictions=pred,source=signature)
                save_json(path.with_suffix(".json"),dict(training_rows=len(train),fitted_rows=expert.fitted_rows,
                    training_end=expert.training_end,source_signature=signature))
                del expert
                gc.collect()
            indices.append(valid)
            predictions.append(pred)
            print(dict(stage="strong_control_fold",year=year,quarter=quarter),flush=True)
    indices=np.concatenate(indices)
    predictions=np.concatenate(predictions)
    use=scoring[indices]
    metric=macro_wape(plants[indices][use],y[indices][use],predictions[use],times.iloc[indices[use]])
    save_json(REPORT/"strong_control_evaluation.json",dict(models={spec["name"]:metric}))
    expert=CompactPhysicalExpert(spec,threads=4,maximum_rows=0).fit(X,y,plants,times)
    if expert.fitted_rows!=len(f):
        raise ValueError("Strong control omitted fresh labels")
    path=output/"full_expert0.joblib"
    joblib.dump(expert,path,compress=3)
    save_json(path.with_suffix(".json"),dict(spec=spec,source_signature=signature,training_rows=len(f),fitted_rows=expert.fitted_rows,
        sha256=hashlib.file_digest(path.open("rb"),"sha256").hexdigest()))
    np.savez_compressed(output/"selected_oof.npz",indices=indices,predictions=predictions[:,None])
    save_json(output/"experts_complete.json",dict(selected=[dict(spec=spec)],source_signature=signature,full_training_rows=len(f)))


if __name__=="__main__":
    with threadpool_limits(limits=4):
        main()
