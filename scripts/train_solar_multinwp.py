"""Family Ver3: paired JMA controls and newly optimized JMA+GFS experts."""
import argparse
import hashlib
import inspect
import json
from pathlib import Path
import shutil
import time

import joblib
import pyarrow.parquet as pq

from scripts.solar_dataset import features, save_json
from scripts.solar_experts import feature_columns
from scripts.solar_macro_models import LocalMacroExpert
from scripts.solar_multinwp_data import snapshot_gfs, multi_features, forecast_context
from scripts.solar_multinwp_models import MULTI_SPECS, MultiExpert, MultiStack, MultiHistoryModel
from scripts.train_solar_full_history import FullRun, checkpoint_lock
from scripts.solar_validation import quarter_windows


class MultiRun(FullRun):
    specs = MULTI_SPECS
    stack_class = MultiStack
    final_model_class = MultiHistoryModel
    feature_builder = staticmethod(multi_features)
    variants = (("Ver3_1", False), ("Ver3_2", True))

    def hpo_windows(self):
        return quarter_windows("2024-01-01", "2024-12-30")

    def progress(self, stage, **details):
        if not getattr(self.args, "worker", False):
            return super().progress(stage, **details)
        event = dict(stage=stage, elapsed_seconds=round(time.time()-self.started), **details)
        save_json(self.out / "worker_progress.json", event)
        print(json.dumps(event, ensure_ascii=False, default=str), flush=True)

    def _load(self):
        self.baseline = Path(self.args.jma_baseline)
        snapshot_gfs(self.out / "snapshot", self.baseline)
        self.jma_columns = pq.read_schema(self.baseline / "features.parquet").names
        super()._load()
        code = "".join(inspect.getsource(c) for c in [MultiExpert, feature_columns, forecast_context, features])
        self.data_signature = hashlib.sha256((self.data_signature+code).encode()).hexdigest()
        manifest = json.loads((self.out / "snapshot/snapshot.json").read_text(encoding="utf-8"))
        old = json.loads((self.baseline / "snapshot/snapshot.json").read_text(encoding="utf-8"))
        if manifest["base_jma_snapshot_sha256"] != old["sha256"]:
            raise ValueError("JMA generation/control inputs differ from the baseline")
        for i, spec in enumerate(self.specs[:12]):
            source_config = self.baseline / "tuning" / f"expert{i}.json"
            config = json.loads(source_config.read_text(encoding="utf-8"))
            config.update(spec=spec, reused_jma_search=str(source_config.resolve()))
            destination = self.out / "tuning" / f"expert{i}.json"
            with checkpoint_lock(destination.with_suffix(".lock")):
                if not destination.exists():
                    save_json(destination, config)
            identity = json.dumps(dict(params=config["params"], spec=spec, rows=self.args.cv_rows,
                                       data=self.data_signature), sort_keys=True)
            signature = hashlib.sha256(identity.encode()).hexdigest()
            for k in range(12):
                source = self.baseline / "cv" / f"expert{i}_fold{k}.npz"
                target = self.out / "cv" / source.name
                with checkpoint_lock(target.with_suffix(".lock")):
                    meta_path = target.with_suffix(".json")
                    if target.exists() and meta_path.exists():
                        meta = json.loads(meta_path.read_text(encoding="utf-8"))
                        if meta.get("cache_signature") == signature:
                            continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
                    meta = json.loads(source.with_suffix(".json").read_text(encoding="utf-8"))
                    meta.update(cache_signature=signature, reused_jma_predictions=str(source.resolve()),
                        identical_generation_and_jma_inputs=True,
                        baseline_snapshot_sha256=old["sha256"])
                    save_json(meta_path, meta)
        plan = json.loads((self.out / "plan.json").read_text(encoding="utf-8"))
        plan.update(family="Ver3", forecast_models=["jma_gsm", "gfs_global"],
                    jma_baseline=str(self.baseline.resolve()), reused_jma_experts=12, new_multinwp_experts=7,
                    development_note="New GFS HPO uses 2024 seasons; 2024 OOF is development data, not an independent score. "
                    "2025 selects stacks; 2026 and November evaluation remain outside new HPO.")
        save_json(self.out / "plan.json", plan)

    def training_features(self, spec, X):
        return X[self.jma_columns] if spec.get("nwp_mode") == "jma" else X

    def make_expert(self, spec, params):
        if spec.get("nwp_mode") == "jma":
            return super().make_expert(spec, params)
        cls = LocalMacroExpert if spec["family"] == "local_lightgbm" else MultiExpert
        return cls(spec, params, self.args.threads)

    def initial_params(self, number, spec):
        source = self.baseline / "tuning" / f"expert{spec['warm_jma_index']}.json"
        params = dict(json.loads(source.read_text(encoding="utf-8"))["params"])
        if spec["family"] in {"ridge", "mlp"}:
            params.pop("half_life", None)
        return params

    def fit(self, spec, params, train, maximum):
        if maximum == 0 and spec.get("nwp_mode") == "jma":
            path = self.baseline / "full" / f"expert{spec['reuse_jma_index']}.joblib"
            if path.exists():
                model = joblib.load(path)
                if model.training_rows != len(self.f):
                    raise ValueError("A reused JMA expert was not fitted on all retained rows")
                model.spec = dict(spec)
                return model
        return super().fit(spec, params, train, maximum)


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="artifacts/jma_gfs_macro_v3")
    parser.add_argument("--jma-baseline", default="artifacts/jma_macro_v2")
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--hpo-rows", type=int, default=80000)
    parser.add_argument("--cv-rows", type=int, default=300000)
    parser.add_argument("--threads", type=int, default=6)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--wait-for-jma", action="store_true")
    parser.add_argument("--worker", action="store_true")
    return parser.parse_args()


def main():
    args = arguments()
    if args.prepare_only:
        MultiRun(args).load()
        return
    marker = Path(args.jma_baseline) / "experiment_complete.json"
    def baseline_ready():
        try:
            review = marker.parent / "calibration_review_required.json"
            if review.exists() and not json.loads(review.read_text(encoding="utf-8")).get("resolved"):
                return False
            data = json.loads(marker.read_text(encoding="utf-8"))
            return data.get("verified") is True and all(
                (marker.parent / f"{version}.joblib").exists() for version in ("Ver2_1", "Ver2_2"))
        except (OSError, json.JSONDecodeError):
            return False
    if args.wait_for_jma:
        print("Waiting for verified Ver2 artifacts before Ver3 training", flush=True)
        while not baseline_ready():
            time.sleep(10)
    if not baseline_ready():
        raise ValueError("Finish and verify Ver2 before training Ver3")
    run = MultiRun(args)
    if not args.worker:
        run.execute()
        return
    run.load()
    order = [14, 15, 17, 16, 18, 13, 12]+list(reversed(range(12)))
    for i in order:
        run.tune(i, run.specs[i], wait=False)
    pending = set(order)
    while pending:
        progressed = False
        for i in order:
            if i not in pending:
                continue
            config = run.tune(i, run.specs[i], wait=False)
            if config is None:
                continue
            try:
                run.cv_expert(i, run.specs[i], config, wait=False)
            except BlockingIOError:
                continue
            pending.remove(i)
            progressed = True
        if not progressed:
            time.sleep(5)


if __name__ == "__main__":
    main()
