"""Verify completed individual ML artifacts without treating them as final stacks."""
import hashlib
import argparse
import gc

import joblib
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT, REPORT, read
from scripts.solar_artifact_sanity import spread_training_sample,convergence_sanity

KINDS={"ml":("variety_ml","variety_ml_protocol.json","variety_ml_artifact_verification.json"),
    "dl":("architectures","variety_dl_protocol.json","variety_dl_artifact_verification.json"),
    "hgb":("hgb_refined","hgb_refinement_protocol.json","hgb_refined_artifact_verification.json"),
    "stable":("architectures_stable","stable_architecture_protocol.json","stable_architecture_artifact_verification.json"),
    "patch":("patch","patch_protocol.json","patch_artifact_verification.json"),
    "tree":("trees","tree_protocol.json","tree_artifact_verification.json"),
    "strong":("strong_control","strong_control_protocol.json","strong_control_artifact_verification.json")}
KINDS["physics"]=("physics","physics_protocol.json","physics_artifact_verification.json")


def main():
    global ROOT,REPORT
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind",choices=tuple(KINDS),default="ml")
    parser.add_argument("--root-family",choices=("Ver10","Ver11"),default="Ver10")
    args=parser.parse_args();kind=args.kind
    if args.root_family=="Ver11":
        ROOT=ROOT.parent/"jma_gfs_physics_v11"
        REPORT=REPORT.parent/"jma_gfs_physics_v11"
    folder_name,protocol_name,output_name=KINDS[kind]
    folder=ROOT/folder_name
    protocol=read(REPORT/protocol_name)
    receipts=sorted(folder.glob("full_expert*.json"))
    if not receipts:
        if (folder/"experts_complete.json").exists() and not read(folder/"experts_complete.json")["selected"]:
            save_json(REPORT/output_name,dict(models=[],all_candidates_rejected_during_selection=True))
            return
        raise ValueError("No completed individual artifacts")
    neural=kind in {"dl","stable","patch"}
    if neural:
        import torch
        torch.set_num_threads(2)
    ready=read(ROOT/"data_ready.json")
    manifest=read(ROOT/"snapshot/snapshot.json")
    X=next(pq.ParquetFile(ROOT/"features.parquet").iter_batches(batch_size=1024)).to_pandas()
    if neural:
        context=next(pq.ParquetFile(ROOT/"power_context.parquet").iter_batches(batch_size=1024)).to_pandas()
        X=pd.concat([X,context],axis=1)
    labels=next(pq.ParquetFile(ROOT/"snapshot/dataset.parquet").iter_batches(batch_size=1024,columns=["scope_id"])).to_pandas()
    spread,spread_labels=spread_training_sample(ROOT,neural)
    records=[]
    for receipt_path in receipts:
        path=receipt_path.with_suffix(".joblib")
        receipt=read(receipt_path)
        digest=hashlib.file_digest(path.open("rb"),"sha256").hexdigest()
        if digest!=receipt["sha256"] or receipt["source_signature"]!=protocol["source_signature"]:
            raise ValueError("Individual model provenance differs")
        model=joblib.load(path)
        if model.fitted_rows!=ready["rows"] or set(model.scales)&set(manifest["source_quality_exclusions"]):
            raise ValueError("Incomplete or source-QC contaminated model")
        values=model.predict(X,labels.scope_id.to_numpy())
        indices=np.arange(0,len(X),17)
        subset=model.predict(X.iloc[indices],labels.scope_id.to_numpy()[indices])
        np.testing.assert_allclose(values[indices],subset,rtol=1e-6,atol=1e-5)
        if not np.isfinite(values).all() or (values<0).any():
            raise ValueError("Invalid reloaded individual output")
        spread_prediction=model.predict(spread,spread_labels.scope_id.to_numpy())
        sanity=convergence_sanity(spread,spread_labels,spread_prediction,model.scales)
        params=model.model.get_params() if hasattr(getattr(model,"model",None),"get_params") else {}
        training_device=getattr(model,"training_device","AMD RX 5500 / OpenCL" if params.get("device_type")=="gpu" else "CPU")
        records.append(dict(name=receipt["spec"]["name"],sha256=digest,fitted_rows=model.fitted_rows,
            fitted_plants=len(model.scales),excluded_sources_present=False,reloaded_cpu_inference_verified=True,
            actual_training_epochs=getattr(model,"epochs",None),
            training_device=training_device,batch_invariance_verified=True,sample_rows=len(X),
            full_training_loss=getattr(model,"training_loss",None),**sanity))
        del model
        gc.collect()
    save_json(REPORT/output_name,dict(models=records,
        verification_scope="completed individual models; final stacking and its verification are separate"))
    print(records)


if __name__=="__main__":
    main()
