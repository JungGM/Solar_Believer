"""Causal diagnostic: constrained LAD mixtures versus nonlinear error gates.

Uses 2024 for meta fitting, 2025 for settings, and 2026 retrospectively.
This script never refits base models, changes scored rows, or activates a model.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import linprog,minimize
from scipy.sparse import csr_matrix,eye,hstack,vstack

from scripts.solar_dataset import save_json
from scripts.solar_macro_models import plant_balanced_indices
from scripts.solar_validation import macro_wape,quarter_windows
from scripts.solar_evaluation_cohort import evaluation_cohort


def simplex_lad(P,y,row_weights=None):
    """Minimize sampled mean absolute error with nonnegative unit-sum weights."""
    P,y = np.asarray(P,dtype=float),np.asarray(y,dtype=float)
    if P.ndim!=2 or len(P)!=len(y) or not len(y) or not np.isfinite(P).all() or not np.isfinite(y).all():
        raise ValueError("Finite, nonempty aligned predictions and labels required")
    n,k = P.shape
    row_weights = np.ones(n)/n if row_weights is None else np.asarray(row_weights,dtype=float)
    if row_weights.shape!=(n,) or not np.isfinite(row_weights).all() or (row_weights<0).any() or row_weights.sum()<=0:
        raise ValueError("Valid nonnegative row weights required")
    row_weights = row_weights/row_weights.sum()
    matrix = csr_matrix(P)
    constraints = vstack([hstack([matrix,-eye(n)]),hstack([-matrix,-eye(n)])],format="csr")
    equality = csr_matrix((np.ones(k),(np.zeros(k,dtype=int),np.arange(k))),shape=(1,k+n))
    result = linprog(np.r_[np.zeros(k),row_weights],A_ub=constraints,b_ub=np.r_[y,-y],
        A_eq=equality,b_eq=[1.],bounds=(0,None),method="highs",options={"time_limit":20.})
    if not result.success:
        raise RuntimeError(f"LAD solver failed: {result.message}")
    weights = np.maximum(result.x[:k],0)
    return weights/weights.sum()


def refine_full_lad(P,y,initial,row_weights=None):
    """Numerically refine the sampled solution against every supplied row."""
    P,y = np.asarray(P,dtype=float),np.asarray(y,dtype=float)
    weight = np.ones(len(y))/len(y) if row_weights is None else np.asarray(row_weights,dtype=float)
    weight = weight/weight.sum()
    def objective(w):
        residual = P@w-y
        return float(weight@np.abs(residual)),P.T@(weight*np.sign(residual))
    before = objective(initial)[0]
    result = minimize(objective,initial,jac=True,method="SLSQP",bounds=[(0.,1.)]*P.shape[1],
        constraints=[dict(type="eq",fun=lambda w:w.sum()-1.,jac=lambda w:np.ones(len(w)))],
        options=dict(maxiter=120,ftol=1e-8))
    candidate = np.maximum(result.x,0.)
    candidate = candidate/candidate.sum() if candidate.sum()>0 else initial
    after = objective(candidate)[0]
    accepted = np.isfinite(after) and after<=before+1e-10
    return (candidate if accepted else initial),dict(rows=len(y),initial_loss=before,
        final_loss=after if accepted else before,refinement_accepted=bool(accepted),
        solver_converged=bool(result.success),solver_status=int(result.status))


class WapeTables:
    def fit(self,P,y,plants,cloud,indices,global_maximum=12000,group_maximum=256,refine_full=False):
        plants,cloud,y = np.asarray(plants),np.asarray(cloud),np.asarray(y)
        data = pd.DataFrame({"plant":plants[indices],"y":y[indices]})
        scales = data.groupby("plant").y.apply(lambda s:s.abs().mean()).to_dict()
        self.scales = scales
        valid = indices[np.array([scales[p]>0 for p in plants[indices]])]
        sample = plant_balanced_indices(valid,plants,global_maximum)
        scale = np.array([scales[p] for p in plants[sample]])
        counts = pd.Series(plants[sample]).value_counts().to_dict()
        weight = np.array([1/counts[p] for p in plants[sample]])
        self.global_weights = simplex_lad(P[sample]/scale[:,None],y[sample]/scale,weight)
        self.full_refinement = {}
        if refine_full:
            fullscale = np.array([scales[p] for p in plants[valid]])
            counts = pd.Series(plants[valid]).value_counts().to_dict()
            fullweight = np.array([1/counts[p] for p in plants[valid]])
            self.global_weights,audit = refine_full_lad(P[valid]/fullscale[:,None],y[valid]/fullscale,
                self.global_weights,fullweight)
            self.full_refinement["global"] = audit
        self.tables = {"plant":{},"plant_cloud":{}}
        for mode in self.tables:
            keys = self.keys(plants[valid],cloud[valid],mode)
            for key in sorted(set(keys)):
                own = valid[keys==key]
                selected = own[np.linspace(0,len(own)-1,min(len(own),group_maximum),dtype=int)]
                normalization = scales[plants[selected[0]]]
                weights = simplex_lad(P[selected]/normalization,y[selected]/normalization)
                if refine_full:
                    weights,audit = refine_full_lad(P[own]/normalization,y[own]/normalization,weights)
                    self.full_refinement[f"{mode}:{key}"] = audit
                self.tables[mode][key] = (weights,len(own))
        return self

    @staticmethod
    def keys(plants,cloud,mode):
        return np.asarray(plants,dtype=str) if mode=="plant" else np.array([f"{p}|{c}" for p,c in zip(plants,cloud)])

    def predict(self,P,plants,cloud,mode,shrink):
        return np.sum(np.asarray(P)*self.effective_weights(plants,cloud,mode,shrink),axis=1)

    def effective_weights(self,plants,cloud,mode,shrink):
        if mode=="global":
            return np.tile(self.global_weights,(len(plants),1))
        result = np.empty((len(plants),len(self.global_weights)))
        keys = self.keys(plants,cloud,mode)
        table = self.tables[mode]
        for key in set(keys):
            selected = np.flatnonzero(keys==key)
            weights,count = table.get(key,(self.global_weights,0))
            amount = count/(count+shrink) if count else 0.
            weights = amount*weights+(1-amount)*self.global_weights
            result[selected] = weights
        return result


def main():
    root = Path("artifacts/jma_gfs_history_v5")
    plan = json.loads((root/"plan.json").read_text(encoding="utf-8"))
    selection = json.loads((root/"selection.json").read_text(encoding="utf-8"))
    old = json.loads(Path("artifacts/jma_gfs_research_v4/selection.json").read_text(encoding="utf-8"))
    columns = sorted(set(selection["best"]["columns"])|set(old["best"]["columns"]))
    f = pd.read_parquet(root/"snapshot/dataset.parquet",columns=["scope_id","target_start","generation_raw"])
    excluded = plan["source_quality_exclusions"]
    f = f.loc[~f.scope_id.isin(excluded)].reset_index(drop=True)
    score_mask,_ = evaluation_cohort(f)
    windows = quarter_windows("2024-01-01")
    indices = np.concatenate([np.flatnonzero((f.target_start>=a)&(f.target_start<b)) for a,b in windows])
    P = np.column_stack([np.concatenate([np.load(root/"cv"/f"expert{i}_fold{k}.npz")["predictions"] for k in range(12)]) for i in columns])
    assert len(P)==len(indices)
    context = pd.read_parquet(root/"features.parquet",columns=["gfs1_cloud_cover","jma1_cloud_cover"])
    cloud = context.gfs1_cloud_cover.fillna(context.jma1_cloud_cover).to_numpy()[indices]
    cloud = np.where(np.isfinite(cloud),np.digitize(cloud,[30,70]),3)
    data = f.iloc[indices].reset_index(drop=True)
    y,plants = data.generation_raw.to_numpy(),data.scope_id.to_numpy()
    times = data.target_start
    fit = np.flatnonzero(times<pd.Timestamp("2024-12-30",tz="Asia/Seoul"))
    select = np.flatnonzero((times>=pd.Timestamp("2025-01-01",tz="Asia/Seoul"))&(times<pd.Timestamp("2025-12-30",tz="Asia/Seoul")))
    evaluate = np.flatnonzero(times>=pd.Timestamp("2026-01-01",tz="Asia/Seoul"))
    eligible = score_mask[indices]
    def metric(rows,pred):
        use = eligible[rows]
        return macro_wape(plants[rows][use],y[rows][use],pred[use],times.iloc[rows[use]])
    print("Fitting 2024-only LAD tables",flush=True)
    tables = WapeTables().fit(P,y,plants,cloud,fit)
    candidates=[]
    for mode in ("global","plant","plant_cloud"):
        for shrink in ((0.,) if mode=="global" else (100.,500.,2000.,10000.)):
            pred = tables.predict(P[select],plants[select],cloud[select],mode,shrink)
            candidates.append(dict(mode=mode,shrink=shrink,macro_wape_pct=metric(select,pred)["macro_plant_wape_pct"]))
    best = min(candidates,key=lambda x:x["macro_wape_pct"])
    print(json.dumps(dict(selection=best),ensure_ascii=False),flush=True)
    before = np.flatnonzero(times<pd.Timestamp("2025-12-30",tz="Asia/Seoul"))
    tables = WapeTables().fit(P,y,plants,cloud,before)
    pred = tables.predict(P[evaluate],plants[evaluate],cloud[evaluate],best["mode"],best["shrink"])
    result = dict(status="diagnostic_only_no_new_final_artifact",experts=[plan["specs"][i]["name"] for i in columns],
        selection=best,selection_candidates=candidates,cv_2026=metric(evaluate,pred),
        scored_rows=int(eligible[evaluate].sum()),minimum_generation_lag_hours=96,
        protocol="2024 fit; 2025 settings; past-only 2024-25 meta refit for 2026 retrospective evaluation",
        objective="nonnegative unit-sum least absolute deviation with equal-plant mean-actual normalization",
        local_fit_maximum_rows_per_group=256,global_fit_maximum_rows=12000,
        operational_accuracy_certified=False)
    save_json(Path("docs/reports/ver5_error_audit/direct_wape_blend.json"),result)
    print(json.dumps(dict(selection=best,cv_2026_wape=result["cv_2026"]["macro_plant_wape_pct"]),ensure_ascii=False))


if __name__=="__main__":
    main()
