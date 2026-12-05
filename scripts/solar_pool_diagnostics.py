"""Hindsight diagnostics only; these values must never be training inputs."""
import numpy as np
import pandas as pd

from scripts.solar_validation import macro_wape


def raw_convex_pool_diagnostics(predictions, actual, plants, names):
    P=np.asarray(predictions,dtype=float)
    y,p=np.asarray(actual,dtype=float),np.asarray(plants)
    if P.ndim!=2 or not P.shape[1] or P.shape!=(len(y),len(names)) or len(p)!=len(y):
        raise ValueError("Invalid expert pool dimensions")
    if not np.isfinite(P).all() or not np.isfinite(y).all():
        raise ValueError("Non-finite pool diagnostic")
    low,high=P.min(axis=1),P.max(axis=1)
    # With arbitrary per-row convex weights, the closest raw sum is the
    # projection of the truth onto [min(experts), max(experts)]. It uses truth.
    hindsight=np.clip(y,low,high)
    metric=macro_wape(p,y,hindsight)
    own_mean=pd.Series(y).groupby(p).mean().to_dict()
    scale=np.array([own_mean[v] for v in p])
    defined=scale>0
    residual=(P[defined]-y[defined,None])/scale[defined,None]
    pairs=[]
    for a in range(P.shape[1]):
        for b in range(a+1,P.shape[1]):
            valid=len(residual)>1 and residual[:,a].std()>0 and residual[:,b].std()>0
            correlation=float(np.corrcoef(residual[:,a],residual[:,b])[0,1]) if valid else None
            pairs.append(dict(first=names[a],second=names[b],normalized_signed_error_correlation=correlation))
    return dict(diagnostic_only=True,target_labels_used=True,deployable_score=False,
        bound_applies_to="raw nonnegative unit-sum expert mixtures before optional ceilings or other corrections",
        raw_convex_hull_wape_lower_bound_pct=metric["macro_plant_wape_pct"],
        actual_below_every_expert_rows=int((y<low).sum()),actual_above_every_expert_rows=int((y>high).sum()),
        actual_bracketed_rows=int(((y>=low)&(y<=high)).sum()),rows=len(y),names=names,
        per_plant=metric["per_plant"],error_correlation=pairs)
