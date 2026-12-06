"""Past-OOF specialist admission beyond an overall ranking or fixed mixture."""
import numpy as np
import pandas as pd

from scripts.solar_context_ensemble import conditions


def specialist_regimes(X):
    state=conditions(X)
    day=X.solar_elevation.to_numpy()>=-6
    result={f"cloud_{value}":day&(state["cloud"]==value) for value in range(4)}
    result.update({f"sun_{value}":day&(state["sun"]==value) for value in range(3)})
    result["nwp_disagreement"]=day&(state["spread"]==2)
    result["past_high_zero_fraction"]=day&(state["history"]==1)
    for key in ("temperature", "thermal", "wind", "aspect", "revision"):
        # Unknown bucket is omitted: missing weather is not a physical regime.
        result.update({f"{key}_{value}":day&(state[key]==value) for value in range(3)})
    return result


def conditional_specialists(P,y,plants,times,eligible,regimes,names,existing=(),baseline=None,
                           maximum_extra=4,maximum_global_ratio=1.30,
                           minimum_days=14,minimum_plants=3,minimum_rows=100):
    P=np.asarray(P);y=np.asarray(y,dtype=float);plants=np.asarray(plants)
    eligible=np.asarray(eligible,dtype=bool)
    if P.shape!=(len(y),len(names)) or len(plants)!=len(y) or len(eligible)!=len(y):
        raise ValueError("Conditional selection rows differ")
    if not np.isfinite(P).all() or not np.isfinite(y).all() or (y<0).any():
        raise ValueError("Invalid past-OOF values")
    codes,unique=pd.factorize(plants,sort=True)
    def equal_weights(mask):
        denom=np.bincount(codes[mask],weights=y[mask],minlength=len(unique))
        count=int((denom>0).sum())
        w=np.zeros(len(y),dtype=float)
        own=mask&(denom[codes]>0)
        if count:
            w[own]=100./count/denom[codes[own]]
        return w,count
    global_weights,defined=equal_weights(eligible)
    if not defined:
        return [],dict(selected=[],reason="no_positive_past_actuals",regimes={})
    overall=np.array([np.dot(global_weights,np.abs(P[:,j]-y)) for j in range(P.shape[1])])
    best=int(np.argmin(overall))
    base=P[:,best] if baseline is None else np.asarray(baseline,dtype=float)
    if base.shape!=y.shape or not np.isfinite(base).all():
        raise ValueError("Invalid past-OOF baseline")
    base_error=np.abs(base-y)
    days=pd.DatetimeIndex(pd.to_datetime(times,utc=True)).tz_convert("Asia/Seoul").normalize().asi8
    existing=set(existing)
    evidence={};winners=[]
    for name,mask in regimes.items():
        mask=np.asarray(mask,dtype=bool)&eligible
        weight,plant_count=equal_weights(mask)
        positive_days=len(np.unique(days[mask&(y>0)]))
        record=dict(rows=int(mask.sum()),positive_days=positive_days,defined_plants=plant_count)
        if mask.sum()<minimum_rows or positive_days<minimum_days or plant_count<minimum_plants:
            evidence[name]=dict(**record,accepted=False,reason="insufficient_past_support")
            continue
        base_score=float(np.dot(weight,base_error))
        model_scores=np.array([np.dot(weight,np.abs(P[:,j]-y)) for j in range(P.shape[1])])
        model_bias=np.array([np.dot(weight,P[:,j]-y) for j in range(P.shape[1])])
        record["model_errors"]={names[j]:dict(wape_pct=float(model_scores[j]),bias_pct=float(model_bias[j]))
            for j in range(P.shape[1])}
        improvements=[]
        for j in range(P.shape[1]):
            if j in existing or overall[j]>overall[best]*maximum_global_ratio:
                continue
            candidate=P[:,j]
            candidate_score=float(model_scores[j])
            mixed=(base+candidate)*.5
            mixed_score=float(np.dot(weight,np.abs(mixed-y)))
            best_score=min(candidate_score,mixed_score)
            if base_score-best_score<max(.5,.05*base_score):
                continue
            chosen=candidate if candidate_score<=mixed_score else mixed
            # Estimate a known-condition switch under the unchanged GLOBAL
            # equal-plant denominator; this is selection evidence, not a model.
            switch_gain=float(np.dot(global_weights[mask],base_error[mask]-np.abs(chosen[mask]-y[mask])))
            if switch_gain<=.02:
                continue
            base_bias=float(np.dot(weight,base-y));candidate_bias=float(model_bias[j])
            improvements.append(dict(index=j,name=names[j],overall_wape_pct=float(overall[j]),
                baseline_condition_wape_pct=base_score,candidate_condition_wape_pct=candidate_score,
                half_mixture_condition_wape_pct=mixed_score,baseline_bias_pct=base_bias,
                candidate_bias_pct=candidate_bias,opposite_signed_bias=base_bias*candidate_bias<0,
                global_condition_switch_gain_points=switch_gain))
        if improvements:
            winner=max(improvements,key=lambda value:value["global_condition_switch_gain_points"])
            evidence[name]=dict(**record,accepted=True,**winner)
            winners.append(winner)
        else:
            evidence[name]=dict(**record,accepted=False,baseline_condition_wape_pct=base_score,
                reason="no_qualified_conditional_gain")
    winners.sort(key=lambda value:value["global_condition_switch_gain_points"],reverse=True)
    selected=[]
    for winner in winners:
        if winner["index"] not in selected:
            selected.append(winner["index"])
        if len(selected)>=maximum_extra:
            break
    return selected,dict(selected=[names[j] for j in selected],selected_indices=selected,regimes=evidence,
        overall_wape_pct=dict(zip(names,map(float,overall))),maximum_global_ratio=maximum_global_ratio,
        admission_uses_past_oof_only=True,condition_switch_is_selection_diagnostic_not_deployable_score=True)
