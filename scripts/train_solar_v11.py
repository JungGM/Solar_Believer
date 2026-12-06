"""After verified Ver10 publication, train fresh physics experts if WAPE >=10%."""
import argparse
import gc
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from scripts.solar_dataset import save_json
from scripts.solar_evaluation_cohort import evaluation_cohort
from scripts.solar_final_data import ROOT as SOURCE, REPORT as SOURCE_REPORT, load, read
from scripts.solar_patch_transformer import static_frame
from scripts.solar_validation import macro_wape
from scripts.solar_v11_experts import Ver11PhysicsExpert
from scripts.solar_specialist_selection import conditional_specialists,specialist_regimes

ROOT=Path("artifacts/jma_gfs_physics_v11")
REPORT=Path("docs/reports/jma_gfs_physics_v11")
REFINEMENT_AXES=(("learning_rate",(.01,.04,.08)),("reg_lambda",(0.,30.)))


def configurations():
    labels=dict(orientation="경사면일사_방향",cooling="온도풍속_냉각",cloud_layers="다층구름_투과",all="전체기상_확장물리")
    specs=[]
    for theme,label in labels.items():
        for response in ("raw","adaptive","adaptive_clear_ratio"):
            for leaves,rate in ((31,.04),(127,.02)):
                specs.append(dict(name=f"{label}_{response}_LightGBM_L{leaves}",family="lightgbm",topic="all",
                    engineering_theme=theme,response=response,leaves=leaves,learning_rate=rate,
                    iterations=600,reg_lambda=10.,min_leaf=50))
    for quantile in (.35,.65):
        specs.append(dict(name=f"전체기상_과거규모보정_Q{int(quantile*100)}_LightGBM",
            family="lightgbm",topic="all",engineering_theme="all",response="adaptive",leaves=63,
            learning_rate=.04,iterations=600,reg_lambda=10.,min_leaf=50,quantile=quantile))
    for regime,label,responses in (("jma_only","JMA장기기상",("raw","adaptive")),
                                   ("gfs_only","GFS일사기상",("adaptive",))):
        for response in responses:
            for leaves,rate in ((31,.04),(127,.02)):
                specs.append(dict(name=f"{label}_{response}_LightGBM_L{leaves}",family="lightgbm",topic="all",
                    engineering_theme="all",input_regime=regime,response=response,leaves=leaves,
                    learning_rate=rate,iterations=600,reg_lambda=10.,min_leaf=50))
    for response,regime,leaves,rate in (("raw","jma_gfs",63,.04),("adaptive","jma_gfs",127,.02),
                                      ("adaptive","jma_only",63,.04)):
        specs.append(dict(name=f"주간출력학습_{regime}_{response}_LightGBM_L{leaves}",family="lightgbm",topic="all",
            engineering_theme="all",input_regime=regime,response=response,leaves=leaves,learning_rate=rate,
            iterations=600,reg_lambda=10.,min_leaf=50,daylight_loss=True))
    for response,leaves,rate in (("raw",63,.04),("adaptive",127,.02)):
        specs.append(dict(name=f"요일운영_전체기상_{response}_LightGBM_L{leaves}",family="lightgbm",topic="all",
            engineering_theme="all",response=response,leaves=leaves,learning_rate=rate,
            iterations=600,reg_lambda=10.,min_leaf=50,calendar_features=True))
    for radius in (75.,150.):
        for response in ("raw","adaptive"):
            specs.append(dict(name=f"인접지역_예보공간차이_{int(radius)}km_{response}_LightGBM_L63",
                family="lightgbm",topic="all",engineering_theme="all",response=response,leaves=63,
                learning_rate=.04,iterations=600,reg_lambda=10.,min_leaf=50,regional_radius_km=radius))
    for response in ("raw","adaptive"):
        for leaves,rate in ((31,.04),(127,.02)):
            specs.append(dict(name=f"고정리드_48h예보문맥_{response}_LightGBM_L{leaves}",family="lightgbm",
                topic="all",engineering_theme="all",response=response,leaves=leaves,learning_rate=rate,
                iterations=600,reg_lambda=10.,min_leaf=50,future48_context=True))
    return specs


