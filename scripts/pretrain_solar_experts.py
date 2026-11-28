"""Optional CPU helper: precompute independent OOF/selection expert checkpoints.

Run alongside train_solar_jma with identical output/settings. It never trains on
test-period labels and publishes only fully written model/prediction checkpoints.
"""
import argparse
import gc
import json
import os
from pathlib import Path
import time

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from scripts.solar_dataset import save_json
from scripts.solar_experts import CATALOG, Expert
from scripts.train_solar_jma import physical_night, sampled, timestamp


def read_json(path):
    # Parent writes small state files; retry while a write is in progress.
    for _ in range(20):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            time.sleep(.25)
    return {}


def publish(temporary, target):
    for _ in range(60):
        try:
            os.replace(temporary, target)
            return
        except PermissionError:
            time.sleep(.5)
    raise RuntimeError(f"Cannot publish checkpoint: {target}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="artifacts/jma_20261031")
    parser.add_argument("--threads", type=int, default=6)
    parser.add_argument("--forest-rows", type=int, default=220000)
    args = parser.parse_args()
    out = Path(args.output)
    split = read_json(out / "split.json")
    if not split:
        raise ValueError("Start the primary trainer first")
    frame = pd.read_parquet(out / "snapshot/dataset.parquet")
    frame = frame[frame.scope_id.isin(split["scales"])].reset_index(drop=True)
    X = pd.read_parquet(out / "features.parquet")
    if len(X) != len(frame):
        raise ValueError("Feature snapshot mismatch")
    times = frame.target_start
    y = (frame.generation_raw / frame.scope_id.map(split["scales"])).to_numpy(dtype=np.float32)
    daylight = X.solar_elevation.to_numpy() > 0
    tasks = [("2025-04-01", "2025-07-01", "oof0"), ("2025-07-01", "2025-10-01", "oof1"),
             ("2025-10-01", "2026-01-01", "oof2"), ("2026-01-01", "2026-07-01", "selection")]
    log_path = out / "parallel_fit_log.json"
    log = read_json(log_path) or []
    for n, name in list(enumerate(CATALOG))[3:]:
        while True:
            params = read_json(out / "expert_params.json")
            if name in params:
                break
            time.sleep(5)
        for start, end, phase in tasks:
            key = f"expert{n}_{phase}"
            directory = out / "checkpoints"
            directory.mkdir(exist_ok=True)
            target_npy = directory / (key + ".npy")
            if target_npy.exists():
                continue
            prior = np.flatnonzero((times < timestamp(start) - pd.Timedelta(days=2)) & daylight)
            indices = sampled(prior, args.forest_rows if CATALOG[name][0] in {"extra", "forest", "mlp"} else 0)
            target = np.flatnonzero((times >= timestamp(start)) & (times < timestamp(end)))
            print(json.dumps(dict(helper_fit=key, model=name, rows=len(indices)), ensure_ascii=False), flush=True)
            model = Expert(name, params[name]["params"], args.threads)
            with threadpool_limits(limits=args.threads):
                model.fit(X.iloc[indices], y[indices])
                predictions = []
                for chunk in np.array_split(target, max(1, int(np.ceil(len(target) / 70000)))):
                    predictions.append(physical_night(model.predict(X.iloc[chunk]), X.iloc[chunk]))
            temp_model = directory / f"{key}.helper{os.getpid()}.joblib"
            temp_npy = directory / f"{key}.helper{os.getpid()}.npy"
            joblib.dump(model, temp_model, compress=3)
            np.save(temp_npy, np.concatenate(predictions))
            # Primary trainer sees either no checkpoint or a complete checkpoint.
            publish(temp_model, directory / (key + ".joblib"))
            publish(temp_npy, target_npy)
            log.append(dict(model=name, checkpoint=key, rows=len(indices), available_rows=len(prior),
                            train_start=times.iloc[indices].min(), train_end=times.iloc[indices].max(),
                            executor="parallel CPU helper"))
            save_json(log_path, log)
            del model
            gc.collect()
    save_json(out / "parallel_execution.json", dict(status="complete", threads=args.threads,
        forest_mlp_rows=args.forest_rows, checkpoint_count=len(log),
        command="python -m scripts.pretrain_solar_experts --output " + args.output,
        test_labels_used=False))
    print("Independent OOF/selection checkpoints complete", flush=True)


if __name__ == "__main__":
    main()
