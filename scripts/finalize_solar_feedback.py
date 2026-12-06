"""Compare fresh DL-only/tree-only/mixed final models on identical old targets."""
import argparse
from datetime import datetime,timezone
import gc
import hashlib
import subprocess
import sys
import time

import joblib
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from threadpoolctl import threadpool_limits

from scripts.solar_context_ensemble import ContextErrorTables,error_profiles
from scripts.solar_dataset import save_json
from scripts.solar_feedback_model import FeedbackFinalModel,apply_history_ceiling
from scripts.solar_final_data import ROOT,REPORT,BASE,load,read,build_bank
from scripts.solar_patch_transformer import PatchSolarExpert
from scripts.solar_validation import macro_wape
from scripts.solar_specialist_selection import conditional_specialists,specialist_regimes

MODEL_FAMILY="Ver10"
BUNDLE_ROOTS={}
EXTRA_BUNDLES=()
POOL_STYLE="original"

ADMISSION_REPORTS={"architectures":"variety_dl_artifact_verification.json",
    "architectures_stable":"stable_architecture_artifact_verification.json",
    "variety_ml":"variety_ml_artifact_verification.json","hgb_refined":"hgb_refined_artifact_verification.json",
    "patch":"patch_artifact_verification.json","trees":"tree_artifact_verification.json",
    "strong_control":"strong_control_artifact_verification.json","physics":"physics_artifact_verification.json"}


def admitted_columns(directory,selected):
    if directory.name not in ADMISSION_REPORTS:
        return list(range(len(selected))),[]
    from pathlib import Path
    verification=read(Path("docs/reports")/directory.parent.name/ADMISSION_REPORTS[directory.name])
    records={v["sha256"]:v for v in verification["models"]}
    retained=[];rejected=[]
    for i,candidate in enumerate(selected):
        path=directory/f"full_expert{i}.joblib"
        digest=hashlib.file_digest(path.open("rb"),"sha256").hexdigest()
        if digest not in records or "admitted_for_final" not in records[digest]:
            raise ValueError("Full-data convergence admission is missing for "+str(path))
        if records[digest]["admitted_for_final"]:
            retained.append(i)
        else:
            rejected.append(dict(name=candidate["spec"]["name"],sha256=digest,
                reason=records[digest]["rejection_reason"],artifact_preserved=str(path)))
    return retained,rejected

def greedy_members(P,y,plants,rows,names):
    """Forward selection with replacement on past OOF WAPE, not rank weights."""
    actual=np.asarray(y)[rows]
    p=np.asarray(plants)[rows]
    totals=pd.Series(actual).groupby(p).sum().to_dict()
    defined=[v for v in totals if totals[v]>0]
    weights=np.array([100/(len(defined)*totals[v]) if totals[v]>0 else 0. for v in p])
    values=P[rows]
    def cost(prediction):
        return float(np.sum(np.abs(prediction-actual)*weights))
    counts=np.zeros(P.shape[1],dtype=int)
    running=np.zeros(len(rows))
    best=float("inf")
    best_counts=counts.copy()
    history=[]
    for step in range(40):
        trials=[cost((running+values[:,j])/(step+1)) for j in range(P.shape[1])]
        chosen=int(np.argmin(trials))
        counts[chosen]+=1
        running+=values[:,chosen]
        history.append(dict(step=step+1,added=names[chosen],wape_pct=trials[chosen]))
        if trials[chosen]<best-1e-8:
            best=trials[chosen]
            best_counts=counts.copy()
    selected=np.flatnonzero(best_counts>0)
    return selected,dict(selected=[names[j] for j in selected],excluded=[n for j,n in enumerate(names) if j not in selected],
        weights={names[j]:float(best_counts[j]/best_counts.sum()) for j in selected},
        past_oof_wape_pct=best,steps=history,used_for_final_weight_initialization=False)


