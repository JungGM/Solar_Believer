"""Full-fit convergence diagnostics; never used as held-out accuracy claims."""
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from scripts.solar_validation import macro_wape


def spread_training_sample(root,neural,sample_rows=8192):
    rows=pq.ParquetFile(root/"features.parquet").metadata.num_rows
    chosen=np.linspace(0,rows-1,min(sample_rows,rows),dtype=int)
    features=pq.ParquetFile(root/"features.parquet").iter_batches(batch_size=32768)
    labels=pq.ParquetFile(root/"snapshot/dataset.parquet").iter_batches(batch_size=32768,
        columns=["scope_id","generation_raw"])
    context=pq.ParquetFile(root/"power_context.parquet").iter_batches(batch_size=32768) if neural else None
    pieces,targets=[],[];offset=0
    for batch,label in zip(features,labels):
        ctx=next(context) if neural else None
        if len(batch)!=len(label) or (ctx is not None and len(ctx)!=len(batch)):
            raise ValueError("Sanity sample feature/label alignment changed")
        indices=chosen[(chosen>=offset)&(chosen<offset+len(batch))]-offset
        if len(indices):
            own=batch.to_pandas().iloc[indices].reset_index(drop=True)
            if ctx is not None:
                own=pd.concat([own,ctx.to_pandas().iloc[indices].reset_index(drop=True)],axis=1)
            pieces.append(own);targets.append(label.to_pandas().iloc[indices])
        offset+=len(batch)
    if offset!=rows:
        raise ValueError("Incomplete full-history sanity sample")
    return pd.concat(pieces,ignore_index=True),pd.concat(targets,ignore_index=True)


def convergence_sanity(X,labels,prediction,scales):
    prediction=np.asarray(prediction,dtype=float)
    if len(prediction)!=len(labels) or not np.isfinite(prediction).all() or (prediction<0).any():
        raise ValueError("Invalid full-fit sanity predictions")
    scale=np.array([scales[p] for p in labels.scope_id],dtype=float)
    informative=(X.solar_elevation.to_numpy()>=5)&(labels.generation_raw.to_numpy()/scale>=.01)
    count=int(informative.sum())
    nonzero=float((prediction[informative]/scale[informative]>1e-6).mean()) if count else None
    collapsed=count>=100 and nonzero<.01
    metric=macro_wape(labels.scope_id,labels.generation_raw,prediction)
    unlearned=(metric["defined_wape_plants"]>=10 and metric["median_plant_wape_pct"]>=95.)
    reason="full_fit_effectively_zero_on_positive_daylight" if collapsed else (
        "full_fit_training_sample_median_wape_at_least_95pct" if unlearned else None)
    return dict(admitted_for_final=reason is None,rejection_reason=reason,
        sanity_sample_rows=len(labels),informative_positive_daylight_rows=count,
        meaningful_nonzero_fraction_on_positive_daylight=nonzero,
        training_sample_macro_plant_wape_pct=metric["macro_plant_wape_pct"],
        training_sample_median_plant_wape_pct=metric["median_plant_wape_pct"],
        prediction_max=float(prediction.max()),
        scope="training-sample convergence diagnostic only; not validation or target score")
