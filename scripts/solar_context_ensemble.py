"""Condition-specific, past-OOF LAD mixtures and deployable direct ensemble."""
import numpy as np
import pandas as pd

from scripts.evaluate_solar_wape_blend import simplex_lad, refine_full_lad
from scripts.solar_macro_models import plant_balanced_indices


def align_model_features(X, names):
    """Absent one-hot categories are zero; absent weather remains missing."""
    out = X.reindex(columns=names)
    plant_columns = [c for c in names if c.startswith("plant_")]
    out[plant_columns] = out[plant_columns].fillna(0.)
    return out


def conditions(X):
    cloud = X.gfs1_cloud_cover.fillna(X.jma1_cloud_cover).to_numpy()
    cloud = np.where(np.isfinite(cloud), np.digitize(cloud, [30, 70]), 3)
    sun = np.digitize(X.solar_elevation.to_numpy(), [10, 35])
    spread = (X.gfs1_cloud_cover-X.jma1_cloud_cover).abs().to_numpy()
    spread = np.where(np.isfinite(spread), np.digitize(spread, [20, 40]), 3)
    state = X.state_history_zero_fraction7.to_numpy()
    state = np.where(np.isfinite(state), (state > .7).astype(int), 2)
    result = dict(cloud=cloud, sun=sun, spread=spread, history=state)
    # New optional regimes preserve the four historical definitions above.
    # Missing/invalid forecasts have their own bucket, never a fabricated zero.
    def forecast(variable, lower, upper, sources=("gfs1", "jma1", "gfs2", "jma2")):
        values = np.full(len(X), np.nan)
        for prefix in sources:
            column = f"{prefix}_{variable}"
            if column in X:
                candidate = X[column].to_numpy(dtype=float)
                take = ~np.isfinite(values) & np.isfinite(candidate) & (candidate >= lower) & (candidate <= upper)
                values[take] = candidate[take]
        return values
    def buckets(values, boundaries):
        return np.where(np.isfinite(values), np.digitize(values, boundaries), len(boundaries)+1)
    temperature = forecast("temperature_2m", -80, 65)
    wind = forecast("wind_speed_10m", 0, 120)
    ghi = forecast("shortwave_radiation", 0, 2000, ("gfs1", "gfs2"))
    result["temperature"] = buckets(temperature, [10, 28])
    result["wind"] = buckets(wind, [2, 6])
    result["thermal"] = buckets(temperature + ghi/(25.+6.84*wind), [35, 50])
    aspect = X["solar_azimuth_sin"].to_numpy(dtype=float) if "solar_azimuth_sin" in X else np.full(len(X), np.nan)
    result["aspect"] = buckets(aspect, [-.15, .15])
    revision = np.full(len(X), np.nan)
    if "gfs2_cloud_cover" in X:
        first = X.gfs1_cloud_cover.to_numpy(dtype=float)
        second = X.gfs2_cloud_cover.to_numpy(dtype=float)
        valid = np.isfinite(first) & np.isfinite(second) & (first >= 0) & (first <= 100) & (second >= 0) & (second <= 100)
        revision[valid] = np.abs(first[valid]-second[valid])
    result["revision"] = buckets(revision, [10, 30])
    return result


def condition_keys(plants, X, mode):
    plants = np.asarray(plants, dtype=str)
    if mode == "global":
        return np.full(len(plants), "global")
    if mode == "plant":
        return plants
    regime = conditions(X)
    keys = plants.copy()
    for item in mode.split("_")[1:]:
        keys = np.char.add(np.char.add(keys, "|"), regime[item].astype(str))
    return keys


class ContextErrorTables:
    MODES = ("plant", "plant_cloud", "plant_cloud_sun", "plant_cloud_spread", "plant_cloud_history",
             "plant_cloud_temperature", "plant_cloud_thermal", "plant_cloud_wind",
             "plant_cloud_aspect", "plant_cloud_revision")

    def fit(self, P, y, plants, X, rows, full=False, modes=None):
        requested = self.MODES if modes is None else tuple(modes)
        if any(mode not in (*self.MODES, "global") for mode in requested):
            raise ValueError("Unknown conditional weight mode")
        # Selection searches every mode; later CV and final fitting need only
        # the chosen mode plus the unchanged plant parent used for shrinkage.
        fitted_modes = tuple(dict.fromkeys(("plant", *(m for m in requested if m != "global"))))
        plants, y, rows = np.asarray(plants), np.asarray(y), np.asarray(rows)
        self.scales = pd.DataFrame(dict(p=plants[rows], y=y[rows])).groupby("p").y.mean().to_dict()
        valid = rows[np.array([self.scales[p] > 0 for p in plants[rows]])]
        if not len(valid):
            self.global_weights = np.full(P.shape[1], 1/P.shape[1])
            self.tables, self.audit = {mode: {} for mode in fitted_modes}, {}
            return self
        sample = plant_balanced_indices(valid, plants, 6000)
        scale = np.array([self.scales[p] for p in plants[sample]])
        counts = pd.Series(plants[sample]).value_counts().to_dict()
        weights = np.array([1/counts[p] for p in plants[sample]])
        self.global_weights = simplex_lad(P[sample]/scale[:, None], y[sample]/scale, weights)
        self.tables, self.audit = {}, {}
        if full:
            scale = np.array([self.scales[p] for p in plants[valid]])
            counts = pd.Series(plants[valid]).value_counts().to_dict()
            weights = np.array([1/counts[p] for p in plants[valid]])
            self.global_weights, self.audit["global"] = refine_full_lad(
                P[valid]/scale[:, None], y[valid]/scale, self.global_weights, weights)
        for mode in fitted_modes:
            table = {}
            keys = condition_keys(plants[valid], X.iloc[valid], mode)
            for key in sorted(set(keys)):
                own = valid[keys == key]
                if len(own) < 72:
                    continue
                sampled = own[np.linspace(0, len(own)-1, min(128, len(own)), dtype=int)]
                normalization = self.scales[plants[own[0]]]
                w = simplex_lad(P[sampled]/normalization, y[sampled]/normalization)
                if full:
                    w, self.audit[f"{mode}:{key}"] = refine_full_lad(
                        P[own]/normalization, y[own]/normalization, w)
                table[str(key)] = (w, len(own))
            self.tables[mode] = table
        self.training_rows = len(rows)
        return self

    def weights(self, plants, X, mode, shrink):
        plants = np.asarray(plants, dtype=str)
        if mode == "global":
            return np.tile(self.global_weights, (len(plants), 1))
        result = np.empty((len(plants), len(self.global_weights)))
        keys = condition_keys(plants, X, mode)
        for key in set(keys):
            rows = np.flatnonzero(keys == key)
            p = plants[rows[0]]
            parent, count = self.tables["plant"].get(str(p), (self.global_weights, 0))
            amount = count/(count+shrink) if count else 0.
            parent = amount*parent+(1-amount)*self.global_weights
            if mode == "plant":
                w = parent
            else:
                w, count = self.tables[mode].get(str(key), (parent, 0))
                amount = count/(count+shrink) if count else 0.
                w = amount*w+(1-amount)*parent
            result[rows] = w
        return result

    def predict(self, P, plants, X, mode, shrink):
        return np.maximum(np.sum(P*self.weights(plants, X, mode, shrink), axis=1), 0.)