def prepare():
    ROOT.mkdir(parents=True,exist_ok=True)
    REPORT.mkdir(parents=True,exist_ok=True)
    for relative in ("snapshot/dataset.parquet","snapshot/snapshot.json","features.parquet",
                     "power_context.parquet","benchmark_reference.parquet","data_ready.json",
                     "weather_bank.joblib","forecast_grid.parquet"):
        source,dest=SOURCE/relative,ROOT/relative
        dest.parent.mkdir(parents=True,exist_ok=True)
        if dest.exists():
            if not os.path.samefile(source,dest):
                if hashlib.file_digest(source.open("rb"),"sha256").digest()!=hashlib.file_digest(dest.open("rb"),"sha256").digest():
                    raise ValueError("Ver11 input differs from frozen strict Ver10 snapshot")
        else:
            os.link(source,dest)
    for name in ("evaluation_cohort.json","weather_context_manifest.json","patch_gpu_verification.json",
                 "variety_gpu_verification.json","cpu_environment.json","directml_environment.json",
                 "quality_cohort_revision.json"):
        shutil.copy2(SOURCE_REPORT/name,REPORT/name)
    save_json(REPORT/"source_contract.json",dict(parent_family="Ver10",input_snapshot=read(SOURCE/"snapshot/snapshot.json"),
        old_artifacts_preserved=True,new_individual_experts="Ver11PhysicsExpert, freshly fitted",
        old_experts="Verified Ver10 control pool; not labelled as newly trained",
        primary_evaluation_population_unchanged_relative_to_corrected_ver10=True,
        quality_cohort_revision=read(SOURCE/"data_ready.json").get("quality_cohort_revision"),
        primary_evaluation_is_development_re_evaluation=True,
        input_storage="hard links to immutable source snapshot; no additional DB backfill"))


