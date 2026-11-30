"""Evaluate original Ver1 architecture by genuine expanding-quarter refits.

Original final binaries are never loaded for scoring or overwritten. Uses the
same frozen JMA cohort and evaluation keys as Ver2, with the original Expert
and DynamicStack classes, fixed original expert hyperparameters, and past-only
selection of stack temperature. This is a retrospective architecture benchmark.
"""
import argparse
import gc
import hashlib
import json
from pathlib import Path
import shutil

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from scripts.solar_dataset import save_json
from scripts.solar_experts import CATALOG,Expert,DynamicStack
from scripts.solar_validation import quarter_windows
from scripts.train_solar_full_history import FullRun,checkpoint_lock


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


class LegacyExpert:
    def __init__(self,spec,params,threads):
        self.spec,self.params,self.threads = spec,params,threads

    def fit(self,X,y,plants,times):
        y,plants = np.asarray(y),np.asarray(plants)
        scales = pd.DataFrame(dict(plant=plants,y=y)).groupby("plant").y.quantile(.99)
        self.zero_units = set(scales[scales<=0].index)
        self.scales = {p:float(v) if v>0 else 1. for p,v in scales.items()}
        unit = np.array([self.scales[p] for p in plants])
        day = X.solar_elevation.to_numpy()>0
        self.model = Expert(self.spec["name"],self.params,self.threads).fit(X.iloc[np.flatnonzero(day)],(y/unit)[day])
        self.training_rows = int(day.sum())
        dates = pd.DatetimeIndex(pd.to_datetime(times,utc=True))[day]
        self.training_start,self.training_end = dates.min(),dates.max()
        self.columns = self.model.columns
        return self

    def predict(self,X,plants):
        plants = np.asarray(plants)
        prediction = self.model.predict(X)*np.array([self.scales.get(p,0) for p in plants])
        prediction[np.isin(plants,list(self.zero_units))] = 0
        return np.where(X.solar_elevation.to_numpy() < -6,0,prediction).astype("float32")