class PhysicalEnsembleModel:
    """All experts serialized together; current/future generation is not an input."""
    uses_generation_history = True
    minimum_generation_lag_hours = 96
    training_start, training_end = "2022-01-01", "2026-10-31"

    def __init__(self, version, experts, names, feature_names, excluded, tables, mode, shrink):
        self.version, self.experts, self.names = version, list(experts), list(names)
        self.feature_names, self.excluded = list(feature_names), list(excluded)
        self.tables, self.mode, self.shrink = tables, mode, shrink

    def predict(self, frame, history=None):
        from scripts.solar_history_models import load_recorded_history, add_history
        from scripts.solar_multinwp_data import multi_features
        if history is None:
            history = load_recorded_history(frame)
        if history.empty:
            raise ValueError("Past generation is required; missing records are not zero output")
        if set(frame.scope_id) & set(self.excluded):
            raise ValueError("Excluded source-quality plant")
        known = set().union(*(set(e.scales) for e in self.experts))
        if set(frame.scope_id)-known:
            raise ValueError("Plant not fitted in final experts")
        X = align_model_features(add_history(frame, multi_features(frame), history), self.feature_names)
        plants = frame.scope_id.to_numpy()
        P = np.column_stack([e.predict(X, plants) for e in self.experts])
        weights = self.tables.weights(plants, X, self.mode, self.shrink)
        prediction = np.maximum((P*weights).sum(axis=1), 0.)
        prediction[X.solar_elevation.to_numpy() < -6] = 0.
        output = frame[["scope_id", "target_start"]].reset_index(drop=True)
        output["prediction_raw"], output["model_version"] = prediction, self.version
        output["additive_correction_raw"] = 0.
        return output, pd.DataFrame(weights, columns=self.names)


def error_profiles(frame, X, P, names, eligible):
    """Diagnostic only: conditions, accuracy, bias and sign co-movement."""
    rows = np.flatnonzero(eligible)
    actual = frame.generation_raw.to_numpy()[rows]
    plants = frame.scope_id.to_numpy()[rows]
    regimes = conditions(X.iloc[rows])
    records = []
    groups = [("overall", np.ones(len(rows), dtype=bool))]
    for condition, values in regimes.items():
        groups.extend((f"{condition}={value}", values == value) for value in sorted(set(values)))
    month = frame.target_start.iloc[rows].dt.tz_convert("Asia/Seoul").dt.month.to_numpy()
    for season, months in dict(winter=[12,1,2], spring=[3,4,5], summer=[6,7,8], autumn=[9,10,11]).items():
        groups.append((season, np.isin(month, months)))
    from scripts.solar_validation import macro_wape
    for condition, mask in groups:
        for j, name in enumerate(names):
            metric = macro_wape(plants[mask], actual[mask], P[rows, j][mask])
            biases = [v["bias_pct"] for v in metric["per_plant"] if v["bias_pct"] is not None]
            error = P[rows, j][mask]-actual[mask]
            records.append(dict(condition=condition, name=name, rows=int(mask.sum()),
                wape_pct=metric["macro_plant_wape_pct"],
                mean_plant_bias_pct=float(np.mean(biases)) if biases else None,
                overprediction_fraction=float(np.mean(error > 0)), underprediction_fraction=float(np.mean(error < 0))))
    # Normalize only for this descriptive audit; these scales never fit weights.
    means = pd.Series(actual).groupby(plants).mean().to_dict()
    scale = np.array([means[p] for p in plants])
    valid = scale > 0
    residual = (P[rows][valid]-actual[valid, None])/scale[valid, None]
    pairs = []
    for a in range(len(names)):
        for b in range(a+1, len(names)):
            x, y = residual[:, a], residual[:, b]
            corr = float(np.corrcoef(x, y)[0, 1]) if np.std(x) > 0 and np.std(y) > 0 else None
            pairs.append(dict(a=names[a], b=names[b], normalized_error_correlation=corr,
                opposite_sign_fraction=float(np.mean(x*y < 0))))
    return dict(condition_profiles=records, pair_error_relationships=pairs,
        evaluation_truth_used_only_for_descriptive_audit=True)
