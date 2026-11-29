"""Export recorded model structures and out-of-sample errors for the web UI."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def metrics(frame, prediction):
    from backend.app.model_metrics import evaluate
    return evaluate(frame.generation_raw.to_numpy(dtype=float), frame[prediction].to_numpy(dtype=float),
                    frame.scale.to_numpy(dtype=float), frame.scope_id.to_numpy(dtype=str))


def export(experiment, destination):
    architecture = read_json(experiment / "architecture.json")
    evaluation = read_json(experiment / "evaluation.json")
    artifacts = Path("artifacts") / experiment.name
    predictions = pd.read_parquet(artifacts / "test_predictions.parquet")
    coverage = read_json(experiment / "data_coverage.json")
    eligible = {row["scope_id"] for row in coverage}
    frame = pd.read_parquet(artifacts / "snapshot/dataset.parquet", columns=["scope_id", "target_start"])
    frame = frame.loc[frame.scope_id.isin(eligible)].reset_index(drop=True)
    solar = pd.read_parquet(artifacts / "features.parquet", columns=["solar_elevation"])
    assert len(frame) == len(solar), "Feature cache does not match the recorded snapshot"
    frame["daylight"] = solar.solar_elevation.to_numpy() > 0
    joined = predictions.merge(frame, on=["scope_id", "target_start"], how="left", validate="one_to_one")
    assert joined.daylight.notna().all(), "Missing daylight classification"
    models = []
    families = {}
    variant_counts = {}
    for version, recorded in evaluation["final_models"].items():
        experts = []
        for expert in architecture["specialists"]:
            name = expert["name"]
            experts.append({**{k: expert[k] for k in ["name", "family", "topic", "feature_columns", "params", "input_feature_count", "preprocessing"]},
                            "id": name, "weight": {"day": evaluation["mean_daylight_weights"][version][name],
                                                    "all": recorded["mean_weights"][name]}})
        signature = json.dumps([{k: e[k] for k in ["id", "family", "feature_columns", "params", "preprocessing"]} for e in experts], sort_keys=True)
        family = families.setdefault(signature, f"Ver{len(families) + 1}")
        variant_counts[family] = variant_counts.get(family, 0) + 1
        identifier = f"{family}_{variant_counts[family]}"
        models.append(dict(id=identifier, family=family, label=identifier, evaluation_key=version,
                           weighting_mode="dynamic", experts=experts,
                           gate=architecture["evaluation_gates"][version],
                           metrics={scope: metrics(part, version) for scope, part in
                                    [("all", joined), ("day", joined.loc[joined.daylight])]}))
        expected = recorded["daylight_scale_normalized_mae"]
        assert abs(models[-1]["metrics"]["day"]["normalized_mae"] - expected) < 1e-6
    names = {row["scope_id"]: row["name"] for row in coverage}
    plants = [dict(id=plant, name=names.get(plant, plant)) for plant in sorted(predictions.scope_id.unique())]
    result = dict(default_model=next(m["id"] for m in models if m["evaluation_key"] == evaluation["selected_before_test"]), models=models, plants=plants,
                  test_start=evaluation["test_start"], test_end=evaluation["test_end"],
                  training_start="2022-01-01", training_end="2026-10-31",
                  training_rows=evaluation["rows"], training_plants=evaluation["plants"],
                  source_experiment=experiment.name)
    service = Path("data/model_analysis")
    service.mkdir(parents=True, exist_ok=True)
    (service / "catalog.json").write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    columns = list(dict.fromkeys(e["id"] for model in models for e in model["experts"]))
    np.savez_compressed(service / "test_predictions.npz", actual=joined.generation_raw.to_numpy(dtype=float),
                        scale=joined.scale.to_numpy(dtype=float), plants=joined.scope_id.to_numpy(dtype=str),
                        predictions=joined[columns].to_numpy(dtype=float), columns=np.array(columns),
                        daylight=joined.daylight.to_numpy(dtype=bool))
    destination.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({m["id"]: {scope: {k: v for k, v in row.items() if k != "per_plant"}
                               for scope, row in m["metrics"].items()} for m in models}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", type=Path, default=Path("docs/reports/jma_20261031"))
    parser.add_argument("--output", type=Path, default=Path("frontend/src/modelCatalog.json"))
    args = parser.parse_args()
    export(args.experiment, args.output)
