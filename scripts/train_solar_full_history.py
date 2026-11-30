"""Full 2022-2026-10 history refit, four-season CV, plant-equal WAPE selection.

Each calendar partition is temporary for model development. Final selected
experts are refitted on EVERY retained source row in the entire requested range.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import gc
import hashlib
import inspect
import json
import os
import time
from pathlib import Path

import joblib
import numpy as np
import optuna
import pandas as pd
from threadpoolctl import threadpool_limits

from scripts.solar_dataset import features, save_json, snapshot
from scripts.solar_macro_models import FullHistoryModel, LocalMacroExpert, MacroExpert, MacroStack, SPECS, plant_balanced_indices, suggest
from scripts.solar_validation import macro_wape, quality_inventory, quarter_windows, past_unit_scales
from scripts.solar_evaluation_cohort import evaluation_cohort, POLICY


@contextmanager
def checkpoint_lock(path, wait=True):
    """OS-owned one-byte lock; a crashed process automatically releases ownership."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        handle.write(b"0")
        handle.flush()
        while True:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if not wait:
                    raise BlockingIOError(str(path))
                time.sleep(2)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


class FullRun:
    specs = SPECS
    stack_class = MacroStack
    final_model_class = FullHistoryModel
    feature_builder = staticmethod(features)
    variants = (("Ver2_1", False), ("Ver2_2", True))

    def __init__(self, args):
        self.args, self.out = args, Path(args.output)
        self.out.mkdir(parents=True, exist_ok=True)
        self.started = time.time()

    def progress(self, stage, **details):
        event = dict(stage=stage, elapsed_seconds=round(time.time()-self.started), **details)
        save_json(self.out / "progress.json", event)
        print(json.dumps(event, ensure_ascii=False, default=str), flush=True)

    def load(self):
        with checkpoint_lock(self.out / "input.lock"):
            self._load()

    def _load(self):
        path = self.out / "snapshot/dataset.parquet"
        if path.exists():
            frame = pd.read_parquet(path)
        else:
            frame, _ = snapshot(self.out / "snapshot")
        quality_path = self.out / "quality_inventory.json"
        if quality_path.exists():
            inventory = pd.DataFrame(json.loads(quality_path.read_text(encoding="utf-8")))
        else:
            inventory = quality_inventory(frame)
            save_json(quality_path, inventory.to_dict(orient="records"))
        self.excluded = inventory.loc[inventory.excluded, "scope_id"].tolist()
        self.f = frame.loc[~frame.scope_id.isin(self.excluded)].reset_index(drop=True)
        self.plants = self.f.scope_id.to_numpy()
        self.y = self.f.generation_raw.to_numpy(dtype=np.float64)
        self.times = pd.to_datetime(self.f.target_start, utc=True)
        self.score_mask, cohort = evaluation_cohort(self.f)
        save_json(self.out / "evaluation_cohort.json", cohort)
        x_path = self.out / "features.parquet"
        if x_path.exists():
            self.X = pd.read_parquet(x_path)
            if len(self.X) != len(self.f):
                raise ValueError("Incompatible feature cache")
        else:
            self.X = self.feature_builder(self.f)
            self.X.to_parquet(x_path, index=False)
        self.progress("data_ready", rows=len(self.f), plants=self.f.scope_id.nunique(), excluded=self.excluded,
                      final_training="all retained 2022-01-01 through 2026-10-31 rows")
        raw_manifest = json.loads((self.out / "snapshot/snapshot.json").read_text(encoding="utf-8"))
        identity = dict(snapshot=raw_manifest["sha256"], excluded=sorted(self.excluded), rows=len(self.f),
                        model_code=inspect.getsource(MacroExpert)+inspect.getsource(LocalMacroExpert),
                        feature_code=inspect.getsource(self.feature_builder), metric_code=inspect.getsource(macro_wape))
        self.data_signature = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        save_json(self.out / "plan.json", dict(final_training_start="2022-01-01", final_training_end="2026-10-31",
            final_training_rows=len(self.f), final_training_reserves_no_holdout_rows=True,
            primary_metric="equal arithmetic mean of per-plant WAPE percentages", strict_target_less_than_pct=6,
            hpo_temporary_folds=[(str(a), str(b)) for a, b in self.hpo_windows()],
            model_comparison_temporary_folds=[(str(a), str(b)) for a, b in quarter_windows("2024-01-01")],
            note="past-only chronological cross-validation; final models then refit using the entire historical range",
            source_quality_exclusions=self.excluded, hpo_trials=self.args.trials,
            tuning_sample_rows=self.args.hpo_rows, cv_sample_rows=self.args.cv_rows,
            final_fit_sample_limit=None, specs=self.specs))

    def indices(self, first, last):
        first, last = pd.Timestamp(first), pd.Timestamp(last)
        before = np.flatnonzero(self.times < first - pd.Timedelta(hours=48))
        target = np.flatnonzero((self.times >= first) & (self.times < last))
        return before, target

    def predict_chunks(self, model, indices):
        result = np.concatenate([model.predict(self.X.iloc[c], self.plants[c]) for c in
            np.array_split(indices, max(1, int(np.ceil(len(indices)/50000)))) if len(c)])
        result[~np.isin(self.plants[indices], list(model.scales))] = 0
        return result

    def fit(self, spec, params, train, maximum):
        selected = plant_balanced_indices(train, self.plants, maximum)
        model = self.make_expert(spec, params)
        with threadpool_limits(limits=self.args.threads):
            model.fit(self.training_features(spec, self.X.iloc[selected]), self.y[selected],
                      self.plants[selected], self.times.iloc[selected])
        return model

    def training_features(self, spec, X):
        return X

    def make_expert(self, spec, params):
        cls = LocalMacroExpert if spec["family"] == "local_lightgbm" else MacroExpert
        return cls(spec, params, self.args.threads)

    def initial_params(self, number, spec):
        return None

    def suggest_params(self, spec, trial):
        return suggest(spec, trial)

    def evaluation_metric(self, indices, predictions, seasonal=False):
        indices = np.asarray(indices)
        use = self.score_mask[indices]
        return macro_wape(self.plants[indices][use],self.y[indices][use],np.asarray(predictions)[use],
                          self.times.iloc[indices[use]] if seasonal else None)

    def hpo_windows(self):
        return quarter_windows("2023-01-01", "2024-01-01")

    def tune(self, number, spec, wait=True):
        try:
            with checkpoint_lock(self.out / "tuning" / f"expert{number}.lock", wait=wait):
                return self._tune(number, spec)
        except BlockingIOError:
            return None

    def _tune(self, number, spec):
        destination = self.out / "tuning" / f"expert{number}.json"
        trials = self.args.trials if spec["family"] in {"lightgbm", "xgboost", "catboost", "hist"} else max(8, self.args.trials//2)
        if destination.exists():
            old = json.loads(destination.read_text(encoding="utf-8"))
            if len(old["trials"]) >= trials:
                return old
        windows = self.hpo_windows()
        study = optuna.create_study(direction="minimize", sampler=optuna.samplers.TPESampler(seed=2026+number,
            n_startup_trials=5), pruner=optuna.pruners.MedianPruner(n_startup_trials=6, n_warmup_steps=2))
        partial = destination.with_suffix(".partial.json")
        study_path = destination.with_suffix(".study.joblib")
        if study_path.exists():
            study = joblib.load(study_path)
        elif partial.exists():
            previous = json.loads(partial.read_text(encoding="utf-8"))
            for t in previous:
                study.add_trial(optuna.trial.create_trial(params=t["params"],
                    distributions={k: optuna.distributions.json_to_distribution(v) for k, v in t["distributions"].items()},
                    state=optuna.trial.TrialState[t["state"]], value=t["value"],
                    intermediate_values={int(k): v for k, v in t["intermediate_values"].items()}))
            study.sampler.reseed_rng()

        if not len(study.trials):
            initial = self.initial_params(number, spec)
            if initial:
                study.enqueue_trial(initial)

        def persist_trial(study, trial):
            values = [dict(state=t.state.name, value=t.value, params=t.params,
                distributions={k: optuna.distributions.distribution_to_json(v) for k, v in t.distributions.items()},
                intermediate_values=t.intermediate_values) for t in study.trials]
            temporary = partial.with_suffix(".tmp")
            save_json(temporary, values)
            os.replace(temporary, partial)
            temporary_study = study_path.with_suffix(".tmp")
            joblib.dump(study, temporary_study)
            os.replace(temporary_study, study_path)

        def objective(trial):
            params = self.suggest_params(spec, trial)
            identity = json.dumps(dict(params=params, spec=spec, rows=self.args.hpo_rows,
                                       data=self.data_signature), sort_keys=True)
            cache_id = hashlib.sha256(identity.encode()).hexdigest()[:20]
            scores = []
            for fold, (a, b) in enumerate(windows):
                train, val = self.indices(a, b)
                fold_cache = self.out / "tuning/fold_cache" / f"expert{number}" / cache_id / f"fold{fold}.json"
                if fold_cache.exists():
                    score = json.loads(fold_cache.read_text(encoding="utf-8"))["macro_wape_pct"]
                else:
                    model = self.fit(spec, params, train, self.args.hpo_rows)
                    pred = self.predict_chunks(model, val)
                    score = self.evaluation_metric(val, pred)["macro_plant_wape_pct"]
                    score = float(score) if score is not None else 10000.
                    save_json(fold_cache, dict(macro_wape_pct=score, start=a, end=b, data_signature=self.data_signature))
                    del model
                    gc.collect()
                scores.append(score)
                trial.report(float(np.mean(scores)), fold)
                if trial.should_prune():
                    raise optuna.TrialPruned()
            value = float(np.mean(scores))
            self.progress("hpo_trial", model=spec["name"], trial=trial.number, four_season_macro_wape=value)
            return value

        self.progress("hpo", model=spec["name"], trials=trials, seasons=4)
        started_trials = sum(t.state != optuna.trial.TrialState.WAITING for t in study.trials)
        study.optimize(objective, n_trials=max(0, trials-started_trials), gc_after_trial=True,
                       callbacks=[persist_trial])
        result = dict(spec=spec, params=study.best_params, selection_macro_wape=study.best_value,
            completed_trials=sum(t.state == optuna.trial.TrialState.COMPLETE for t in study.trials),
            trials=[dict(number=t.number, state=t.state.name, value=t.value, params=t.params) for t in study.trials])
        # Fixed parameters that are not Optuna suggestions still belong to the saved estimator contract.
        if spec["family"] in {"ridge", "mlp"}:
            result["params"].setdefault("half_life", 365)
        save_json(destination, result)
        return result

    def cv_expert(self, i, spec, config, wait=True):
        with checkpoint_lock(self.out / "cv" / f"expert{i}.owner.lock", wait=wait):
            return self._cv_expert(i, spec, config)

    def _cv_expert(self, i, spec, config):
        pieces = []
        for k, (a, b) in enumerate(quarter_windows("2024-01-01")):
            train, target = self.indices(a, b)
            path = self.out / "cv" / f"expert{i}_fold{k}.npz"
            identity = json.dumps(dict(params=config["params"], spec=spec, rows=self.args.cv_rows,
                                       data=self.data_signature), sort_keys=True)
            signature = hashlib.sha256(identity.encode()).hexdigest()
            with checkpoint_lock(path.with_suffix(".lock")):
                meta_path = path.with_suffix(".json")
                cache_valid = path.exists() and meta_path.exists() and json.loads(
                    meta_path.read_text(encoding="utf-8")).get("cache_signature") == signature
                if cache_valid:
                    pred = np.load(path)["predictions"]
                else:
                    self.progress("cross_validation", model=spec["name"], first=a, last=b,
                                  past_training_rows=len(train), prediction_rows=len(target))
                    model = self.fit(spec, config["params"], train, self.args.cv_rows)
                    pred = self.predict_chunks(model, target)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    np.savez_compressed(path, predictions=pred)
                    save_json(path.with_suffix(".json"), dict(cache_signature=signature,
                        train_start=model.training_start, train_end=model.training_end,
                        training_rows=model.training_rows, validation_start=a, validation_end=b,
                        metric=self.evaluation_metric(target,pred,True)))
                    del model
                    gc.collect()
            pieces.append(pred)
        return np.concatenate(pieces)

    def execute(self):
        optuna.logging.set_verbosity(optuna.logging.WARNING)
        self.load()
        tuned = [None] * len(self.specs)
        pending = set(range(len(self.specs)))
        while pending:
            progressed = False
            for i in list(sorted(pending)):
                config = self.tune(i, self.specs[i], wait=False)
                if config is not None:
                    tuned[i] = config
                    pending.remove(i)
                    progressed = True
            if not progressed:
                # Use spare CPU for independent CV while a helper finishes an expensive search.
                ready = [i for i, config in enumerate(tuned) if config is not None and
                         not (self.out / "cv" / f"expert{i}_fold11.npz").exists()]
                if ready:
                    i = ready[0]
                    self.cv_expert(i, self.specs[i], tuned[i])
                else:
                    time.sleep(5)
        windows = quarter_windows("2024-01-01")
        all_indices = np.concatenate([self.indices(a, b)[1] for a, b in windows])
        P = np.empty((len(all_indices), len(self.specs)), dtype=np.float64)
        pending_cv = set(range(len(self.specs)))
        waiting = False
        while pending_cv:
            progressed = False
            for i in sorted(pending_cv):
                try:
                    P[:, i] = self.cv_expert(i, self.specs[i], tuned[i], wait=False)
                except BlockingIOError:
                    continue
                pending_cv.remove(i)
                progressed = True
            if not progressed:
                if not waiting:
                    self.progress("waiting_for_cv_worker", expert_indices=sorted(pending_cv))
                time.sleep(5)
            waiting = not progressed
        cv_times = self.times.iloc[all_indices]
        operational_scales = past_unit_scales(self.f, all_indices, {})
        P[~np.isfinite(operational_scales)] = 0
        fit_meta = (cv_times < pd.Timestamp("2025-01-01", tz="Asia/Seoul")-pd.Timedelta(days=2)).to_numpy()
        select = ((cv_times >= pd.Timestamp("2025-01-01", tz="Asia/Seoul")) &
                  (cv_times < pd.Timestamp("2026-01-01", tz="Asia/Seoul")-pd.Timedelta(days=2))).to_numpy()
        evaluate = (cv_times >= pd.Timestamp("2026-01-01", tz="Asia/Seoul")).to_numpy()
        scores = [self.evaluation_metric(all_indices[select], P[select, i])[
            "macro_plant_wape_pct"] for i in range(len(self.specs))]
        ranking = np.argsort(scores)
        # Complementarity is measured on 2024 OOF only, then checked on 2025.
        diversity_columns = [int(np.argmin([self.evaluation_metric(all_indices[fit_meta],
            P[fit_meta, i])["macro_plant_wape_pct"] for i in range(len(self.specs))]))]
        while len(diversity_columns) < 5:
            remaining = [i for i in range(len(self.specs)) if i not in diversity_columns]
            addition = min(remaining, key=lambda i: self.evaluation_metric(all_indices[fit_meta],
                P[fit_meta][:, diversity_columns+[i]].mean(axis=1))[
                    "macro_plant_wape_pct"])
            diversity_columns.append(addition)
        pool_sizes = getattr(self,"stack_pool_sizes",(3,5,8,len(self.specs)))
        pools = [ranking[:count].tolist() for count in sorted(set(pool_sizes))]
        if diversity_columns not in pools:
            pools.append(diversity_columns)
        if any(s.get("expert_kind") for s in self.specs):
            # Explicit ablations and a role-balanced pool prevent specialists from
            # disappearing solely because their whole-cohort individual rank is low.
            for excluded_kind in ("regional","gru"):
                ablation = [int(i) for i in ranking if self.specs[i].get("expert_kind") != excluded_kind][:8]
                if ablation not in pools:
                    pools.append(ablation)
            roles = [int(i) for i,s in enumerate(self.specs) if s.get("expert_kind") in {"shared","regional","regime","gru"}]
            roles += [int(i) for i in ranking if self.specs[i]["family"] == "local_lightgbm"][:1]
            roles += [int(i) for i in ranking if i not in roles][:2]
            if roles not in pools:
                pools.append(roles)
        selection_results = []
        best_config = None
        for pool in pools:
            columns = np.asarray(pool)
            count = len(columns)
            names = [self.specs[i]["name"] for i in columns]
            for correction in (False, True):
                self.progress("stack_selection", expert_count=count, nonlinear_correction=correction)
                identity = json.dumps(dict(data=self.data_signature, names=names, correction=correction,
                    implementation=inspect.getsource(self.stack_class)+inspect.getsource(MacroStack)+
                    inspect.getsource(past_unit_scales)),sort_keys=True)
                fit_path = self.out / "selection_fit" / (hashlib.sha256(identity.encode()).hexdigest()+".joblib")
                if fit_path.exists():
                    stack = joblib.load(fit_path)
                else:
                    stack = self.stack_class(names, depth=3 if not correction else 5, correction=correction,
                                       threads=self.args.threads)
                    stack.fit(P[fit_meta][:, columns], self.X.iloc[all_indices[fit_meta]], self.y[all_indices[fit_meta]],
                              self.plants[all_indices[fit_meta]])
                    fit_path.parent.mkdir(parents=True,exist_ok=True)
                    joblib.dump(stack,fit_path,compress=3)
                selection_P, selection_X = P[select][:, columns], self.X.iloc[all_indices[select]]
                selection_plants = self.plants[all_indices[select]]
                selection_scales = past_unit_scales(self.f, all_indices[select], stack.scales)
                signals = stack.signals(selection_P, selection_X, selection_plants, selection_scales)
                stack.anchor_index = int(np.argmin(np.asarray(scores)[columns]))
                for temperature in (.005, .01, .025, .05, .1, .25, .5, 1., 2.):
                    stack.temperature = temperature
                    for cancellation in (0., 1.):
                        stack.cancellation_strength = cancellation
                        weights = stack.weights(selection_P, selection_X, selection_plants, signals=signals)
                        for strength in ([.25, .5, .75, 1.] if correction else [0.]):
                            stack.correction_strength = strength
                            for anchor in (0., .25, .5, .75, 1.):
                                stack.anchor_strength = anchor
                                pred = stack.predict(selection_P, selection_X, selection_plants, signals=signals,
                                    weights=weights, unit_scales=selection_scales)
                                score = self.evaluation_metric(all_indices[select], pred)["macro_plant_wape_pct"]
                                record = dict(count=count, columns=columns.tolist(), correction=correction,
                                              temperature=temperature, strength=strength,
                                              cancellation_strength=cancellation, anchor_strength=anchor,
                                              anchor_index=stack.anchor_index, macro_wape_pct=score)
                                selection_results.append(record)
                                if best_config is None or score < best_config["macro_wape_pct"]:
                                    best_config = record
                del stack
                gc.collect()
        save_json(self.out / "selection.json", dict(best=best_config, candidates=selection_results,
            selection_start="2025-01-01T00:00:00+09:00", selection_end_exclusive="2025-12-30T00:00:00+09:00",
            individual_models=[dict(name=s["name"], selection_macro_wape=w) for s, w in zip(self.specs, scores)]))
        columns = best_config["columns"]
        names = [self.specs[i]["name"] for i in columns]
        meta_before = (cv_times < pd.Timestamp("2026-01-01", tz="Asia/Seoul")-pd.Timedelta(days=2)).to_numpy()
        report = dict(primary_metric="macro equal-plant WAPE percent", target_less_than_pct=6.,
            evaluation_cohort_policy=POLICY,
            unit_policy="own past generation before quarter minus 48h; unknown-unit prediction zero; independent 90-observed-day score eligibility",
            final_training_range=["2022-01-01", "2026-10-31"], final_training_rows=len(self.f),
            quality_exclusions=self.excluded, individual_models={}, final_models={})
        for i, spec in enumerate(self.specs):
            report["individual_models"][spec["name"]] = self.evaluation_metric(all_indices[evaluate],P[evaluate,i],True)
        configurations = {}
        for variant, correction in self.variants:
            self.progress("stack_evaluation", variant=variant)
            candidates = [c for c in selection_results if c["columns"] == columns and c["correction"] == correction]
            config = min(candidates, key=lambda c: c["macro_wape_pct"])
            configurations[variant] = config
            stack = self.stack_class(names, depth=3 if not correction else 5, correction=correction, threads=self.args.threads)
            stack.fit(P[meta_before][:, columns], self.X.iloc[all_indices[meta_before]], self.y[all_indices[meta_before]],
                      self.plants[all_indices[meta_before]])
            stack.temperature, stack.correction_strength = config["temperature"], config["strength"]
            stack.cancellation_strength = config["cancellation_strength"]
            stack.anchor_strength, stack.anchor_index = config["anchor_strength"], config["anchor_index"]
            evaluation_scales = past_unit_scales(self.f, all_indices[evaluate], stack.scales)
            pred = stack.predict(P[evaluate][:, columns], self.X.iloc[all_indices[evaluate]],
                self.plants[all_indices[evaluate]], unit_scales=evaluation_scales)
            report["final_models"][variant] = self.evaluation_metric(all_indices[evaluate],pred,True)
            joblib.dump(stack, self.out / f"{variant}_cv_stack.joblib", compress=3)
        report["selected_from_2025_cv"] = self.variants[1 if best_config["correction"] else 0][0]
        save_json(self.out / "evaluation.json", report)
        experts = {}
        for i in columns:
            path = self.out / "full" / f"expert{i}.joblib"
            if path.exists():
                experts[self.specs[i]["name"]] = joblib.load(path)
                continue
            self.progress("full_history_fit", model=self.specs[i]["name"], ALL_RETAINED_ROWS=len(self.f),
                          start=self.times.min(), end=self.times.max())
            model = self.fit(self.specs[i], tuned[i]["params"], np.arange(len(self.f)), maximum=0)
            path.parent.mkdir(parents=True, exist_ok=True)
            joblib.dump(model, path, compress=3)
            experts[self.specs[i]["name"]] = model
        for variant, config in configurations.items():
            self.progress("full_history_stack_fit", variant=variant, out_of_fold_rows=len(all_indices))
            stack = self.stack_class(names, depth=3 if not config["correction"] else 5,
                               correction=config["correction"], threads=self.args.threads)
            stack.fit(P[:, columns], self.X.iloc[all_indices], self.y[all_indices], self.plants[all_indices])
            stack.temperature, stack.correction_strength = config["temperature"], config["strength"]
            stack.cancellation_strength = config["cancellation_strength"]
            stack.anchor_strength, stack.anchor_index = config["anchor_strength"], config["anchor_index"]
            final = self.final_model_class(variant, experts, stack, list(self.X.columns), self.excluded)
            joblib.dump(final, self.out / f"{variant}.joblib", compress=3)
        review = self.out / "calibration_review_required.json"
        if review.exists():
            save_json(review, dict(resolved=True, unit_policy=report["unit_policy"], anchor_grid=[0, .25, .5, .75, 1]))
        self.progress("complete", metrics=report["final_models"], final_training_rows=len(self.f))
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="artifacts/jma_macro_v2")
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--hpo-rows", type=int, default=80000)
    parser.add_argument("--cv-rows", type=int, default=300000)
    parser.add_argument("--threads", type=int, default=6)
    args = parser.parse_args()
    FullRun(args).execute()


if __name__ == "__main__":
    main()
