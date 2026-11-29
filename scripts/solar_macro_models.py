"""Macro-WAPE-oriented experts; kept separate from the original Ver1 artifacts."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler

from scripts.solar_experts import feature_columns

SPECS = [
    {"name": "운량태양_LightGBM", "family": "lightgbm", "topic": "radiation", "loss": "regression_l1"},
    {"name": "예보변화_LightGBM", "family": "lightgbm", "topic": "revision", "loss": "huber"},
    {"name": "태양물리잔차_LightGBM", "family": "lightgbm", "topic": "physics", "loss": "regression_l1", "residual": True},
    {"name": "전체기상_XGBoost", "family": "xgboost", "topic": "revision", "loss": "reg:absoluteerror"},
    {"name": "운량변화_XGBoost", "family": "xgboost", "topic": "cloud", "loss": "reg:pseudohubererror"},
    {"name": "온습도_CatBoost", "family": "catboost", "topic": "thermal", "loss": "MAE"},
    {"name": "발전소기상_CatBoost", "family": "catboost", "topic": "revision", "loss": "MAE"},
    {"name": "태양물리_HistGBR", "family": "hist", "topic": "physics", "loss": "absolute_error", "residual": True},
    {"name": "구름레짐_ExtraTrees", "family": "extra", "topic": "cloud"},
    {"name": "태양주기_Ridge", "family": "ridge", "topic": "physics"},
    {"name": "온도일사_MLP", "family": "mlp", "topic": "thermal"},
    {"name": "발전소개별_LightGBM", "family": "local_lightgbm", "topic": "revision", "loss": "regression_l1"},
]


def suggest(spec, trial):
    family = spec["family"]
    if family == "local_lightgbm":
        return dict(iterations=trial.suggest_int("iterations", 200, 800, step=50),
            depth=trial.suggest_int("depth", 3, 7), leaves=trial.suggest_int("leaves", 8, 40),
            min_leaf=trial.suggest_int("min_leaf", 5, 40),
            learning_rate=trial.suggest_float("learning_rate", .02, .12, log=True),
            l2=trial.suggest_float("l2", .1, 20, log=True),
            feature_fraction=trial.suggest_float("feature_fraction", .7, 1.),
            half_life=trial.suggest_categorical("half_life", [90, 180, 365, 10000]))
    if family in {"lightgbm", "xgboost", "catboost", "hist"}:
        p = {"iterations": trial.suggest_int("iterations", 250, 1200, step=50),
             "depth": trial.suggest_int("depth", 3, 8),
             "learning_rate": trial.suggest_float("learning_rate", .015, .12, log=True),
             "l2": trial.suggest_float("l2", .1, 30, log=True),
             "half_life": trial.suggest_categorical("half_life", [90, 180, 365, 10000])}
        if family == "lightgbm":
            p.update(leaves=trial.suggest_int("leaves", 15, 80), min_leaf=trial.suggest_int("min_leaf", 20, 160),
                     feature_fraction=trial.suggest_float("feature_fraction", .65, 1.0))
        return p
    if family == "extra":
        return dict(trees=trial.suggest_int("trees", 80, 200, step=20),
                    depth=trial.suggest_int("depth", 12, 25), min_leaf=trial.suggest_int("min_leaf", 5, 50),
                    half_life=trial.suggest_categorical("half_life", [180, 365, 10000]))
    if family == "ridge":
        return dict(alpha=trial.suggest_float("alpha", .1, 1000, log=True), half_life=365)
    return dict(alpha=trial.suggest_float("alpha", 1e-6, .01, log=True),
                width=trial.suggest_categorical("width", [64, 128, 192]),
                learning_rate=trial.suggest_float("learning_rate", .0002, .003, log=True),
                iterations=trial.suggest_int("iterations", 80, 200, step=40), half_life=365)


def plant_balanced_indices(indices, plant_ids, maximum, seed=2026):
    if not maximum or len(indices) <= maximum:
        return np.asarray(indices)
    ids = pd.Series(np.asarray(plant_ids)[indices], index=indices)
    groups = list(ids.groupby(ids, sort=True).groups.values())
    per_plant = max(1, maximum // len(groups))
    rng = np.random.default_rng(seed)
    chosen = [rng.choice(np.asarray(g), min(len(g), per_plant), replace=False) for g in groups]
    return np.sort(np.concatenate(chosen))


class MacroExpert:
    def __init__(self, spec, params, threads=6):
        self.spec, self.params, self.threads = spec, params, threads

    def _input(self, X, fitting=False):
        family = self.spec["family"]
        if fitting:
            self.columns = list(dict.fromkeys(feature_columns(X, self.spec["topic"]) +
                [c for c in X if c == "year" or c.startswith("state_")]))
            self.columns = [c for c in self.columns if X[c].notna().any()]
            if self.spec.get("drop_constants"):
                self.columns = [c for c in self.columns if X[c].nunique(dropna=False) > 1]
                if not self.columns:
                    self.columns = ["clear_ghi"]
            if family == "catboost":
                self.columns = [c for c in self.columns if not c.startswith("plant_")]
        v = X[self.columns].to_numpy(dtype=np.float32)
        if family in {"extra", "ridge", "mlp"}:
            if fitting:
                self.imputer = SimpleImputer(add_indicator=True, keep_empty_features=True)
                v = self.imputer.fit_transform(v)
            else:
                v = self.imputer.transform(v)
        if family in {"ridge", "mlp"}:
            if fitting:
                self.scaler = StandardScaler()
                v = self.scaler.fit_transform(v)
            else:
                v = self.scaler.transform(v)
        if family == "catboost":
            v = pd.DataFrame(v, columns=self.columns)
            v["plant_category"] = X[[c for c in X if c.startswith("plant_")]].idxmax(axis=1).to_numpy()
        return v

    def fit(self, X, raw_y, plant_ids, times):
        plant_ids = np.asarray(plant_ids)
        data = pd.DataFrame({"plant": plant_ids, "y": np.asarray(raw_y), "at": pd.to_datetime(times, utc=True)})
        totals = data.groupby("plant").y.sum()
        self.zero_only_plants = set(totals[totals <= 0].index)
        self.scales = data.loc[data.y > 0].groupby("plant").y.quantile(.99).to_dict()
        positive = [v for v in self.scales.values() if v > 0]
        self.fallback_scale = float(np.median(positive)) if positive else 1.0
        self.scales = {k: self.scales.get(k, 1.0) for k in totals.index}
        scale = np.asarray([self.scales[p] for p in plant_ids])
        y = np.asarray(raw_y) / scale
        self.response_cap = float(np.quantile(y, .9999))
        y_fit = np.minimum(y, self.response_cap)
        data["normalized"] = y
        last = data["at"].max()
        recent = data[data["at"] >= last - pd.Timedelta(days=90)]
        state = recent.groupby("plant").normalized.agg(["mean", lambda s: float((s == 0).mean())])
        state.columns = ["state_recent_mean", "state_zero_fraction"]
        self.state = state.to_dict(orient="index")
        X = self.with_state(X, plant_ids)
        age = (last - data["at"]).dt.total_seconds().to_numpy() / 86400
        recency = np.exp2(-age / self.params.get("half_life", 365))
        denom = pd.Series(recency * np.maximum(y, 0)).groupby(plant_ids).sum().to_dict()
        weight = np.asarray([r / denom[p] if denom[p] > 0 else 0.0 for p, r in zip(plant_ids, recency)])
        if weight.sum() > 0:
            weight /= weight.mean()
        else:
            weight = np.ones_like(weight)
        v = self._input(X, True)
        p, family = self.params, self.spec["family"]
        if family == "lightgbm":
            from lightgbm import LGBMRegressor
            self.model = LGBMRegressor(objective=self.spec["loss"], n_estimators=p["iterations"],
                max_depth=p["depth"], num_leaves=p["leaves"], min_child_samples=p["min_leaf"],
                learning_rate=p["learning_rate"], reg_lambda=p["l2"], colsample_bytree=p["feature_fraction"],
                verbosity=-1, random_state=2026, n_jobs=self.threads)
        elif family == "xgboost":
            from xgboost import XGBRegressor
            self.model = XGBRegressor(objective=self.spec["loss"], n_estimators=p["iterations"],
                max_depth=p["depth"], learning_rate=p["learning_rate"], reg_lambda=p["l2"],
                tree_method="hist", subsample=.85, colsample_bytree=.9, random_state=2026, n_jobs=self.threads)
        elif family == "catboost":
            from catboost import CatBoostRegressor
            self.model = CatBoostRegressor(loss_function=self.spec["loss"], iterations=p["iterations"],
                depth=p["depth"], learning_rate=p["learning_rate"], l2_leaf_reg=p["l2"],
                cat_features=["plant_category"], verbose=False, allow_writing_files=False,
                random_seed=2026, thread_count=self.threads)
        elif family == "hist":
            from sklearn.ensemble import HistGradientBoostingRegressor
            self.model = HistGradientBoostingRegressor(loss="absolute_error", max_iter=p["iterations"],
                max_depth=p["depth"], learning_rate=p["learning_rate"], l2_regularization=p["l2"],
                early_stopping=False, random_state=2026)
        elif family == "extra":
            from sklearn.ensemble import ExtraTreesRegressor
            self.model = ExtraTreesRegressor(n_estimators=p["trees"], max_depth=p["depth"],
                min_samples_leaf=p["min_leaf"], max_features=.8, n_jobs=self.threads, random_state=2026)
        elif family == "ridge":
            from sklearn.linear_model import Ridge
            self.model = Ridge(alpha=p["alpha"])
        else:
            from sklearn.neural_network import MLPRegressor
            self.model = MLPRegressor(hidden_layer_sizes=(p["width"], p["width"] // 2), alpha=p["alpha"],
                learning_rate_init=p["learning_rate"], max_iter=p["iterations"], batch_size=2048,
                early_stopping=False, random_state=2026)
        if self.spec.get("residual"):
            y_fit = y_fit - self.physical(X)
        self.model.fit(v, y_fit, sample_weight=weight)
        self.training_rows = len(y_fit)
        self.training_start, self.training_end = data["at"].min(), data["at"].max()
        return self

    @staticmethod
    def physical(X):
        return X.jma1_cloud_clear_proxy.fillna(X.clear_ghi).to_numpy() / 1000

    def with_state(self, X, plants):
        out = X.copy()
        out["state_recent_mean"] = [self.state.get(p, {}).get("state_recent_mean", 0) for p in plants]
        out["state_zero_fraction"] = [self.state.get(p, {}).get("state_zero_fraction", 0) for p in plants]
        return out

    def predict(self, X, plants):
        plants = np.asarray(plants)
        X = self.with_state(X, plants)
        pred = self.model.predict(self._input(X))
        if self.spec.get("residual"):
            pred += self.physical(X)
        scale = np.asarray([self.scales.get(p, self.fallback_scale) for p in plants])
        pred = np.maximum(pred, 0) * scale
        pred[np.isin(plants, list(self.zero_only_plants))] = 0
        return np.where(X.solar_elevation.to_numpy() < -6, 0, pred).astype("float32")


class LocalMacroExpert:
    """A separate fitted weather-response model for each calibrated plant."""
    def __init__(self, spec, params, threads=6):
        self.spec, self.params, self.threads = spec, params, threads

    def fit(self, X, raw_y, plant_ids, times):
        plants, y = np.asarray(plant_ids), np.asarray(raw_y)
        dates = pd.Series(pd.to_datetime(times, utc=True)).reset_index(drop=True)
        child_spec = {**self.spec, "family": "lightgbm", "drop_constants": True}

        def one(plant):
            rows = np.flatnonzero(plants == plant)
            model = MacroExpert(child_spec, self.params, threads=1)
            model.fit(X.iloc[rows], y[rows], plants[rows], dates.iloc[rows])
            return plant, model

        with ThreadPoolExecutor(max_workers=self.threads) as pool:
            self.models = dict(pool.map(one, sorted(set(plants))))
        self.training_rows = len(y)
        self.training_start, self.training_end = dates.min(), dates.max()
        self.scales = {plant: model.scales[plant] for plant, model in self.models.items()}
        return self

    def predict(self, X, plants):
        plants = np.asarray(plants)
        result = np.zeros(len(plants), dtype=np.float32)
        for plant in set(plants):
            rows = np.flatnonzero(plants == plant)
            if plant in self.models:
                result[rows] = self.models[plant].predict(X.iloc[rows], plants[rows])
        return result


def cancellation_weights(base, signed_errors, strength):
    """Approximate KL-regularized minimization of predicted mixture bias squared.

    Keeps nonnegative unit-sum weights; zero strength exactly preserves accuracy gates.
    Predictions of signed errors use weather and model outputs, never inference truth.
    """
    weights = np.asarray(base, dtype=float).copy()
    if strength <= 0:
        return weights
    signed_errors = np.asarray(signed_errors, dtype=float)
    # Bounded gradient step for each row, including extreme normalized errors.
    step = .2 / (1 + strength * np.max(signed_errors**2, axis=1))
    log_base = np.log(np.maximum(weights, 1e-30))
    for _ in range(12):
        bias = (weights * signed_errors).sum(axis=1)
        gradient = np.log(np.maximum(weights, 1e-30)) - log_base
        gradient += 2 * strength * signed_errors * bias[:, None]
        logits = np.log(np.maximum(weights, 1e-30)) - step[:, None] * gradient
        logits -= logits.max(axis=1, keepdims=True)
        weights = np.exp(logits)
        weights /= weights.sum(axis=1, keepdims=True)
    return weights


class MacroStack:
    def __init__(self, names, depth=4, correction=False, threads=6):
        self.names, self.depth, self.correction, self.threads = names, depth, correction, threads
        self.temperature, self.correction_strength = .1, 1.0
        self.cancellation_strength = 0.
        self.anchor_strength, self.anchor_index = 0., 0

    def design(self, P, X):
        columns = [c for c in X if c in {"year", "hour_sin", "hour_cos", "year_day_sin", "year_day_cos",
            "solar_elevation", "latitude", "longitude", "clear_ghi"} or c.startswith(("jma1_", "revision_", "plant_"))]
        out = X[columns].reset_index(drop=True).copy()
        for i in range(P.shape[1]):
            out[f"prediction_{i}"] = P[:, i]
        out["disagreement"] = P.std(axis=1)
        out.attrs["source_features"] = list(out.columns)
        out.columns = [f"feature_{i}" for i in range(len(out.columns))]
        return out

    def scale_for(self, plants):
        return np.asarray([self.scales.get(p, self.fallback_scale) for p in plants])

    def fit(self, Praw, X, raw_y, plants):
        from lightgbm import LGBMRegressor
        data = pd.DataFrame({"plant": np.asarray(plants), "y": np.asarray(raw_y)})
        means = data.groupby("plant").y.mean()
        self.zero_only_plants = set(means[means <= 0].index)
        positive = means[means > 0]
        self.fallback_scale = float(positive.median()) if len(positive) else 1.
        self.scales = {p: value if value > 0 else self.fallback_scale for p, value in means.items()}
        scale = self.scale_for(plants)
        y, P = np.asarray(raw_y) / scale, Praw / scale[:, None]
        weight = 1 / data.groupby("plant").plant.transform("size").to_numpy()
        weight[np.isin(np.asarray(plants), list(self.zero_only_plants))] = 0
        weight = weight / weight.mean() if weight.sum() > 0 else np.ones_like(weight)
        design = self.design(P, X)
        self.gates = []
        self.signed_gates = []
        for i in range(len(self.names)):
            model = LGBMRegressor(n_estimators=300, max_depth=self.depth, num_leaves=2**self.depth-1,
                learning_rate=.03, min_child_samples=120, reg_lambda=15, verbosity=-1,
                random_state=2026, n_jobs=self.threads)
            model.fit(design, np.abs(P[:, i] - y), sample_weight=weight)
            self.gates.append(model)
            signed = LGBMRegressor(objective="regression_l1", n_estimators=300,
                max_depth=self.depth, num_leaves=2**self.depth-1, learning_rate=.03,
                min_child_samples=120, reg_lambda=15, verbosity=-1,
                random_state=2026, n_jobs=self.threads)
            # Positive = overprediction. All labels are causal out-of-fold errors.
            signed.fit(design, P[:, i] - y, sample_weight=weight)
            self.signed_gates.append(signed)
        if self.correction:
            self.residual = LGBMRegressor(objective="regression_l1", n_estimators=350, max_depth=4,
                num_leaves=15, learning_rate=.025, min_child_samples=150, reg_lambda=15,
                verbosity=-1, random_state=2026, n_jobs=self.threads)
            self.residual.fit(design, y - P.mean(axis=1), sample_weight=weight)
        return self

    def signals(self, Praw, X, plants, unit_scales=None):
        scale = self.scale_for(plants) if unit_scales is None else np.where(
            np.isfinite(unit_scales) & (unit_scales > 0), unit_scales, self.fallback_scale)
        design = self.design(Praw / scale[:, None], X)
        error = np.column_stack([np.maximum(g.predict(design), 0) for g in self.gates])
        signed = np.column_stack([g.predict(design) for g in self.signed_gates])
        corrected = Praw.mean(axis=1) + scale*self.residual.predict(design) if self.correction else None
        return error, signed, corrected

    def weights(self, Praw, X, plants, signals=None, unit_scales=None):
        error, signed, _ = self.signals(Praw, X, plants, unit_scales) if signals is None else signals
        z = -error / self.temperature
        z -= z.max(axis=1, keepdims=True)
        w = np.exp(z)
        w /= w.sum(axis=1, keepdims=True)
        if self.cancellation_strength > 0:
            w = cancellation_weights(w, signed, self.cancellation_strength)
        return w

    def predict(self, Praw, X, plants, signals=None, weights=None, unit_scales=None):
        signals = self.signals(Praw, X, plants, unit_scales) if signals is None else signals
        weights = self.weights(Praw, X, plants, signals, unit_scales) if weights is None else weights
        pred = (weights * Praw).sum(axis=1)
        if self.correction:
            # Residual is centered on the equal expert mean used in its training response.
            corrected = signals[2]
            pred = (1 - self.correction_strength) * pred + self.correction_strength * corrected
        anchor = getattr(self, "anchor_strength", 0.)
        pred = (1-anchor)*pred + anchor*Praw[:, getattr(self, "anchor_index", 0)]
        pred[np.isin(np.asarray(plants), list(self.zero_only_plants))] = 0
        calibrated = np.isin(np.asarray(plants), list(self.scales)) if unit_scales is None else (
            np.isfinite(unit_scales) & (unit_scales > 0))
        pred[~calibrated] = 0
        return np.where(X.solar_elevation.to_numpy() < -6, 0, np.maximum(pred, 0))

    def contributions(self, Praw, X, plants, signals=None, unit_scales=None):
        """Exact expert coefficients and additive correction before output clipping."""
        signals = self.signals(Praw, X, plants, unit_scales) if signals is None else signals
        weights = self.weights(Praw, X, plants, signals, unit_scales)
        correction = np.zeros(len(Praw))
        if self.correction:
            strength = self.correction_strength
            weights = (1-strength)*weights + strength/Praw.shape[1]
            correction = strength*(signals[2]-Praw.mean(axis=1))
        anchor = getattr(self, "anchor_strength", 0.)
        weights *= 1-anchor
        weights[:, getattr(self, "anchor_index", 0)] += anchor
        correction *= 1-anchor
        return weights, correction


class FullHistoryModel:
    def __init__(self, name, experts, stack, columns, excluded):
        self.version, self.experts, self.stack = name, experts, stack
        self.feature_names, self.excluded = columns, excluded
        self.training_start, self.training_end = "2022-01-01", "2026-10-31"

    def complete_meta_scales(self, raw_y, plants):
        """Fill missing unit-normalization scales from final training data only.

        An asset with observations only before the OOF window has fitted base
        experts but no meta normalization. Keep every already fitted meta scale.
        """
        means = pd.DataFrame({"plant": np.asarray(plants), "y": np.asarray(raw_y)}).groupby("plant").y.mean()
        added = []
        for plant, mean in means.items():
            if plant in self.stack.scales:
                continue
            self.stack.scales[plant] = float(mean) if mean > 0 else self.stack.fallback_scale
            if mean <= 0:
                self.stack.zero_only_plants.add(plant)
            added.append(plant)
        self.additional_meta_scale_plants = sorted(set(getattr(self, "additional_meta_scale_plants", [])) | set(added))
        return added

    def feature_frame(self, frame):
        from scripts.solar_dataset import features
        return features(frame)

    def predict(self, frame):
        forbidden = set(frame.scope_id) & set(self.excluded)
        if forbidden:
            raise ValueError(f"Excluded source-quality resources: {sorted(forbidden)}")
        known = set().union(*(set(expert.scales) for expert in self.experts.values()))
        unknown = set(frame.scope_id) - known
        if unknown:
            raise ValueError(f"Resources not fitted in this final model: {sorted(unknown)}")
        X = self.feature_frame(frame).reindex(columns=self.feature_names, fill_value=0)
        plants = frame.scope_id.to_numpy()
        P = np.column_stack([expert.predict(X, plants) for expert in self.experts.values()])
        signals = self.stack.signals(P, X, plants)
        values = self.stack.predict(P, X, plants, signals=signals)
        result = frame[["scope_id", "target_start"]].reset_index(drop=True)
        result["prediction_raw"], result["model_version"] = values, self.version
        weights, correction = self.stack.contributions(P, X, plants, signals=signals)
        result["additive_correction_raw"] = correction
        return result, pd.DataFrame(weights, columns=self.stack.names)