def train():
    output=ROOT/"physics"
    output.mkdir(parents=True,exist_ok=True)
    f,X,scoring,_=load()
    X=static_frame(X)
    y,plants,times=f.generation_raw.to_numpy(),f.scope_id.to_numpy(),f.target_start
    eligible,_=evaluation_cohort(f)
    paths=[Path(__file__),Path("scripts/solar_v11_experts.py"),Path("scripts/solar_v11_features.py"),
        Path("scripts/solar_physical_experts.py"),Path("scripts/solar_loss_reliability.py"),
        Path("scripts/run_solar_bounded_matrix.py"),Path("scripts/solar_regional_forecasts.py"),
        Path("scripts/solar_specialist_selection.py"),Path("scripts/solar_weather_quality.py"),
        SOURCE_REPORT/"weather_context_manifest.json",SOURCE/"snapshot/snapshot.json"]
    signature=hashlib.sha256(b"".join(p.read_bytes() for p in paths)).hexdigest()
    specs=configurations()
    regional_context=None
    if any(s.get("regional_radius_km") or s.get("future48_context") for s in specs):
        from scripts.solar_regional_forecasts import FrozenRegionalForecasts
        regional_context=FrozenRegionalForecasts.from_frozen_root(SOURCE).with_weather_quality()
    def new_expert(spec,maximum_rows):
        expert=Ver11PhysicsExpert(spec,threads=4,maximum_rows=maximum_rows)
        if spec.get("regional_radius_km") or spec.get("future48_context"):
            expert.regional_context=regional_context
        return expert
    save_json(REPORT/"physics_protocol.json",dict(configurations=specs,source_signature=signature,
        weather_feature_quality_policy='physical_bounds_mild_overshoot_v1',raw_weather_and_labels_changed=False,
        selection_year=2025,common_evaluation_year=2026,full_training_rows=len(f),
        maximum_search_fit_rows=200000,final_subsampling=False,minimum_label_lag_hours=96,
        new_features="hypothetical plane-of-array irradiation, wind cooling, cloud layers, causal rolling-scale normalization, weekday, neighboring forecasts, stored-reference-constrained 48h forecast context",
        actual_plant_tilt_capacity_or_module_temperature_certified=False,
        tuning="45 initial theme/response/source/daylight/calendar/regional/known48 trials; coupled learning-rate and regularization neighbors; qualified theme/quantile and conditional-bias specialists",
        refinement_axes=REFINEMENT_AXES))
    def identity(spec):
        return hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()[:14]
    def fold(spec,year,q):
        path=output/f"{identity(spec)}_{year}Q{q}.npz"
        a=pd.Timestamp(year=year,month=q*3-2,day=1,tz="Asia/Seoul")
        b=min(a+pd.DateOffset(months=3),pd.Timestamp("2026-11-01",tz="Asia/Seoul"))
        valid=np.flatnonzero((times>=a)&(times<b))
        if path.exists():
            cache=np.load(path)
            if str(cache["source"])==signature and np.array_equal(cache["indices"],valid):
                return valid,cache["predictions"]
        rows=np.flatnonzero(times<a-pd.Timedelta(hours=96))
        expert=new_expert(spec,200000).fit(X.iloc[rows],y[rows],plants[rows],times.iloc[rows])
        prediction=expert.predict(X.iloc[valid],plants[valid])
        if not np.isfinite(prediction).all() or (prediction<0).any():
            raise ValueError("Invalid Ver11 individual prediction")
        np.savez_compressed(path,indices=valid,predictions=prediction,source=signature)
        save_json(path.with_suffix(".json"),dict(spec=spec,source_signature=signature,training_rows=len(rows),
            fitted_rows=expert.fitted_rows,training_end=expert.training_end,input_features=expert.columns))
        print(dict(stage="v11_physics_fold",model=spec["name"],year=year,quarter=q),flush=True)
        del expert
        gc.collect()
        return valid,prediction
    candidates=[]
    seen={}
    def evaluate(spec):
        semantic={k:v for k,v in spec.items() if k!="name"}
        key=json.dumps(semantic,sort_keys=True)
        if key in seen:
            return seen[key]
        chunks=[fold(spec,2025,q) for q in (1,2,3,4)]
        indices=np.concatenate([v[0] for v in chunks])
        prediction=np.concatenate([v[1] for v in chunks])
        use=eligible[indices]
        score=macro_wape(plants[indices][use],y[indices][use],prediction[use],times.iloc[indices[use]])
        candidates.append(dict(spec=spec,selection_wape_pct=score["macro_plant_wape_pct"]))
        seen[key]=candidates[-1]
        save_json(REPORT/"physics_search_progress.json",dict(candidates=candidates,initial_total=len(specs),
            total_upper_bound=len(specs)+sum(3*len(values) for _,values in REFINEMENT_AXES)))
        print(dict(stage="v11_physics_candidate",**candidates[-1]),flush=True)
        return candidates[-1]
    for spec in specs:
        evaluate(spec)
    for axis,values in REFINEMENT_AXES:
        seeds=sorted(candidates,key=lambda v:v["selection_wape_pct"])[:3]
        for seed in seeds:
            for value in values:
                trial=dict(seed["spec"],**{axis:value})
                identity_fields={k:v for k,v in trial.items() if k!="name"}
                suffix=hashlib.sha256(json.dumps(identity_fields,sort_keys=True).encode()).hexdigest()[:8]
                trial["name"]=seed["spec"]["name"].split("_LightGBM")[0]+"_LightGBM_세부"+suffix
                evaluate(trial)
    candidates.sort(key=lambda v:v["selection_wape_pct"])
    save_json(REPORT/"physics_search_progress.json",dict(candidates=candidates,total=len(candidates),tuning_finished=True))
    selected=candidates[:3]
    for theme in ("orientation","cooling","cloud_layers","all"):
        best=next(v for v in candidates if v["spec"]["engineering_theme"]==theme)
        if best not in selected and best["selection_wape_pct"]<=candidates[0]["selection_wape_pct"]*1.1:
            selected.append(best)
    for quantile in (.35,.65):
        candidate=next(v for v in candidates if v["spec"].get("quantile")==quantile)
        if candidate not in selected and candidate["selection_wape_pct"]<=candidates[0]["selection_wape_pct"]*1.25:
            selected.append(candidate)
    # A useful specialist may lose the overall ranking but cancel a consistent
    # conditional bias. All comparisons below use 2025 OOF, not 2026 outcomes.
    past_columns=[];past_indices=None
    for candidate in candidates:
        chunks=[fold(candidate["spec"],2025,q) for q in (1,2,3,4)]
        own=np.concatenate([chunk[0] for chunk in chunks])
        if past_indices is not None:
            np.testing.assert_array_equal(past_indices,own)
        past_indices=own;past_columns.append(np.concatenate([chunk[1] for chunk in chunks]))
    extra,conditional=conditional_specialists(np.column_stack(past_columns),y[past_indices],plants[past_indices],
        times.iloc[past_indices],eligible[past_indices],specialist_regimes(X.iloc[past_indices]),
        [candidate["spec"]["name"] for candidate in candidates],
        existing=[candidates.index(candidate) for candidate in selected],maximum_extra=6)
    selected.extend(candidates[i] for i in extra)
    save_json(REPORT/"physics_conditional_admission.json",conditional)
    save_json(REPORT/"physics_selection.json",dict(selected=selected,candidates=candidates,decision_uses_only_2025=True))
    columns,metrics=[],{}
    for i,candidate in enumerate(selected):
        chunks=[fold(candidate["spec"],year,q) for year in (2025,2026) for q in (1,2,3,4)]
        indices=np.concatenate([v[0] for v in chunks])
        prediction=np.concatenate([v[1] for v in chunks])
        columns.append(prediction)
        use=scoring[indices]
        metrics[candidate["spec"]["name"]]=macro_wape(plants[indices][use],y[indices][use],prediction[use],times.iloc[indices[use]])
        path=output/f"full_expert{i}.joblib"
        receipt=path.with_suffix(".json")
        if receipt.exists() and read(receipt).get("source_signature")==signature:
            continue
        expert=new_expert(candidate["spec"],0).fit(X,y,plants,times)
        if expert.fitted_rows!=len(f):
            raise ValueError("Fresh Ver11 expert omitted normal training rows")
        joblib.dump(expert,path,compress=3)
        save_json(receipt,dict(spec=candidate["spec"],source_signature=signature,training_rows=len(f),
            fitted_rows=expert.fitted_rows,sha256=hashlib.file_digest(path.open("rb"),"sha256").hexdigest()))
        del expert
        gc.collect()
    np.savez_compressed(output/"selected_oof.npz",indices=indices,predictions=np.column_stack(columns))
    save_json(REPORT/"physics_individual_evaluation.json",dict(models=metrics,scored_rows=int(scoring.sum())))
    save_json(output/"experts_complete.json",dict(selected=selected,source_signature=signature,full_training_rows=len(f)))


