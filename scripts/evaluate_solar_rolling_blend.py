"""Monthly past-only LAD weight updates; settings selected using 2025 only."""
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from scripts.evaluate_solar_wape_blend import WapeTables
from scripts.solar_dataset import save_json
from scripts.solar_validation import quarter_windows,macro_wape
from scripts.solar_evaluation_cohort import evaluation_cohort


def past_month_indices(times,start,days):
    cutoff = pd.Timestamp(start)-pd.Timedelta(hours=96)
    lower = cutoff-pd.Timedelta(days=days)
    return np.flatnonzero((times<cutoff)&(times>=lower))


def main():
    root = Path("artifacts/jma_gfs_history_v5")
    cache = root/"rolling_lad_diagnostic"
    cache.mkdir(exist_ok=True)
    plan = json.loads((root/"plan.json").read_text(encoding="utf-8"))
    selection = json.loads((root/"selection.json").read_text(encoding="utf-8"))
    old = json.loads(Path("artifacts/jma_gfs_research_v4/selection.json").read_text(encoding="utf-8"))
    columns = sorted(set(selection["best"]["columns"])|set(old["best"]["columns"]))
    f = pd.read_parquet(root/"snapshot/dataset.parquet",columns=["scope_id","target_start","generation_raw"])
    f = f.loc[~f.scope_id.isin(plan["source_quality_exclusions"])].reset_index(drop=True)
    eligible,_ = evaluation_cohort(f)
    indices = np.concatenate([np.flatnonzero((f.target_start>=a)&(f.target_start<b)) for a,b in quarter_windows("2024-01-01")])
    P = np.column_stack([np.concatenate([np.load(root/"cv"/f"expert{i}_fold{k}.npz")["predictions"] for k in range(12)]) for i in columns])
    assert len(P)==len(indices)
    context = pd.read_parquet(root/"features.parquet",columns=["gfs1_cloud_cover","jma1_cloud_cover"])
    cloud = context.gfs1_cloud_cover.fillna(context.jma1_cloud_cover).to_numpy()[indices]
    cloud = np.where(np.isfinite(cloud),np.digitize(cloud,[30,70]),3)
    data = f.iloc[indices].reset_index(drop=True)
    y,plants,times = data.generation_raw.to_numpy(),data.scope_id.to_numpy(),data.target_start
    eligible = eligible[indices]
    del context,f
    configs = [(mode,shrink) for mode in ("global","plant","plant_cloud")
               for shrink in ((0.,) if mode=="global" else (100.,500.,2000.,10000.))]

    def tables_for(start,days):
        path = cache/f"{start.date()}_{days}.joblib"
        if path.exists():
            return joblib.load(path)
        train = past_month_indices(times,start,days)
        assert times.iloc[train].max()<start-pd.Timedelta(hours=96)
        tables = WapeTables().fit(P,y,plants,cloud,train,global_maximum=6000,group_maximum=128)
        joblib.dump(tables,path,compress=3)
        print(json.dumps(dict(month=str(start.date()),window_days=days,meta_rows=len(train),
            latest_meta_label=str(times.iloc[train].max())),ensure_ascii=False),flush=True)
        return tables

    def score(rows,pred):
        use = eligible[rows]
        return macro_wape(plants[rows][use],y[rows][use],pred[use],times.iloc[rows[use]])

    selection_rows = np.flatnonzero((times>=pd.Timestamp("2025-01-01",tz="Asia/Seoul"))&
        (times<pd.Timestamp("2025-12-30",tz="Asia/Seoul")))
    candidates=[]
    for days in (30,60,90,180,365):
        predictions = {c:np.zeros(len(times)) for c in configs}
        for start in pd.date_range("2025-01-01","2025-12-01",freq="MS",tz="Asia/Seoul"):
            end = start+pd.offsets.MonthBegin(1)
            rows = np.flatnonzero((times>=start)&(times<end))
            tables = tables_for(start,days)
            for mode,shrink in configs:
                predictions[(mode,shrink)][rows] = tables.predict(P[rows],plants[rows],cloud[rows],mode,shrink)
        for (mode,shrink),pred in predictions.items():
            candidates.append(dict(window_days=days,mode=mode,shrink=shrink,
                macro_wape_pct=score(selection_rows,pred[selection_rows])["macro_plant_wape_pct"]))
        save_json(cache/"selection_progress.json",dict(candidates=candidates))
    best = min(candidates,key=lambda c:c["macro_wape_pct"])
    print(json.dumps(dict(selection=best),ensure_ascii=False),flush=True)
    pred = np.zeros(len(times))
    for start in pd.date_range("2026-01-01","2026-10-01",freq="MS",tz="Asia/Seoul"):
        end = start+pd.offsets.MonthBegin(1)
        rows = np.flatnonzero((times>=start)&(times<end))
        tables = tables_for(start,best["window_days"])
        pred[rows] = tables.predict(P[rows],plants[rows],cloud[rows],best["mode"],best["shrink"])
    evaluate = np.flatnonzero(times>=pd.Timestamp("2026-01-01",tz="Asia/Seoul"))
    result = dict(status="diagnostic_only_pending_final_artifact",selection=best,selection_candidates=candidates,
        cv_2026=score(evaluate,pred[evaluate]),scored_rows=int(eligible[evaluate].sum()),
        experts=[plan["specs"][i]["name"] for i in columns],expert_indices=columns,
        minimum_meta_label_lag_hours=96,minimum_generation_feature_lag_hours=96,
        global_fit_maximum_rows=6000,local_fit_maximum_rows=128,
        protocol="Monthly weights fitted only on past OOF predictions and labels at least 96h old. Window and shrinkage selected by 2025; unchanged 2026 score population.",
        fresh_blind_test=False,operational_accuracy_certified=False)
    save_json(Path("docs/reports/ver5_error_audit/rolling_wape_blend.json"),result)
    np.savez_compressed(cache/"cv_predictions.npz",indices=indices[evaluate],predictions=pred[evaluate])
    print(json.dumps(dict(selection=best,cv_2026_wape=result["cv_2026"]["macro_plant_wape_pct"]),ensure_ascii=False))


if __name__=="__main__":
    main()