class LegacyRun(FullRun):
    specs = [dict(name=n,family=v[0],topic=v[1]) for n,v in CATALOG.items()]

    def _load(self):
        baseline = Path("artifacts/jma_macro_v2")
        for name in ("snapshot/dataset.parquet","snapshot/snapshot.json","features.parquet","quality_inventory.json"):
            path = self.out/name
            if not path.exists():
                path.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(baseline/name,path)
        super()._load()
        self.data_signature = hashlib.sha256((self.data_signature+Path(__file__).read_text(encoding="utf-8")).encode()).hexdigest()

    def make_expert(self,spec,params):
        return LegacyExpert(spec,params,self.args.threads)

    def scales_before(self,origin):
        past = self.f.loc[self.f.target_start < origin-pd.Timedelta(hours=48)]
        return past.groupby("scope_id").generation_raw.quantile(.99).to_dict()

    def units(self,indices,scales):
        plants = self.plants[indices]
        units = np.array([scales.get(p,np.nan) for p in plants])
        for a,b in quarter_windows("2024-01-01"):
            use = ((self.times.iloc[indices]>=a)&(self.times.iloc[indices]<b)).to_numpy() & (~np.isfinite(units)|(units<=0))
            if use.any():
                past = self.scales_before(a)
                units[use] = [past.get(p,np.nan) for p in plants[use]]
        return units

    def execute(self):
        self.load()
        legacy = Path("artifacts/jma_20261031")
        hashes = {v:digest(legacy/f"{v}.joblib") for v in ("Ver1","Ver2")}
        params = read_json(legacy/"expert_params.json")
        windows = quarter_windows("2024-01-01")
        indices = np.concatenate([self.indices(a,b)[1] for a,b in windows])
        P = np.column_stack([self.cv_expert(i,s,dict(params=params[s["name"]]["params"])) for i,s in enumerate(self.specs)])
        names = [s["name"] for s in self.specs]
        times = self.times.iloc[indices]
        fit = (times < pd.Timestamp("2025-01-01",tz="Asia/Seoul")-pd.Timedelta(hours=48)).to_numpy()
        select = ((times>=pd.Timestamp("2025-01-01",tz="Asia/Seoul"))&(times<pd.Timestamp("2026-01-01",tz="Asia/Seoul")-pd.Timedelta(hours=48))).to_numpy()
        before = (times<pd.Timestamp("2026-01-01",tz="Asia/Seoul")-pd.Timedelta(hours=48)).to_numpy()
        test = (times>=pd.Timestamp("2026-01-01",tz="Asia/Seoul")).to_numpy()
        target = indices[test]
        scores,profiles,selection = {},{},{}
        output = self.f.iloc[target][["scope_id","target_start","generation_raw"]].reset_index(drop=True)
        output["evaluation_eligible"] = self.score_mask[target]
        experts = {}
        for i,n in enumerate(names):
            output[n] = P[test,i]
            experts[n] = self.evaluation_metric(target,P[test,i],True)
        for version,identifier in (("Ver1","Ver1_1"),("Ver2","Ver1_2")):
            self.progress("legacy_stack_selection",variant=identifier)
            unit_scales = self.scales_before(pd.Timestamp("2025-01-01",tz="Asia/Seoul"))
            ufit,usel = self.units(indices[fit],unit_scales),self.units(indices[select],unit_scales)
            ufit = np.where(np.isfinite(ufit)&(ufit>0),ufit,1.)
            usel = np.where(np.isfinite(usel)&(usel>0),usel,1.)
            stack = DynamicStack(names,version=version,threads=self.args.threads)
            with threadpool_limits(limits=self.args.threads):
                stack.fit(P[fit]/ufit[:,None],self.X.iloc[indices[fit]],self.y[indices[fit]]/ufit)
            choices = []
            for temperature in (.025,.05,.1,.2,.4):
                stack.temperature = temperature
                pred = stack.predict(P[select]/usel[:,None],self.X.iloc[indices[select]])*usel
                pred = np.where(self.X.solar_elevation.iloc[indices[select]].to_numpy() < -6,0,pred)
                choices.append(dict(temperature=temperature,wape=self.evaluation_metric(indices[select],pred)["macro_plant_wape_pct"]))
            choice = min(choices,key=lambda x:x["wape"])
            selection[identifier] = choices
            self.progress("legacy_stack_evaluation",variant=identifier)
            unit_scales = self.scales_before(pd.Timestamp("2026-01-01",tz="Asia/Seoul"))
            ufit,utest = self.units(indices[before],unit_scales),self.units(target,unit_scales)
            calibrated = np.isfinite(utest)&(utest>0)
            ufit = np.where(np.isfinite(ufit)&(ufit>0),ufit,1.)
            utest = np.where(calibrated,utest,1.)
            stack = DynamicStack(names,temperature=choice["temperature"],version=version,threads=self.args.threads)
            with threadpool_limits(limits=self.args.threads):
                stack.fit(P[before]/ufit[:,None],self.X.iloc[indices[before]],self.y[indices[before]]/ufit)
            design = P[test]/utest[:,None]
            weights = stack.weights(design,self.X.iloc[target])
            prediction = (weights*P[test]).sum(axis=1)
            prediction = np.where(calibrated&(self.X.solar_elevation.iloc[target].to_numpy()>=-6),prediction,0)
            output[identifier] = prediction
            scores[identifier] = self.evaluation_metric(target,prediction,True)
            day = (self.X.solar_elevation.iloc[target].to_numpy()>0)&self.score_mask[target]
            profiles[identifier] = dict(zip(names,weights[day].mean(axis=0).tolist()))
            joblib.dump(stack,self.out/f"{identifier}_cv_stack.joblib",compress=3)
            del stack
            gc.collect()
        common = pd.read_parquet("artifacts/jma_macro_v2/cv_final_predictions.parquet")
        keys = ["scope_id","target_start","generation_raw","evaluation_eligible"]
        pd.testing.assert_frame_equal(common[keys],output[keys])
        assert all(digest(legacy/f"{v}.joblib")==h for v,h in hashes.items())
        output.to_parquet(self.out/"cv_final_predictions.parquet",index=False)
        report = dict(final_models=scores,individual_models=experts,selected_temperatures=selection,
            daylight_mean_weights=profiles,primary_metric="equal-plant WAPE; raw MAE/RMSE per plant; mean-actual normalized summary",
            final_training_range=["2022-01-01","2026-10-31"],evaluation_range=["2026-01-01","2026-10-31"],
            scope="chronological_cv_v1",original_final_binary_sha256=hashes,
            original_final_binaries_changed=False,paired_cv_targets_identical=True,
            note="Original Expert/DynamicStack architecture and fixed expert parameters; temporary refits use common QC, 48h embargo, fold-only scales and <=300000 balanced rows before daylight filtering. 2024 OOF fits gates, 2025 selects temperature, 2026 reports four-quarter evaluation. Prior development has observed these periods; not a fresh blind test.")
        save_json(self.out/"evaluation.json",report)
        dest = Path("docs/reports/jma_ver1_chronological")
        dest.mkdir(parents=True,exist_ok=True)
        save_json(dest/"evaluation.json",report)
        for name in ("plan.json","evaluation_cohort.json"):
            shutil.copy2(self.out/name,dest/name)
        service = Path("data/model_analysis")
        service.mkdir(parents=True,exist_ok=True)
        scored = output[output.evaluation_eligible]
        np.savez_compressed(service/"chronological_cv_predictions.npz",actual=scored.generation_raw.to_numpy(),
            plants=scored.scope_id.to_numpy(dtype=str),predictions=scored[names].to_numpy(),columns=np.array(names))
        save_json(self.out/"experiment_complete.json",dict(verified=True,versions=list(scores),paired_cv_targets_identical=True))
        self.progress("complete",metrics={v:m["macro_plant_wape_pct"] for v,m in scores.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",default="artifacts/jma_ver1_chronological")
    parser.add_argument("--cv-rows",type=int,default=300000)
    parser.add_argument("--threads",type=int,default=6)
    args = parser.parse_args()
    args.hpo_rows,args.trials = 0,0
    run = LegacyRun(args)
    with checkpoint_lock(run.out/"evaluation.lock",wait=False):
        run.execute()


if __name__=="__main__":
    main()
