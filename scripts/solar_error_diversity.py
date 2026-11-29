"""Plant-equal signed-error diagnostics for causal validation predictions."""
import numpy as np
import pandas as pd


def error_diversity(plants, actual, predictions, names):
    plants, actual = np.asarray(plants), np.asarray(actual, dtype=float)
    predictions = np.asarray(predictions, dtype=float)
    means = pd.DataFrame({"plant": plants, "y": np.abs(actual)}).groupby("plant").y.mean()
    valid = np.isin(plants, means[means > 0].index)
    plants, actual, predictions = plants[valid], actual[valid], predictions[valid]
    if not len(actual):
        return {"defined_plants": 0, "models": {}, "pairs": []}
    scale = np.array([means[p] for p in plants])
    counts = pd.Series(plants).value_counts()
    weights = np.array([1 / counts[p] for p in plants])
    weights /= weights.sum()
    residual = (predictions - actual[:, None]) / scale[:, None]
    bias = np.sum(residual * weights[:, None], axis=0)
    centered = residual - bias
    covariance = (centered * weights[:, None]).T @ centered
    std = np.sqrt(np.maximum(np.diag(covariance), 0))
    models = {name: {"signed_bias_pct": float(100*bias[i]),
        "overprediction_pct": float(100*np.sum(weights*np.maximum(residual[:, i], 0))),
        "underprediction_pct": float(100*np.sum(weights*np.maximum(-residual[:, i], 0))),
        "macro_wape_pct": float(100*np.sum(weights*np.abs(residual[:, i])))}
        for i, name in enumerate(names)}
    pairs = []
    for i in range(len(names)):
        for j in range(i+1, len(names)):
            separate = np.sum(weights*(np.abs(residual[:, i])+np.abs(residual[:, j]))/2)
            combined = np.sum(weights*np.abs((residual[:, i]+residual[:, j])/2))
            correlation = float(covariance[i, j]/(std[i]*std[j])) if std[i]*std[j] > 0 else None
            pairs.append(dict(models=[names[i], names[j]], signed_error_correlation=correlation,
                opposite_direction_fraction=float(np.sum(weights*(residual[:, i]*residual[:, j] < 0))),
                equal_blend_macro_wape_pct=float(100*combined),
                cancellation_gain_percentage_points=float(100*(separate-combined)),
                gain_vs_better_member_percentage_points=float(min(models[names[i]]["macro_wape_pct"],
                    models[names[j]]["macro_wape_pct"])-100*combined)))
    return dict(defined_plants=len(means[means > 0]), zero_energy_plants_excluded=int((means <= 0).sum()),
        sign_convention="prediction - actual; positive=overprediction", models=models, pairs=pairs)
