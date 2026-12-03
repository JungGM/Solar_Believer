"""DirectML GRU/TCN/attention comparison with the unchanged historical score."""
import gc
import hashlib
import inspect
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import torch
import torch_directml

from scripts.solar_evaluation_cohort import evaluation_cohort
from scripts.solar_neural_models import WeatherNeuralExpert, PortableAdamW
from scripts.solar_validation import quarter_windows, macro_wape

SOURCE = Path("artifacts/jma_gfs_history_v5")
OUT = Path("artifacts/jma_gfs_neural_v9")
REPORT = Path("docs/reports/jma_gfs_neural_v9")


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf8")


def balanced(indices, plants, maximum, seed=20261203):
    if not maximum or len(indices) <= maximum:
        return np.asarray(indices)
    groups = pd.Series(plants[indices], index=indices).groupby(plants[indices]).groups
    count = max(1, maximum//len(groups))
    rng = np.random.default_rng(seed)
    return np.sort(np.concatenate([rng.choice(v, min(count, len(v)), replace=False) for v in groups.values()]))


def gpu_prediction(expert, model, device, X, plants):
    result = []
    model.eval()
    with torch.no_grad():
        for a in range(0, len(X), 2048):
            b = min(a+2048, len(X))
            seq, static, ids, day = expert.arrays(X.iloc[a:b], plants[a:b])
            predicted = model(torch.from_numpy(seq).to(device), torch.from_numpy(static).to(device),
                torch.from_numpy(ids).to(device)).cpu().numpy()
            scale = np.array([expert.scales.get(p, 0.) for p in plants[a:b]])
            predicted = np.maximum(predicted*scale*day, 0.)
            predicted[np.isin(plants[a:b], list(expert.zero_only))] = 0.
            result.append(predicted)
    return np.concatenate(result).astype("float32")


def fit(expert, X, y, plants, times, device, cache_name, full=False):
    torch.set_num_threads(2)
    torch.manual_seed(20261203)
    norm = balanced(np.arange(len(y)), plants, 50000)
    expert.prepare(X, y, plants, times, norm)
    chosen = balanced(np.arange(len(y)), plants, 0 if full else 100000)
    # Float32 disk-backed matrices bound RAM even for the all-row final fit.
    cache = OUT/"array_cache"/cache_name
    cache.mkdir(parents=True, exist_ok=True)
    shapes = [(len(chosen), 7, 15), (len(chosen), expert.static_count), (len(chosen),), (len(chosen),)]
    arrays = [np.lib.format.open_memmap(cache/f"array{i}.npy", mode="w+", dtype="int64" if i == 2 else "float32", shape=shape)
        for i,shape in enumerate(shapes)]
    for a in range(0, len(chosen), 8192):
        rows = chosen[a:a+8192]
        batch = expert.arrays(X.iloc[rows], plants[rows])
        for target, values in zip(arrays, batch):
            target[a:a+len(rows)] = values
    for array in arrays:
        array.flush()
    scale = np.array([expert.scales[p] for p in plants[chosen]])
    target = (y[chosen]/scale).astype("float32")
    totals = pd.Series(target).groupby(plants[chosen]).sum().to_dict()
    weights = np.array([1/totals[p] if totals[p] > 0 else 0. for p in plants[chosen]], dtype="float32")
    weights /= max(weights.mean(), 1e-12)
    model = expert.network().to(device).train()
    optimizer = PortableAdamW(model.parameters(), lr=.0007, weight_decay=.001)
    epochs = 6 if full else 20
    rng = np.random.default_rng(20261203)
    block_starts = np.arange(0, len(chosen), 8192)
    losses = []
    for epoch in range(epochs):
        model.train()
        optimizer.lr = .0007*(.3 if epoch >= epochs*3//4 else 1.)
        total = 0.
        for block in rng.permutation(block_starts):
            order = np.arange(block, min(block+8192, len(chosen)))
            rng.shuffle(order)
            for a in range(0, len(order), 1024):
                rows = order[a:a+1024]
                seq, static, ids, day = [torch.from_numpy(np.array(array[rows])).to(device) for array in arrays]
                labels = torch.from_numpy(target[rows]).to(device)
                weight = torch.from_numpy(weights[rows]).to(device)
                optimizer.zero_grad()
                prediction = model(seq, static, ids)*day
                loss = (torch.abs(prediction-labels)*weight).mean()
                loss.backward()
                optimizer.step()
                total += float(loss.detach().cpu())*len(rows)
        losses.append(total/len(chosen))
        print(json.dumps(dict(stage="epoch", model=expert.spec["name"], full=full,
            epoch=epoch+1, epochs=epochs, normalized_weighted_loss=losses[-1], rows=len(chosen))), flush=True)
    expert.store_network(model)
    expert.fitted_rows, expert.epochs, expert.training_loss = len(chosen), epochs, losses
    expert.training_device = "DirectML AMD Radeon RX 5500"
    return expert, model


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    REPORT.mkdir(parents=True, exist_ok=True)
    index = next(i for i in range(torch_directml.device_count()) if "RX 5500" in torch_directml.device_name(i))
    device = torch_directml.device(index)
    specifications = [dict(name=f"전체기상_발전이력융합_{architecture.upper()}{width}", architecture=architecture, width=width)
        for width in (64, 128) for architecture in ("gru", "tcn", "transformer")]
    digest = hashlib.sha256(Path(__file__).read_bytes()+Path("scripts/solar_neural_models.py").read_bytes()+
        (SOURCE/"snapshot/snapshot.json").read_bytes()).hexdigest()
    save(REPORT/"protocol.json", dict(specifications=specifications, device=torch_directml.device_name(index).strip("\0"),
        backend="DirectML", pytorch_version=torch.__version__, core_source_signature=digest,
        sequence="power -240/-168/-120/-96h plus GFS forecast -3/-1/0h; irregular 7-step fusion",
        not_a_24_hour_trajectory_reproduction=True, old_model_predictions_as_inputs=False,
        selection_year=2025, chronological_cv_year=2026, original_score_population_unchanged=True,
        label_embargo_hours=96, final_training_range=["2022-01-01", "2026-10-31"],
        tuning_rows_limit=100000, final_fitting_rows_limit=None, tuning_epochs=20, full_epochs=6,
        maximum_selection_wape_for_full_training_pct=35.,
        relative_admission_to_best=1.15, maximum_selected_neural_experts=3,
        historical_input_availability_verified=False, fresh_blind_test=False))
    plan = json.loads((SOURCE/"plan.json").read_text(encoding="utf8"))
    f = pd.read_parquet(SOURCE/"snapshot/dataset.parquet", columns=["scope_id", "target_start", "generation_raw"])
    f = f.loc[~f.scope_id.isin(plan["source_quality_exclusions"])].reset_index(drop=True)
    names = [c for c in pq.read_schema(SOURCE/"features.parquet").names if not c.startswith("plant_")]
    X = pd.read_parquet(SOURCE/"features.parquet", columns=names)
    if len(f) != len(X) or len(f) != 2110450:
        raise ValueError("Neural cohort differs from frozen normal-source experiment")
    eligible, cohort = evaluation_cohort(f)
    save(REPORT/"evaluation_cohort.json", cohort)
    y, plants, times = f.generation_raw.to_numpy(), f.scope_id.to_numpy(), f.target_start
    def fold(spec, k):
        a,b = quarter_windows("2024-01-01")[k]
        valid = np.flatnonzero((times >= a) & (times < b))
        path = OUT/f"{spec['name']}_fold{k}.npz"
        if path.exists():
            old = np.load(path)
            if str(old["signature"]) == digest and np.array_equal(old["indices"], valid):
                return valid, old["predictions"]
        train = np.flatnonzero(times < a-pd.Timedelta(hours=96))
        training_signature = hashlib.sha256(inspect.getsource(fit).encode()+
            Path("scripts/solar_neural_models.py").read_bytes()+
            Path("scripts/solar_physical_experts.py").read_bytes()+
            (SOURCE/"snapshot/snapshot.json").read_bytes()+train.tobytes()+
            json.dumps(spec, sort_keys=True).encode()).hexdigest()
        checkpoint = OUT/f"{spec['name']}_fold{k}_trained.joblib"
        receipt = checkpoint.with_suffix(".json")
        if checkpoint.exists() and receipt.exists() and json.loads(receipt.read_text())["training_signature"] == training_signature:
            expert = joblib.load(checkpoint)
            network = expert.network().to(device).eval()
        else:
            expert, network = fit(WeatherNeuralExpert(spec), X.iloc[train], y[train], plants[train],
                times.iloc[train], device, f"fold{k}")
            joblib.dump(expert, checkpoint, compress=3)
            save(receipt, dict(training_signature=training_signature, training_end=expert.training_end))
        # Score the exported CPU inference path; GPU is the training device.
        values = expert.predict(X.iloc[valid], plants[valid])
        sample = np.arange(0, min(1024, len(valid)), 7)
        gpu = gpu_prediction(expert, network, device, X.iloc[valid[sample]], plants[valid[sample]])
        normalizer = np.array([expert.scales.get(p, 1.) for p in plants[valid[sample]]])
        # Raw-unit absolute tolerances cannot compare heterogeneous plant units.
        normalized_difference = float(np.max(np.abs(values[sample]-gpu)/normalizer))
        np.testing.assert_allclose(values[sample]/normalizer, gpu/normalizer, rtol=2e-4, atol=5e-5)
        np.savez_compressed(path, indices=valid, predictions=values, signature=digest)
        save(OUT/f"{spec['name']}_fold{k}.json", dict(spec=spec, training_start=expert.training_start,
            training_end=expert.training_end, training_rows=expert.training_rows, fitted_rows=expert.fitted_rows,
            epochs=expert.epochs, training_loss=expert.training_loss, validation_start=str(a), validation_end=str(b),
            device=expert.training_device, gpu_trained_cpu_replay_verified=True,
            cpu_gpu_max_absolute_difference_over_past_p99=normalized_difference,
            scored_inference_backend="exported CPU path"))
        del expert, network
        gc.collect()
        print(json.dumps(dict(stage="fold", model=spec["name"], year=a.year, quarter=a.quarter)), flush=True)
        return valid, values
    def metric(rows, prediction):
        mask = eligible[rows]
        return macro_wape(plants[rows][mask], y[rows][mask], prediction[mask], times.iloc[rows[mask]])
    candidates = []
    for spec in specifications:
        chunks = [fold(spec,k) for k in range(4,8)]
        indices = np.concatenate([v[0] for v in chunks])
        values = np.concatenate([v[1] for v in chunks])
        score = metric(indices, values)
        candidates.append(dict(spec=spec, selection=score))
        save(REPORT/"selection_progress.json", dict(candidates=candidates, total=len(specifications)))
        print(json.dumps(dict(stage="candidate", name=spec["name"], selection_wape_pct=score["macro_plant_wape_pct"])), flush=True)
    candidates.sort(key=lambda v:v["selection"]["macro_plant_wape_pct"])
    admission = min(35., candidates[0]["selection"]["macro_plant_wape_pct"]*1.15)
    selected = []
    for item in candidates:
        if item["selection"]["macro_plant_wape_pct"] <= admission and item["spec"]["architecture"] not in {
                entry["spec"]["architecture"] for entry in selected}:
            selected.append(item)
    save(REPORT/"selection.json", dict(selected=selected, candidates=candidates, selection_uses_only_2025=True))
    if not selected:
        save(OUT/"experts_complete.json", dict(full_experts=0, selected=[], actual_gpu_training=True,
            status="rejected_all_neural_candidates", reason="Every 2025 WAPE exceeded predeclared 35 percent admission threshold"))
        return
    predictions, metrics = [], {}
    for j,item in enumerate(selected):
        chunks = [fold(item["spec"], k) for k in range(12)]
        indices = np.concatenate([v[0] for v in chunks])
        values = np.concatenate([v[1] for v in chunks])
        predictions.append(values)
        current = times.iloc[indices] >= pd.Timestamp("2026-01-01", tz="Asia/Seoul")
        metrics[item["spec"]["name"]] = metric(indices[current], values[current])
        expert, network = fit(WeatherNeuralExpert(item["spec"]), X, y, plants, times,
            device, "full", full=True)
        if expert.fitted_rows != len(f):
            raise ValueError("Neural final expert omitted historical rows")
        joblib.dump(expert, OUT/f"full_expert{j}.joblib", compress=3)
        save(OUT/f"full_expert{j}.json", dict(spec=item["spec"], training_rows=len(f), fitted_rows=expert.fitted_rows,
            training_start=expert.training_start, training_end=expert.training_end, epochs=expert.epochs,
            training_loss=expert.training_loss, backend=expert.training_device, input_columns=expert.columns,
            normalization_sample_rows=50000, sha256=hashlib.sha256((OUT/f"full_expert{j}.joblib").read_bytes()).hexdigest()))
        del expert, network
        gc.collect()
    np.savez_compressed(OUT/"selected_oof.npz", indices=indices, predictions=np.column_stack(predictions))
    save(REPORT/"individual_evaluation.json", dict(models=metrics, original_metric_unchanged=True))
    save(OUT/"experts_complete.json", dict(full_experts=len(selected), final_training_rows=len(f),
        selected=selected, source_signature=digest, actual_gpu_training=True, full_rows_verified=True))


if __name__ == "__main__":
    main()
