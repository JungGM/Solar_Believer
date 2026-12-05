"""Verify completed individual ML artifacts without treating them as final stacks."""
import hashlib

import joblib
import numpy as np
import pyarrow.parquet as pq

from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT, REPORT, read


def main():
    completion=read(ROOT/"variety_ml/experts_complete.json")
    ready=read(ROOT/"data_ready.json")
    manifest=read(ROOT/"snapshot/snapshot.json")
    X=next(pq.ParquetFile(ROOT/"features.parquet").iter_batches(batch_size=1024)).to_pandas()
    labels=next(pq.ParquetFile(ROOT/"snapshot/dataset.parquet").iter_batches(batch_size=1024,columns=["scope_id"])).to_pandas()
    records=[]
    for i,selected in enumerate(completion["selected"]):
        path=ROOT/"variety_ml"/f"full_expert{i}.joblib"
        receipt=read(path.with_suffix(".json"))
        digest=hashlib.file_digest(path.open("rb"),"sha256").hexdigest()
        if digest!=receipt["sha256"] or receipt["source_signature"]!=completion["source_signature"]:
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
        records.append(dict(name=selected["spec"]["name"],sha256=digest,fitted_rows=model.fitted_rows,
            fitted_plants=len(model.scales),excluded_sources_present=False,reloaded_cpu_inference_verified=True,
            batch_invariance_verified=True,sample_rows=len(X)))
    save_json(REPORT/"variety_ml_artifact_verification.json",dict(models=records,
        verification_scope="completed individual models; final stacking and its verification are separate"))
    print(records)


if __name__=="__main__":
    main()