def run():
    f,X,scoring,benchmark=load()
    bundles=[]
    rejected=[]
    for folder,kind in (("patch","neural"),("architectures","neural"),("trees","tree"),
                        ("strong_control","tree"),("variety_ml","tree"),("hgb_refined","tree"))+EXTRA_BUNDLES:
        directory=BUNDLE_ROOTS.get(folder,ROOT/folder)
        result=np.load(directory/"selected_oof.npz")
        selected=read(directory/"experts_complete.json")["selected"]
        keep,excluded=admitted_columns(directory,selected)
        rejected.extend(excluded)
        bundles.append(dict(indices=result["indices"],P=result["predictions"][:,keep],kind=kind,
            specs=[selected[i]["spec"] for i in keep],paths=[directory/f"full_expert{i}.joblib" for i in keep]))
    bundles.sort(key=lambda bundle:0 if bundle["kind"]=="neural" else 1)
    save_json(REPORT/"full_fit_rejections.json",dict(models=rejected,
        decision_uses_cv_error_scores=False,decision_uses_full_training_sample=True,
        strict_historical_pool_selection=False,reason="full-training output convergence sanity"))
    if not all(np.array_equal(bundles[0]["indices"],v["indices"]) for v in bundles[1:]):
        raise ValueError("Neural/tree OOF keys differ")
    indices=bundles[0]["indices"]
    frame=f.iloc[indices].reset_index(drop=True)
    design=X.iloc[indices].reset_index(drop=True)
    headline=scoring[indices]
    y,plants,times=frame.generation_raw.to_numpy(),frame.scope_id.to_numpy(),frame.target_start
    from scripts.solar_evaluation_cohort import evaluation_cohort
    qualified,_=evaluation_cohort(f)
    qualified=qualified[indices]
    all_P=np.column_stack([v["P"] for v in bundles])
    specs=[s for v in bundles for s in v["specs"]]
    names=[s["name"] for s in specs]
    paths=[p for v in bundles for p in v["paths"]]
    neural_count=sum(v["P"].shape[1] for v in bundles if v["kind"]=="neural")
    first=np.arange(neural_count) if POOL_STYLE=="original" else np.arange(all_P.shape[1]-bundles[-1]["P"].shape[1],all_P.shape[1])
    pools={f"{MODEL_FAMILY}_1":first,
        f"{MODEL_FAMILY}_2":np.arange(neural_count,all_P.shape[1]),
        f"{MODEL_FAMILY}_3":np.arange(all_P.shape[1])}
    past_selection=np.flatnonzero((times>=pd.Timestamp("2025-01-01",tz="Asia/Seoul"))&
        (times<pd.Timestamp("2026-01-01",tz="Asia/Seoul"))&qualified)
    meta_selection=np.flatnonzero((times>=pd.Timestamp("2025-04-01",tz="Asia/Seoul"))&
        (times<pd.Timestamp("2026-01-01",tz="Asia/Seoul"))&qualified)
    current=np.flatnonzero(times>=pd.Timestamp("2026-01-01",tz="Asia/Seoul"))
    keep=headline[current]
    from scripts.solar_pool_diagnostics import raw_convex_pool_diagnostics
    save_json(REPORT/"raw_pool_hindsight_diagnostic.json",raw_convex_pool_diagnostics(
        all_P[current][keep],y[current][keep],plants[current][keep],names))
    cv=frame.iloc[current][["scope_id","target_start","generation_raw"]].reset_index(drop=True)
    cv["evaluation_eligible"]=keep
    # Additional fresh rows stay in auxiliary OOF; headline keys remain exact.
    original=benchmark[["scope_id","target_start","generation_raw","evaluation_eligible"]]
    keys=["scope_id","target_start"]
    paired=original.merge(cv.rename(columns={"evaluation_eligible":"fresh_eligible","generation_raw":"fresh_y"}),
        on=keys,validate="one_to_one",how="left")
    np.testing.assert_allclose(paired.generation_raw,paired.fresh_y)
    np.testing.assert_array_equal(paired.evaluation_eligible,paired.fresh_eligible)
    output=original.copy()
    choices,metrics,architectures={}, {}, []
    bank=build_bank()
    snapshot=read(ROOT/"snapshot/snapshot.json")
    excluded=snapshot["source_quality_exclusions"]
    feature_names=pq.read_schema(ROOT/"features.parquet").names
    def history(start):
        cutoff=start-pd.Timedelta(hours=96)
        return np.flatnonzero((times<cutoff)&(times>=cutoff-pd.Timedelta(days=365)))
    settings=[("global",0.)]+[(mode,shrink) for mode in ContextErrorTables.MODES for shrink in (500.,2000.)]
    for version,pool in pools.items():
        local,selection=greedy_members(all_P[:,pool],y,plants,past_selection,[names[j] for j in pool])
        selected_names=[names[pool[i]] for i in local]
        base_weights=np.array([selection["weights"][name] for name in selected_names])
        baseline=(all_P[past_selection][:,pool[local]]*base_weights).sum(axis=1)
        extra,conditional=conditional_specialists(all_P[past_selection][:,pool],y[past_selection],
            plants[past_selection],times.iloc[past_selection],np.ones(len(past_selection),dtype=bool),
            specialist_regimes(design.iloc[past_selection]),[names[j] for j in pool],existing=local,
            baseline=baseline)
        local=np.r_[local,extra].astype(int)
        selection["conditional_admission"]=conditional
        selection["final_candidate_members"]=[names[pool[i]] for i in local]
        columns=pool[local]
        P=all_P[:,columns]
        predictions={config:np.zeros(len(frame)) for config in settings}
        for start in pd.date_range("2025-04-01","2025-10-01",freq="QS",tz="Asia/Seoul"):
            rows=np.flatnonzero((times>=start)&(times<start+pd.DateOffset(months=3)))
            table=ContextErrorTables().fit(P,y,plants,design,history(start))
            for config in settings:
                predictions[config][rows]=table.predict(P[rows],plants[rows],design.iloc[rows],*config)
        trials=[dict(mode=mode,shrink=shrink,ceiling_ratio=ceiling,wape_pct=macro_wape(plants[meta_selection],y[meta_selection],
            apply_history_ceiling(predictions[(mode,shrink)][meta_selection],design.iloc[meta_selection],ceiling))
                ["macro_plant_wape_pct"]) for mode,shrink in settings for ceiling in (None,1.2,1.5)]
        best=min(trials,key=lambda v:v["wape_pct"])
        choices[version]=dict(greedy=selection,columns=columns.tolist(),best=best,candidates=trials,
            names=[names[j] for j in columns],selection_uses_only_2025=True)
        save_json(REPORT/"ensemble_selection.json",choices)
        prediction=np.zeros(len(frame))
        for start in pd.date_range("2026-01-01","2026-10-01",freq="QS",tz="Asia/Seoul"):
            rows=np.flatnonzero((times>=start)&(times<start+pd.DateOffset(months=3)))
            table=ContextErrorTables().fit(P,y,plants,design,history(start),modes=(best["mode"],))
            prediction[rows]=table.predict(P[rows],plants[rows],design.iloc[rows],best["mode"],best["shrink"])
            prediction[rows]=apply_history_ceiling(prediction[rows],design.iloc[rows],best["ceiling_ratio"])
        metrics[version]=macro_wape(plants[current][keep],y[current][keep],prediction[current][keep],times.iloc[current[keep]])
        metrics[version]["passes_target_10pct"]=metrics[version]["macro_plant_wape_pct"]<10.
        pairs=frame.iloc[current][keys].copy()
        pairs[version]=prediction[current]
        output=output.merge(pairs,on=keys,validate="one_to_one",how="left")
        final=ContextErrorTables().fit(P,y,plants,design,history(pd.Timestamp("2026-11-01",tz="Asia/Seoul")),
            full=True,modes=(best["mode"],))
        experts=[joblib.load(paths[j]) for j in columns]
        if any(e.fitted_rows!=len(f) for e in experts):
            raise ValueError("Selected final expert omitted fresh normal rows")
        if any(set(e.scales)&set(excluded) for e in experts):
            raise ValueError("Final expert contains a source-QC excluded plant")
        model=FeedbackFinalModel(version,experts,[names[j] for j in columns],feature_names,
            excluded,final,best["mode"],best["shrink"],
            bank=bank if any(isinstance(e,PatchSolarExpert) for e in experts) else None)
        model.training_rows=len(f)
        model.ceiling_ratio=best["ceiling_ratio"]
        path=ROOT/f"{version}.joblib"
        joblib.dump(model,path,compress=3)
        descriptions=[]
        for expert in experts:
            spec=dict(expert.spec,family=expert.spec.get("architecture","patch_transformer")
                if isinstance(expert,PatchSolarExpert) else expert.spec.get("family","lightgbm"),topic="weather_history")
            estimator=next(iter(expert.models.values())).model if hasattr(expert,"models") else getattr(expert,"model",None)
            params=dict(expert.spec) if isinstance(expert,PatchSolarExpert) else estimator.get_params()
            features=sorted(set().union(*(set(v.columns) for v in expert.models.values()))) if hasattr(expert,"models") else expert.columns
            descriptions.append(dict(name=expert.spec["name"],spec=spec,params=params,input_features=features,
                input_features_by_plant={p:v.columns for p,v in expert.models.items()} if hasattr(expert,"models") else None,
                training_rows=expert.training_rows,fitted_rows=expert.fitted_rows,training_start=expert.training_start,
                actual_training_epochs=getattr(expert,"epochs",None),
                neural_parameter_count=sum(v.size for v in expert.weights_numpy.values())
                    if isinstance(expert,PatchSolarExpert) else None,
                training_end=expert.training_end,per_plant_model_count=len(expert.models) if hasattr(expert,"models") else 1,
                training_device=getattr(expert,"training_device",
                    "AMD OpenCL GPU" if params.get("device_type")=="gpu" else "CPU"),
                preprocessing=dict(own_training_positive_p99=expert.scales,
                    static_mean=expert.mean.tolist(),static_std=expert.std.tolist(),static_missing_indicators=True,
                    weather_context_hours=24,power_context_lags=[119,96],
                    weather_scaling=[40.,100.,15.,40.,100.,15.,40.,100.,1000.,40.,100.,1000.])
                        if isinstance(expert,PatchSolarExpert) else dict(own_training_positive_p99=expert.scales,
                            native_numeric_missing=getattr(expert,"imputer",None) is None,
                            imputation_strategy=getattr(getattr(expert,"imputer",None),"strategy",None),
                            forecast_value_quality_policy=getattr(expert,'weather_quality_policy',None),
                            imputation_missing_indicators=getattr(getattr(expert,"imputer",None),"add_indicator",False)),
                neural_parameter_shapes={k:list(v.shape) for k,v in expert.weights_numpy.items()}
                    if isinstance(expert,PatchSolarExpert) else None,
                sequence_features=read(REPORT/"weather_context_manifest.json") if isinstance(expert,PatchSolarExpert) else None,
                regional_forecast_context=expert.regional_context.summary(expert.spec["regional_radius_km"])
                    if hasattr(expert,"regional_context") and expert.spec.get("regional_radius_km") else None,
                known48_forecast_context=expert.regional_context.future48_summary()
                    if hasattr(expert,"regional_context") and expert.spec.get("future48_context") else None))
        architectures.append(dict(version=version,sha256=hashlib.file_digest(path.open("rb"),"sha256").hexdigest(),
            experts=descriptions,meta_weight_method="conditional_error_lad",mode=model.mode,shrink=model.shrink,
            output_equation="max(0, weighted expert sum); optional past-30-day p99 ceiling; solar night = 0",
            output_ceiling_ratio=model.ceiling_ratio,ceiling_capacity_certified=False,
            stack_input_features=["plant","forecast_cloud","solar_elevation","JMA_GFS_cloud_difference","past_zero_fraction",
                "forecast_temperature","forecast_wind_ms","forecast_module_temperature_proxy","solar_azimuth_sin","GFS_24h_48h_cloud_revision"],
            condition_search_count=len(settings)*3,
            additional_condition_contract=dict(temperature_cuts_c=[10,28],wind_cuts_ms=[2,6],
                module_temperature_proxy="T + GFS_GHI / (25 + 6.84 * wind_ms)",module_temperature_cuts_c=[35,50],
                azimuth_sin_cuts=[-.15,.15],gfs_cloud_revision_cuts_pct=[10,30],
                module_temperature_measured=False,unknown_bucket=3),weight_tables=dict(
                global_weights=dict(zip(model.names,map(float,final.global_weights))),
                conditional_tables={key:dict(rows=n,weights=dict(zip(model.names,map(float,w))))
                    for key,(w,n) in final.tables.get(model.mode,{}).items()},audit=final.audit)))
        print(dict(stage="final_model",version=version,cv_wape_pct=metrics[version]["macro_plant_wape_pct"],
            selected_experts=len(experts)),flush=True)
        # A separate optional meta-regressor can later use these actual past
        # OOF predictions. Q1 has no earlier OOF weights and uses uniform fallback.
        from scripts.solar_residual_meta import ensemble_replay
        replay=ensemble_replay(P,predictions[(best['mode'],best['shrink'])],prediction,times,design,best['ceiling_ratio'])
        replay_dir=ROOT/'ensemble_oof';replay_dir.mkdir(exist_ok=True)
        np.savez_compressed(replay_dir/f'{version}.npz',indices=indices,predictions=replay,
            names=np.asarray(model.names),base_artifact_sha256=architectures[-1]['sha256'],
            snapshot_sha256=read(ROOT/'data_ready.json')['snapshot_sha256'],
            evaluation_eligible=qualified,headline_scoring=headline)
        del experts,model
        gc.collect()
    output.to_parquet(ROOT/"cv_final_predictions.parquet",index=False)
    save_json(REPORT/"fitted_architecture.json",architectures)
    save_json(REPORT/"error_condition_profiles.json",error_profiles(frame.iloc[current].reset_index(drop=True),
        design.iloc[current].reset_index(drop=True),all_P[current],names,keep))
    evaluation=dict(final_models=metrics,selected_from_2025_cv=min(choices,key=lambda k:choices[k]["best"]["wape_pct"]),
        final_training_rows=len(f),retained_plants=f.scope_id.nunique(),excluded_plants=len(excluded),
        final_training_range=["2022-01-01","2026-10-31"],scored_rows=int(scoring.sum()),
        primary_metric="arithmetic mean per-plant WAPE percent",paired_cv_targets_identical=True,
        quality_cohort_revision=read(ROOT/"data_ready.json").get("quality_cohort_revision"),
        fresh_blind_test=False,hyperparameter_and_meta_scores_use_only_2025=True,
        post_fit_admission_uses_training_convergence_through_2026_october=True,
        strict_nested_temporal_validation=False,meta_selection_period="2025-04-01 through 2025-12-31",
        meta_refresh="quarterly, past OOF only, 365 days, 96h embargo",target_less_than_pct=10.)
    evaluation["target_reached"]=any(v["passes_target_10pct"] for v in metrics.values())
    save_json(REPORT/"evaluation.json",evaluation)
    save_json(ROOT/"assembled.json",dict(versions=list(pools),artifact_sha256={v["version"]:v["sha256"] for v in architectures}))