def finalize():
    import scripts.finalize_solar_feedback as engine
    folders=("patch","architectures","trees","strong_control","variety_ml","hgb_refined","architectures_stable")
    engine.ROOT,engine.REPORT,engine.MODEL_FAMILY=ROOT,REPORT,"Ver11"
    engine.BUNDLE_ROOTS={folder:SOURCE/folder for folder in folders}
    engine.EXTRA_BUNDLES=(("architectures_stable","neural"),("physics","tree"))
    engine.POOL_STYLE="new_physics"
    if not (ROOT/"experiment_complete.json").exists():
        import sys
        subprocess.run([sys.executable,"-u","-m","scripts.verify_solar_variety_artifacts",
            "--kind","physics","--root-family","Ver11"],check=True)
        engine.run()
        from scripts.augment_solar_residual_final import augment
        augment(ROOT,REPORT)
        engine.verify()
    import scripts.publish_solar_feedback as publisher
    publisher.ROOT,publisher.REPORT,publisher.MODEL_FAMILY=ROOT,REPORT,"Ver11"
    publisher.ADDITIONAL_SOURCE_PATHS=("scripts/train_solar_v11.py","scripts/finalize_solar_v11.py",
        "scripts/solar_v11_experts.py","scripts/solar_v11_features.py","scripts/solar_regional_forecasts.py",
        "scripts/solar_stable_architectures.py","scripts/train_solar_stable_architectures.py",
        "scripts/augment_solar_residual_final.py","scripts/solar_spatial_residual.py","scripts/solar_weather_quality.py")
    if not (REPORT/"db_registration.json").exists():
        publisher.publish()


