"""Metrics for held-out, per-plant raw generation values."""
import numpy as np


def evaluate(actual, predicted, scale, plants):
    if not len(actual):
        return {"rows": 0, "normalized_mae": None, "normalized_rmse": None,
                "wape": None, "wape_plants": 0, "per_plant": {}}
    error = np.asarray(predicted, dtype=float) - actual
    normalized = error / scale
    per_plant = {}
    for plant in np.unique(plants):
        mask = plants == plant
        delta, y = error[mask], actual[mask]
        denominator = float(np.abs(y).sum())
        per_plant[str(plant)] = dict(
            rows=int(mask.sum()), mae=float(np.abs(delta).mean()),
            rmse=float(np.sqrt(np.mean(delta ** 2))), bias=float(delta.mean()),
            wape=100 * float(np.abs(delta).sum()) / denominator if denominator > 0 else None,
            normalized_mae=float(np.abs(normalized[mask]).mean()),
            normalized_rmse=float(np.sqrt(np.mean(normalized[mask] ** 2))))
    rates = [r["wape"] for r in per_plant.values() if r["wape"] is not None]
    return dict(rows=len(actual), normalized_mae=float(np.abs(normalized).mean()),
                normalized_rmse=float(np.sqrt(np.mean(normalized ** 2))),
                wape=float(np.mean(rates)) if rates else None,
                wape_plants=len(rates), per_plant=per_plant)
