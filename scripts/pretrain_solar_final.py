"""Precompute independent test/full expert fits after the corresponding safeguards."""
import gc
import json
import os
from pathlib import Path
import time

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from scripts.pretrain_solar_experts import publish, read_json
from scripts.solar_dataset import save_json
from scripts.solar_experts import CATALOG, Expert
from scripts.train_solar_jma import physical_night, sampled, timestamp


def main():
    out = Path("artifacts/jma_20261031")
    split = read_json(out / "split.json")
    frame = pd.read_parquet(out / "snapshot/dataset.parquet")
    frame = frame[frame.scope_id.isin(split["scales"])].reset_index(drop=True)
    X = pd.read_parquet(out / "features.parquet")
    y = (frame.generation_raw / frame.scope_id.map(split["scales"])).to_numpy(dtype=np.float32)
    times, daylight = frame.target_start, X.solar_elevation.to_numpy() > 0
    params = read_json(out / "expert_params.json")
    log_path = out / "parallel_fit_log.json"
    log = read_json(log_path) or []
    completed = []
    for phase in ("test", "full_20261031"):
        # Full-period labels cannot influence any model/temperature selection or test evaluation.
        prerequisite = "stack_selection.json" if phase == "test" else "evaluation.json"
        while not (out / prerequisite).exists():
            time.sleep(5)
        if phase == "test":
            prior = np.flatnonzero((times < timestamp("2026-07-01") - pd.Timedelta(days=2)) & daylight)
            target = np.flatnonzero((times >= timestamp("2026-07-01")) & (times < timestamp("2026-11-01")))
        else:
            prior, target = np.flatnonzero(daylight), None
        for n, name in list(enumerate(CATALOG))[3:]:
            key = f"expert{n}_{phase}"
            directory = out / "checkpoints"
            model_path, npy_path = directory / (key + ".joblib"), directory / (key + ".npy")
            if (target is not None and npy_path.exists()) or (target is None and model_path.exists()):
                continue
            indices = sampled(prior, 220000 if CATALOG[name][0] in {"extra", "forest", "mlp"} else 0)
            print(json.dumps(dict(helper_fit=key, model=name, rows=len(indices)), ensure_ascii=False), flush=True)
            model = Expert(name, params[name]["params"], 6)
            with threadpool_limits(limits=6):
                model.fit(X.iloc[indices], y[indices])
                if target is not None:
                    pieces = []
                    for chunk in np.array_split(target, max(1, int(np.ceil(len(target) / 70000)))):
                        pieces.append(physical_night(model.predict(X.iloc[chunk]), X.iloc[chunk]))
                    temporary_npy = directory / f"{key}.finalhelper{os.getpid()}.npy"
                    np.save(temporary_npy, np.concatenate(pieces))
            temporary_model = directory / f"{key}.finalhelper{os.getpid()}.joblib"
            joblib.dump(model, temporary_model, compress=3)
            publish(temporary_model, model_path)
            if target is not None:
                publish(temporary_npy, npy_path)
            log.append(dict(model=name, checkpoint=key, rows=len(indices), available_rows=len(prior),
                            train_start=times.iloc[indices].min(), train_end=times.iloc[indices].max(),
                            executor="parallel final CPU helper", prerequisite=prerequisite))
            save_json(log_path, log)
            completed.append(key)
            del model
            gc.collect()
    save_json(out / "parallel_final_execution.json", dict(status="complete", threads=6,
        completed_checkpoints=completed, test_fit_after_selection=True, full_fit_after_test_evaluation=True,
        command="python -m scripts.pretrain_solar_final"))
    print("Independent final-stage checkpoints complete", flush=True)


if __name__ == "__main__":
    main()
