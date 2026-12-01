"""Ver5: 40 frozen weather controls plus eight past-generation-state experts."""
import argparse
import hashlib
import inspect
import json
from pathlib import Path
import shutil

import pandas as pd
import pyarrow.parquet as pq

from scripts.solar_dataset import save_json
from scripts.solar_history_models import HISTORY_SPECS,HistoryExpert,LocalHistoryExpert,HistoryStack,HistoryModel,add_history
from scripts.train_solar_research import ResearchRun
from scripts.train_solar_full_history import FullRun


class HistoryRun(ResearchRun):
    specs = HISTORY_SPECS
    stack_class = HistoryStack
    final_model_class = HistoryModel
    variants = (("Ver5_1",False),("Ver5_2",True))
    stack_pool_sizes = (3,5,8,12)

    def feature_builder(self,frame):
        weather = pd.read_parquet(self.control/"features.parquet")
        if len(weather)!=len(frame):
            raise ValueError("Weather control rows changed")
        self.progress("causal_history_features",rows=len(frame),minimum_lag_hours=96)
        return add_history(frame,weather,frame[["scope_id","target_start","generation_raw"]])

    def _load(self):
        self.baseline,self.control = Path(self.args.jma_baseline),Path(self.args.control)
        if not json.loads((self.control/"experiment_complete.json").read_text(encoding="utf-8"))["verified"]:
            raise ValueError("Verified Ver4 controls required")
        self.jma_columns = pq.read_schema(self.baseline/"features.parquet").names
        self.control_columns = pq.read_schema(self.control/"features.parquet").names
        for name in ("snapshot/dataset.parquet","snapshot/snapshot.json","quality_inventory.json"):
            path = self.out/name
            if not path.exists():
                path.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(self.control/name,path)
        FullRun._load(self)
        code = Path("scripts/solar_history_models.py").read_text(encoding="utf-8")+inspect.getsource(HistoryRun)
        self.data_signature = hashlib.sha256((self.data_signature+code+str(self.args.hpo_validation_rows)).encode()).hexdigest()
        for i in range(40):
            config = json.loads((self.control/"tuning"/f"expert{i}.json").read_text(encoding="utf-8"))
            save_json(self.out/"tuning"/f"expert{i}.json",config)
            signature = hashlib.sha256(json.dumps(dict(params=config["params"],spec=self.specs[i],
                rows=self.args.cv_rows,data=self.data_signature),sort_keys=True).encode()).hexdigest()
            for fold in range(12):
                source = self.control/"cv"/f"expert{i}_fold{fold}.npz"
                target = self.out/"cv"/source.name
                target.parent.mkdir(parents=True,exist_ok=True)
                if not target.exists():
                    shutil.copy2(source,target)
                meta = json.loads(source.with_suffix(".json").read_text(encoding="utf-8"))
                save_json(target.with_suffix(".json"),{**meta,"cache_signature":signature,"frozen_ver4_control":str(source.resolve())})
        plan = json.loads((self.out/"plan.json").read_text(encoding="utf-8"))
        plan.update(family="Ver5",forecast_models=["jma_gsm","gfs_global"],reused_control_experts=40,
            new_history_experts=8,minimum_generation_lag_hours=96,forecast_origin_margin_hours=48,
            historical_release_assumption="generation interval end + 24h; availability not verified for retrospectively imported archives",
            input_regime="JMA/GFS plus own past generation; weather-only controls retain original inputs",
            sequential_validation="Within each validation quarter only generation at least 96h older than that target can enter features; no validation-label parameter refit",
            hpo_validation_maximum_rows=self.args.hpo_validation_rows,requested_macro_wape_target_less_than_pct=10.,
            development_disclosure="2026 and November outcomes already observed; retrospective re-evaluation, not a fresh blind test")
        save_json(self.out/"plan.json",plan)

    def tune(self,number,spec,wait=True):
        if number<40:
            return json.loads((self.out/"tuning"/f"expert{number}.json").read_text(encoding="utf-8"))
        return FullRun.tune(self,number,spec,wait)

    def training_features(self,spec,X):
        if spec.get("history_features"):
            return X
        return X[self.jma_columns] if spec.get("nwp_mode")=="jma" else X[self.control_columns]

    def make_expert(self,spec,params):
        if spec.get("history_features"):
            return (LocalHistoryExpert if spec.get("local") else HistoryExpert)(spec,params,self.args.threads)
        return super().make_expert(spec,params)

    def suggest_params(self,spec,trial):
        if not spec.get("history_features"):
            return super().suggest_params(spec,trial)
        p = dict(half_life=trial.suggest_categorical("half_life",[30,90,180,365,10000]),
            iterations=trial.suggest_int("iterations",200,800,step=50),depth=trial.suggest_int("depth",3,7),
            learning_rate=trial.suggest_float("learning_rate",.025,.1,log=True),l2=trial.suggest_float("l2",.5,30,log=True))
        if spec["family"]=="lightgbm":
            p.update(leaves=trial.suggest_int("leaves",8,45),min_leaf=trial.suggest_int("min_leaf",10,100),
                feature_fraction=trial.suggest_float("feature_fraction",.65,1.))
        return p

    def execute(self):
        report = super().execute()
        report["target_less_than_pct"] = 10.
        report["input_regime"] = "weather forecasts plus own generation at least 96h old; historical release assumed within 24h after interval end"
        report["sequential_generation_state_validation"] = True
        for metric in report["final_models"].values():
            metric["passes_macro_10pct"] = metric["macro_plant_wape_pct"]<10.
        save_json(self.out/"evaluation.json",report)
        return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",default="artifacts/jma_gfs_history_v5")
    p.add_argument("--control",default="artifacts/jma_gfs_research_v4")
    p.add_argument("--jma-baseline",default="artifacts/jma_macro_v2")
    p.add_argument("--trials",type=int,default=12)
    p.add_argument("--hpo-rows",type=int,default=80000)
    p.add_argument("--hpo-validation-rows",type=int,default=40000)
    p.add_argument("--cv-rows",type=int,default=300000)
    p.add_argument("--threads",type=int,default=6)
    args = p.parse_args()
    if args.cv_rows!=300000:
        raise ValueError("Frozen control CV uses a 300000 training-row budget")
    args.worker = False
    HistoryRun(args).execute()


if __name__=="__main__":
    main()
