"""Ver4: preserve 24 verified controls, optimize 16 additional JMA+GFS experts."""
import argparse
import hashlib
import inspect
import json
from pathlib import Path
import shutil

import joblib
import pyarrow.parquet as pq

from scripts.solar_dataset import save_json
from scripts.solar_research_models import RESEARCH_SPECS, ResearchExpert, LocalResearchExpert, ResearchStack, ResearchHistoryModel
from scripts.train_solar_multinwp import MultiRun
from scripts.train_solar_full_history import FullRun
from scripts.solar_macro_models import plant_balanced_indices


class ResearchRun(MultiRun):
    specs = RESEARCH_SPECS
    stack_class = ResearchStack
    final_model_class = ResearchHistoryModel
    variants = (("Ver4_1",False),("Ver4_2",True))
    stack_pool_sizes = (3,5,8,12)

    def _load(self):
        self.baseline = Path(self.args.jma_baseline)
        self.control = Path(self.args.control)
        marker = json.loads((self.control/"experiment_complete.json").read_text(encoding="utf-8"))
        if not marker.get("verified"):
            raise ValueError("Verified Ver3 controls required")
        self.jma_columns = pq.read_schema(self.baseline/"features.parquet").names
        for name in ("snapshot/dataset.parquet","snapshot/snapshot.json","features.parquet","quality_inventory.json"):
            destination = self.out/name
            if not destination.exists():
                destination.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(self.control/name,destination)
        FullRun._load(self)
        code = Path("scripts/solar_research_models.py").read_text(encoding="utf-8")+inspect.getsource(ResearchRun)
        self.data_signature = hashlib.sha256((self.data_signature+code+str(self.args.hpo_validation_rows)).encode()).hexdigest()
        for i in range(24):
            config = json.loads((self.control/"tuning"/f"expert{i}.json").read_text(encoding="utf-8"))
            save_json(self.out/"tuning"/f"expert{i}.json",config)
            signature = hashlib.sha256(json.dumps(dict(params=config["params"],spec=self.specs[i],
                rows=self.args.cv_rows,data=self.data_signature),sort_keys=True).encode()).hexdigest()
            for fold in range(12):
                source = self.control/"cv"/f"expert{i}_fold{fold}.npz"
                old = json.loads(source.with_suffix(".json").read_text(encoding="utf-8"))
                if old.get("training_rows",0) and self.args.cv_rows != 300000:
                    raise ValueError("Control CV sample limits must remain identical")
                target = self.out/"cv"/source.name
                target.parent.mkdir(parents=True,exist_ok=True)
                if not target.exists():
                    shutil.copy2(source,target)
                save_json(target.with_suffix(".json"),{**old,"cache_signature":signature,
                    "reused_verified_control":str(source.resolve())})
        plan = json.loads((self.out/"plan.json").read_text(encoding="utf-8"))
        plan.update(family="Ver4",forecast_models=["jma_gsm","gfs_global"],reused_control_experts=24,
            new_research_experts=16,control_experiment=str(self.control.resolve()),
            hpo_validation_maximum_rows=self.args.hpo_validation_rows,
            hpo_validation_sampling="deterministic equal-plant samples; no validation labels used to select rows; final CV scores all eligible rows",
            test_disclosure="2026 and November outcomes were already observed in Ver3 development; repeated evaluations are retrospective, not a fresh blind test.")
        save_json(self.out/"plan.json",plan)

    def tune(self,number,spec,wait=True):
        if number<24:
            return json.loads((self.out/"tuning"/f"expert{number}.json").read_text(encoding="utf-8"))
        return super().tune(number,spec,wait)

    def _tune(self,number,spec):
        self.in_hpo = True
        try:
            return super()._tune(number,spec)
        finally:
            self.in_hpo = False

    def indices(self,first,last):
        train,target = super().indices(first,last)
        if getattr(self,"in_hpo",False):
            target = plant_balanced_indices(target,self.plants,self.args.hpo_validation_rows)
        return train,target

    def make_expert(self,spec,params):
        if spec.get("expert_kind")=="research":
            return (LocalResearchExpert if spec.get("local") else ResearchExpert)(spec,params,self.args.threads)
        return super().make_expert(spec,params)

    def initial_params(self,number,spec):
        if spec.get("expert_kind")=="research":
            return None
        return super().initial_params(number,spec)

    def suggest_params(self,spec,trial):
        if spec.get("expert_kind")!="research":
            return super().suggest_params(spec,trial)
        p = dict(half_life=trial.suggest_categorical("half_life",[90,180,365,10000]))
        if spec["family"]=="forest":
            return dict(**p,trees=trial.suggest_categorical("trees",[80,120]),
                depth=trial.suggest_int("depth",8,18),min_leaf=trial.suggest_int("min_leaf",10,60))
        p.update(iterations=trial.suggest_int("iterations",200,650,step=50),
            depth=trial.suggest_int("depth",3,7),learning_rate=trial.suggest_float("learning_rate",.025,.1,log=True),
            l2=trial.suggest_float("l2",.5,30,log=True))
        if spec["family"]=="lightgbm":
            p.update(leaves=trial.suggest_int("leaves",8,45),min_leaf=trial.suggest_int("min_leaf",10,100),
                feature_fraction=trial.suggest_float("feature_fraction",.65,1.))
        return p

    def fit(self,spec,params,train,maximum):
        if maximum==0 and spec.get("expert_kind")!="research":
            index = self.specs.index(spec)
            path = self.control/"full"/f"expert{index}.joblib"
            if path.exists():
                model = joblib.load(path)
                if model.training_rows!=len(self.f):
                    raise ValueError("Control model final training rows differ")
                return model
        return super().fit(spec,params,train,maximum)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",default="artifacts/jma_gfs_research_v4")
    parser.add_argument("--jma-baseline",default="artifacts/jma_macro_v2")
    parser.add_argument("--control",default="artifacts/jma_gfs_macro_v3")
    parser.add_argument("--trials",type=int,default=12)
    parser.add_argument("--hpo-rows",type=int,default=80000)
    parser.add_argument("--cv-rows",type=int,default=300000)
    parser.add_argument("--hpo-validation-rows",type=int,default=40000)
    parser.add_argument("--threads",type=int,default=6)
    parser.add_argument("--prepare-only",action="store_true")
    args = parser.parse_args()
    args.worker = False
    run = ResearchRun(args)
    if args.prepare_only:
        run.load()
    else:
        run.execute()


if __name__=="__main__":
    main()