def verify():
    from scripts.solar_history_models import predict_with_frozen_training_history
    versions=read(ROOT/"assembled.json")["versions"]
    frame=pd.read_parquet(BASE/"forward_validation/forecasts.parquet")
    fitted={v["scope_id"] for v in read(ROOT/"snapshot/snapshot.json")["mapping"]}
    frame=frame.loc[frame.scope_id.isin(fitted)].reset_index(drop=True)
    actual=pd.read_parquet(BASE/"forward_validation/actual.parquet")
    warmup=pd.read_parquet(BASE/"forward_validation/history_warmup.parquet")
    history=pd.concat([warmup,actual],ignore_index=True)
    old=pd.read_parquet("artifacts/jma_gfs_wape_v6/forward_validation/matched_predictions.parquet")
    removed_november=old.loc[old.evaluation_eligible & ~old.scope_id.isin(fitted)]
    excluded=set(read(ROOT/"snapshot/snapshot.json")["source_quality_exclusions"])
    if not set(removed_november.scope_id)<=excluded:
        raise ValueError("November target disappeared without source-QC exclusion")
    old=old.loc[old.scope_id.isin(fitted)].reset_index(drop=True)
    keys=["scope_id","target_start"]
    november=old[keys+["generation_raw","evaluation_eligible"]].copy()
    profiles={}
    (ROOT/"forward_validation").mkdir(exist_ok=True)
    for filename in ("history_warmup.parquet","history_warmup.json"):
        import shutil
        shutil.copy2(BASE/"forward_validation"/filename,ROOT/"forward_validation"/filename)
    for version in versions:
        model=joblib.load(ROOT/f"{version}.joblib")
        output,weights=predict_with_frozen_training_history(model,frame,ROOT,extra_history=history)
        if not np.isfinite(output.prediction_raw).all() or (output.prediction_raw<0).any():
            raise ValueError("Invalid artifact predictions")
        np.testing.assert_allclose(weights.sum(axis=1),1.,atol=1e-6)
        if (weights.to_numpy()<0).any():
            raise ValueError("Negative mixture weights")
        columns=output[keys+["prediction_raw"]].rename(columns={"prediction_raw":version})
        november=november.merge(columns,on=keys,how="left",validate="one_to_one")
        sample=frame.loc[frame.target_start<pd.Timestamp("2026-11-04",tz="Asia/Seoul")].reset_index(drop=True)
        baseline,base_weights=predict_with_frozen_training_history(model,sample,ROOT,extra_history=history)
        chosen=np.arange(0,len(sample),7)
        small,small_weights=predict_with_frozen_training_history(model,sample.iloc[chosen].reset_index(drop=True),ROOT,extra_history=history)
        np.testing.assert_allclose(baseline.prediction_raw.to_numpy()[chosen],small.prediction_raw,rtol=2e-5,atol=1e-4)
        np.testing.assert_allclose(base_weights.to_numpy()[chosen],small_weights.to_numpy(),atol=1e-6)
        day=sample.target_start.dt.tz_convert("Asia/Seoul").dt.hour.between(7,17)
        profiles[version]=dict(forecast_date="2026-11-03",plants=sample.scope_id.nunique(),rows=len(sample),
            daylight_mean_weights=base_weights.loc[day].mean().to_dict(),conditional_not_permanent_percentages=True)
        if hasattr(model,'residual_meta'):
            profiles[version]['weights_describe_base_only']=True
            profiles[version]['residual_strength']=model.residual_strength
            profiles[version]['mean_absolute_correction_by_plant']=output.assign(
                absolute_correction=output.additive_correction_raw.abs()).groupby('scope_id').absolute_correction.mean().to_dict()
        del model
        gc.collect()
    if november[versions].isna().any().any():
        raise ValueError("Missing predictions on old November benchmark")
    november.to_parquet(ROOT/"forward_validation/matched_predictions.parquet",index=False)
    use=november.evaluation_eligible
    evaluation=read(REPORT/"evaluation.json")
    previous=read("artifacts/jma_gfs_wape_v6/evaluation.json")["forward_evaluation"]
    evaluation["forward_evaluation"]=dict(models={version:macro_wape(november.scope_id[use],november.generation_raw[use],
        november[version][use],november.target_start[use]) for version in versions},scored_rows=int(use.sum()),
        paired_november_targets_identical=True,fresh_blind_test=False,used_to_select_model=False,
        original_november_scored_rows=int(use.sum())+len(removed_november),
        source_quality_removed_scored_rows=len(removed_november),
        start="2026-11-03T00:00:00+09:00",end_exclusive="2026-11-29T00:00:00+09:00",
        db_snapshot_at=previous["db_snapshot_at"],db_transaction_snapshot=previous["db_transaction_snapshot"],
        frozen_forecast_sha256=hashlib.file_digest((BASE/"forward_validation/forecasts.parquet").open("rb"),"sha256").hexdigest(),
        frozen_actual_sha256=hashlib.file_digest((BASE/"forward_validation/actual.parquet").open("rb"),"sha256").hexdigest())
    save_json(REPORT/"evaluation.json",evaluation)
    save_json(REPORT/"final_artifact_weight_profiles.json",profiles)
    save_json(REPORT/"verification.json",dict(final_artifact_inference_verified=True,
        reloaded_models_verified=True,batch_invariance_verified=True,unit_sum_nonnegative_weights=True,
        finite_nonnegative_predictions=True,paired_cv_targets_identical=True,paired_november_targets_identical=True,
        source_availability_historically_verified=False))
    save_json(ROOT/"experiment_complete.json",dict(**read(ROOT/"assembled.json"),verified=True,
        completed_at=datetime.now(timezone.utc).isoformat()))


def main():
    global EXTRA_BUNDLES
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wait",action="store_true")
    args=parser.parse_args()
    if args.wait:
        while not all((ROOT/folder/"experts_complete.json").exists() for folder in
                      ("patch","architectures","trees","strong_control","variety_ml","hgb_refined")):
            time.sleep(15)
    with threadpool_limits(limits=3):
        for kind in ("ml","dl","hgb","tree","strong","patch"):
            subprocess.run([sys.executable,"-u","-m","scripts.verify_solar_variety_artifacts","--kind",kind],check=True)
        if not (ROOT/"architectures_stable/experts_complete.json").exists():
            subprocess.run([str((ROOT.parent/"amd_dml/env/Scripts/python.exe").resolve()),"-u","-m",
                "scripts.train_solar_stable_architectures"],check=True)
        subprocess.run([sys.executable,"-u","-m","scripts.verify_solar_variety_artifacts","--kind","stable"],check=True)
        EXTRA_BUNDLES=(("architectures_stable","neural"),)
        run()
        verify()


if __name__=="__main__":
    main()
