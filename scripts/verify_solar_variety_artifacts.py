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


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind",choices=("ml","dl","hgb"),default="ml")
    kind=parser.parse_args().kind
    folder=ROOT/{"ml":"variety_ml","dl":"architectures","hgb":"hgb_refined"}[kind]
    protocol=read(REPORT/("hgb_refinement_protocol.json" if kind=="hgb" else f"variety_{kind}_protocol.json"))
    receipts=sorted(folder.glob("full_expert*.json"))
    if not receipts:
        raise ValueError("No completed individual artifacts")
    if kind=="dl":
        import torch
        torch.set_num_threads(2)
    ready=read(ROOT/"data_ready.json")
    manifest=read(ROOT/"snapshot/snapshot.json")
    X=next(pq.ParquetFile(ROOT/"features.parquet").iter_batches(batch_size=1024)).to_pandas()
    if kind=="dl":
        context=next(pq.ParquetFile(ROOT/"power_context.parquet").iter_batches(batch_size=1024)).to_pandas()
        X=pd.concat([X,context],axis=1)
    labels=next(pq.ParquetFile(ROOT/"snapshot/dataset.parquet").iter_batches(batch_size=1024,columns=["scope_id"])).to_pandas()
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
        records.append(dict(name=receipt["spec"]["name"],sha256=digest,fitted_rows=model.fitted_rows,
            fitted_plants=len(model.scales),excluded_sources_present=False,reloaded_cpu_inference_verified=True,
            actual_training_epochs=getattr(model,"epochs",None),
            training_device=getattr(model,"training_device","CPU"),batch_invariance_verified=True,sample_rows=len(X)))
        del model
        gc.collect()
    output_name="hgb_refined_artifact_verification.json" if kind=="hgb" else f"variety_{kind}_artifact_verification.json"
    save_json(REPORT/output_name,dict(models=records,
        verification_scope="completed individual models; final stacking and its verification are separate"))
    print(records)


if __name__=="__main__":
    main()
