"""Prepare LAD meta models, then assemble immutable Ver6 full-history artifacts."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

import joblib
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from threadpoolctl import threadpool_limits

from scripts.evaluate_solar_wape_blend import WapeTables
from scripts.evaluate_solar_rolling_blend import past_month_indices
from scripts.solar_wape_models import WapeTableStack,MonthlyCVTableStack
from scripts.solar_history_models import HistoryModel
from scripts.solar_dataset import save_json
from scripts.solar_validation import quarter_windows,macro_wape,past_unit_scales
from scripts.solar_evaluation_cohort import evaluation_cohort,POLICY


SOURCE = Path("artifacts/jma_gfs_history_v5")
OUTPUT = Path("artifacts/jma_gfs_wape_v6")
VERSIONS = ("Ver6_1","Ver6_2","Ver6_3")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def signature():
    sources = ["scripts/solar_wape_models.py","scripts/evaluate_solar_wape_blend.py",
        "scripts/train_solar_wape_final.py","scripts/evaluate_solar_rolling_blend.py"]
    code = "".join(Path(p).read_text(encoding="utf-8") for p in sources)
    evidence = [read(SOURCE/"snapshot/snapshot.json")["sha256"],
        read(Path("docs/reports/ver5_error_audit/direct_wape_blend.json"))["selection"],
        read(Path("docs/reports/ver5_error_audit/rolling_wape_blend_initial_90.json"))["selection"],
        read(Path("docs/reports/ver5_error_audit/rolling_wape_blend.json"))["selection"]]
    columns=read(Path("docs/reports/ver5_error_audit/rolling_wape_blend_initial_90.json"))["expert_indices"]
    evidence.append({i:read(SOURCE/"cv"/f"expert{i}_fold11.json")["cache_signature"] for i in columns})
    return hashlib.sha256((code+json.dumps(evidence,sort_keys=True)).encode()).hexdigest()


def prepare():
    OUTPUT.mkdir(parents=True,exist_ok=True)
    identity = signature()
    if (OUTPUT/"prepared.json").exists() and read(OUTPUT/"prepared.json")["signature"]==identity:
        return
    plan = read(SOURCE/"plan.json")
    static = read(Path("docs/reports/ver5_error_audit/direct_wape_blend.json"))
    rolling = read(Path("docs/reports/ver5_error_audit/rolling_wape_blend_initial_90.json"))
    expanded = read(Path("docs/reports/ver5_error_audit/rolling_wape_blend.json"))
    columns = rolling["expert_indices"]
    names = [plan["specs"][i]["name"] for i in columns]
    if names!=static["experts"]:
        raise ValueError("Static and rolling expert pools differ")
    f = pd.read_parquet(SOURCE/"snapshot/dataset.parquet",columns=["scope_id","target_start","generation_raw"])
    f = f.loc[~f.scope_id.isin(plan["source_quality_exclusions"])].reset_index(drop=True)
    eligible,cohort = evaluation_cohort(f)
    context = pd.read_parquet(SOURCE/"features.parquet",columns=["gfs1_cloud_cover","jma1_cloud_cover","solar_elevation","clear_ghi"])
    assert len(context)==len(f)==2110450
    context["forecast_month"] = f.target_start.dt.tz_convert("Asia/Seoul").dt.month.to_numpy(dtype="int8")
    context.to_parquet(OUTPUT/"features.parquet",index=False)
    idx = np.concatenate([np.flatnonzero((f.target_start>=a)&(f.target_start<b)) for a,b in quarter_windows("2024-01-01")])
    P = np.column_stack([np.concatenate([np.load(SOURCE/"cv"/f"expert{i}_fold{k}.npz")["predictions"] for k in range(12)]) for i in columns])
    assert len(P)==len(idx)
    P[~np.isfinite(past_unit_scales(f,idx,{}))] = 0
    data = f.iloc[idx].reset_index(drop=True)
    y,plants,times = data.generation_raw.to_numpy(),data.scope_id.to_numpy(),data.target_start
    cloud = context.gfs1_cloud_cover.fillna(context.jma1_cloud_cover).to_numpy()[idx]
    cloud = np.where(np.isfinite(cloud),np.digitize(cloud,[30,70]),3)
    before = np.flatnonzero(times<pd.Timestamp("2025-12-30",tz="Asia/Seoul"))
    scales = pd.DataFrame({"p":plants[before],"y":y[before]}).groupby("p").y.mean().to_dict()
    s,r,t = static["selection"],rolling["selection"],expanded["selection"]
    print("Preparing static past-only CV weights",flush=True)
    table = WapeTables().fit(P,y,plants,cloud,before)
    cv_static = WapeTableStack(names,table,s["mode"],s["shrink"],scales)
    by_month = {month:joblib.load(SOURCE/"rolling_lad_diagnostic"/f"2026-{month:02d}-01_{r['window_days']}.joblib") for month in range(1,11)}
    cv_rolling = MonthlyCVTableStack(names,by_month,r["mode"],r["shrink"],scales,r["window_days"])
    short_month = {month:joblib.load(SOURCE/"rolling_lad_diagnostic"/f"2026-{month:02d}-01_{t['window_days']}.joblib") for month in range(1,11)}
    cv_short = MonthlyCVTableStack(names,short_month,t["mode"],t["shrink"],scales,t["window_days"])
    evaluate = np.flatnonzero(times>=pd.Timestamp("2026-01-01",tz="Asia/Seoul"))
    scored = eligible[idx[evaluate]]
    metrics={}
    for version,stack,expected in ((VERSIONS[0],cv_static,static),(VERSIONS[1],cv_rolling,rolling),(VERSIONS[2],cv_short,expanded)):
        pred = stack.predict(P[evaluate],context.iloc[idx[evaluate]],plants[evaluate])
        metric = macro_wape(plants[evaluate][scored],y[evaluate][scored],pred[scored],times.iloc[evaluate[scored]])
        if not np.isclose(metric["macro_plant_wape_pct"],expected["cv_2026"]["macro_plant_wape_pct"],rtol=0,atol=1e-6):
            raise ValueError("Deployable CV stack does not reproduce the frozen diagnostic")
        metrics[version]=metric
        joblib.dump(stack,OUTPUT/f"{version}_cv_stack.joblib",compress=3)
    print("Refining final static weights against all causal OOF rows",flush=True)
    with threadpool_limits(limits=2):
        final_static = WapeTables().fit(P,y,plants,cloud,np.arange(len(y)),refine_full=True)
        recent = past_month_indices(times,pd.Timestamp("2026-11-01",tz="Asia/Seoul"),r["window_days"])
        print("Refining final rolling weights against every row in the chosen past window",flush=True)
        final_rolling = WapeTables().fit(P,y,plants,cloud,recent,global_maximum=6000,group_maximum=128,refine_full=True)
        short = past_month_indices(times,pd.Timestamp("2026-11-01",tz="Asia/Seoul"),t["window_days"])
        final_short = WapeTables().fit(P,y,plants,cloud,short,global_maximum=6000,group_maximum=128,refine_full=True)
    for version,table,config,rows in ((VERSIONS[0],final_static,s,np.arange(len(y))),
                                    (VERSIONS[1],final_rolling,r,recent),(VERSIONS[2],final_short,t,short)):
        stack = WapeTableStack(names,table,config["mode"],config["shrink"],table.scales,config.get("window_days"))
        stack.meta_training_rows=len(rows)
        stack.meta_training_start=str(times.iloc[rows].min())
        stack.meta_training_end=str(times.iloc[rows].max())
        joblib.dump(stack,OUTPUT/f"{version}_final_stack.joblib",compress=3)
    plan.update(family="Ver6",final_versions=list(VERSIONS),strict_target_less_than_pct=10,
        input_matrix_cache="meta context only; base experts use original Ver5 engineered columns",
        engineered_base_feature_columns=pq.read_schema(SOURCE/"features.parquet").names,
        base_expert_results_reused_from=["Ver4","Ver5"],selected_expert_indices=columns,
        new_base_hpo_trials=0,meta_selection_candidates=len(static["selection_candidates"])+len(expanded["selection_candidates"]),
        final_meta_training="All causal OOF rows for static weights; every available past row in the selected rolling window for monthly weights. Numerical LAD refinement uses all these rows.",
        rolling_window_candidates=sorted({c["window_days"] for c in expanded["selection_candidates"]}),
        conservative_search_space=[90,180,365],expanded_search_space=[30,60,90,180,365],
        rolling_meta_update_protocol="monthly; only OOF labels strictly older than month-start minus 96h",
        current_artifact_weight_month="2026-11; monthly rolling CV requires refreshing weights for subsequent months")
    save_json(OUTPUT/"plan.json",plan)
    save_json(OUTPUT/"evaluation_cohort.json",cohort)
    base = read(SOURCE/"evaluation.json")
    report=dict(primary_metric="macro equal-plant WAPE percent",target_less_than_pct=10.,
        evaluation_cohort_policy=POLICY,unit_policy=base["unit_policy"],
        final_training_range=["2022-01-01","2026-10-31"],final_training_rows=len(f),
        quality_exclusions=base["quality_exclusions"],individual_models=base["individual_models"],
        final_models=metrics,selected_from_2025_cv=min(zip(VERSIONS,(s,r,t)),key=lambda item:item[1]["macro_wape_pct"])[0],
        input_regime="JMA/GFS plus own generation at least 96h old; historical release assumed within 24h after interval end",
        sequential_generation_state_validation=True,
        variant_protocols={VERSIONS[0]:"2024 fit / 2025 setting choice / 2024-25 refit for fixed 2026 CV weights",
            VERSIONS[1]:"Conservative search space 90/180/365 days selected using 2025; 2026 weights refitted monthly using labels at least 96h older than month start",
            VERSIONS[2]:"Expanded 30/60/90/180/365-day search selected using 2025; 2026 weights refitted monthly using labels at least 96h older than month start"})
    save_json(OUTPUT/"evaluation.json",report)
    chosen = dict(zip(VERSIONS,(s,r,t)))[report["selected_from_2025_cv"]]
    save_json(OUTPUT/"selection.json",dict(best=dict(columns=columns,count=len(columns),correction=False,
        macro_wape_pct=chosen["macro_wape_pct"]),candidates=dict(static=static["selection_candidates"],conservative_rolling=rolling["selection_candidates"],expanded_rolling=expanded["selection_candidates"])))
    save_json(OUTPUT/"prepared.json",dict(signature=identity,versions=list(VERSIONS),
        final_base_training_rows=len(f),base_source_cutoff="2026-10-31",cv_scores=metrics))


def assemble():
    prepared = read(OUTPUT/"prepared.json")
    if prepared["signature"]!=signature():
        raise ValueError("Prepared numerical model source changed; prepare again")
    marker = read(SOURCE/"experiment_complete.json")
    if not marker["verified"]:
        raise ValueError("Finish verified Ver5 full-history models before assembling Ver6")
    if (OUTPUT/"experiment_complete.json").exists():
        existing = read(OUTPUT/"experiment_complete.json")
        if all(hashlib.sha256((OUTPUT/f"{v}.joblib").read_bytes()).hexdigest()==existing["artifact_sha256"][v] for v in VERSIONS):
            return
        raise ValueError("Previously verified Ver6 artifact changed")
    for folder in ("snapshot","cv","tuning"):
        shutil.copytree(SOURCE/folder,OUTPUT/folder,dirs_exist_ok=True,ignore=shutil.ignore_patterns("*.lock"))
    shutil.copy2(SOURCE/"quality_inventory.json",OUTPUT/"quality_inventory.json")
    warmup = OUTPUT/"forward_validation"
    warmup.mkdir(exist_ok=True)
    for name in ("history_warmup.parquet","history_warmup.json"):
        shutil.copy2(SOURCE/"forward_validation"/name,warmup/name)
    plan=read(OUTPUT/"plan.json")
    f=pd.read_parquet(OUTPUT/"snapshot/dataset.parquet",columns=["scope_id","generation_raw"])
    f=f.loc[~f.scope_id.isin(plan["source_quality_exclusions"])].reset_index(drop=True)
    experts={}
    for i in plan["selected_expert_indices"]:
        source=(SOURCE if i>=40 else Path("artifacts/jma_gfs_research_v4"))/"full"/f"expert{i}.joblib"
        model=joblib.load(source)
        if model.training_rows!=len(f):
            raise ValueError("Base expert was not fitted on every retained historical row")
        if model.params!=read(SOURCE/"tuning"/f"expert{i}.json")["params"]:
            raise ValueError("Final base expert parameters differ from its frozen CV teacher")
        experts[plan["specs"][i]["name"]]=model
        destination=OUTPUT/"full"/source.name
        destination.parent.mkdir(exist_ok=True)
        shutil.copy2(source,destination)
    for version in VERSIONS:
        stack=joblib.load(OUTPUT/f"{version}_final_stack.joblib")
        model=HistoryModel(version,experts,stack,plan["engineered_base_feature_columns"],plan["source_quality_exclusions"])
        model.complete_meta_scales(f.generation_raw,f.scope_id)
        temporary=OUTPUT/f"{version}.assembling.joblib"
        joblib.dump(model,temporary,compress=3)
        temporary.replace(OUTPUT/f"{version}.joblib")
    print(f"Assembled {len(VERSIONS)} Ver6 artifacts; independent export verification is still required",flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prepare-only",action="store_true")
    p.add_argument("--assemble-only",action="store_true")
    args=p.parse_args()
    if not args.assemble_only:
        prepare()
    if not args.prepare_only:
        assemble()


if __name__=="__main__":
    main()