def git_checkpoint(report, label):
    """Publish only this task's report directory; preserve other staged work."""
    branch=subprocess.check_output(["git","branch","--show-current"],text=True).strip()
    remote=subprocess.check_output(["git","remote","get-url","origin"],text=True).strip()
    if branch!="codex/postgres-web-assets" or remote.removesuffix(".git")!="https://github.com/JungGM/Solar_Believer":
        raise ValueError("Repository destination changed; do not publish to an unverified branch")
    subprocess.run(["git","add","--",str(report)],check=True)
    csvs=[str(p) for p in report.rglob("*.csv")]
    if csvs:
        subprocess.run(["git","add","-f","--",*csvs],check=True)
    status=subprocess.check_output(["git","status","--porcelain","--",str(report)],text=True)
    if status.strip():
        subprocess.run(["git","-c","user.name=JungGM","-c","user.email=jgm20021211@gmail.com",
            "commit","--only","-m",label,"--",str(report)],check=True)
    subprocess.run(["git","push","origin",branch],check=True)
    commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
    print(dict(stage="verified_reports_pushed",report=str(report),commit=commit),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wait",action="store_true")
    args=parser.parse_args()
    while not (SOURCE_REPORT/"db_registration.json").exists():
        if not args.wait:
            raise ValueError("Finish and publish verified Ver10 before starting Ver11")
        time.sleep(15)
    registration=read(SOURCE_REPORT/"db_registration.json")
    if not registration.get("actual_model_bytes_stored") or not registration.get("committed_round_trip_sha256_verified"):
        raise ValueError("Ver10 DB bytes have not been verified")
    if not read(SOURCE/"experiment_complete.json").get("verified"):
        raise ValueError("Ver10 final inference verification is missing")
    result=read(SOURCE_REPORT/"evaluation.json")
    git_checkpoint(SOURCE_REPORT,"Record verified Ver10 models, evaluation, structure and DB registration")
    best=min(v["macro_plant_wape_pct"] for v in result["final_models"].values())
    if best<10.:
        print(dict(stage="v11_not_required",verified_ver10_best_wape_pct=best),flush=True)
        return
    prepare()
    save_json(REPORT/"trigger.json",dict(reason="Ver10 primary WAPE did not reach <10%",verified_ver10_best_wape_pct=best,
        ver10_db_registration=read(SOURCE_REPORT/"db_registration.json")))
    if not (ROOT/"physics/experts_complete.json").exists():
        train()
    # A fresh process drops the OpenCL training factory and isolated package
    # path, verifying the actual deployment-side CPU package versions.
    subprocess.run([str(Path(".venv/Scripts/python.exe").resolve()),"-u","-m","scripts.finalize_solar_v11"],check=True)
    git_checkpoint(REPORT,"Record new Ver11 physics experts, final stacks and verified DB bytes")


if __name__=="__main__":
    with threadpool_limits(limits=4):
        main()
