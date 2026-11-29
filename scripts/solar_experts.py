"""Topic-specific solar experts, with the same fit/predict contract as final stacks."""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler


CATALOG = {
    "일사구름_LightGBM": ("lightgbm", "radiation", "native missing; leaf-wise cloud/solar interactions"),
    "예보변화_XGBoost": ("xgboost", "revision", "24h/48h forecast differences and nonlinear boosting"),
    "온습도_CatBoost": ("catboost", "thermal", "native plant category; temperature, humidity, dew point"),
    "태양물리_HistGBR": ("hist", "physics", "learn residual above clear-sky/cloud proxy"),
    "구름레짐_ExtraTrees": ("extra", "cloud", "randomized thresholds for cloud/season regimes"),
    "풍속강수_RandomForest": ("forest", "weather", "bagging of wind/precipitation and solar geometry"),
    "태양주기_Ridge": ("ridge", "physics", "scaled smooth cyclic and physical features; linear baseline"),
    "온도일사_MLP": ("mlp", "thermal", "scaled temperature/solar nonlinear interactions"),
}


def feature_columns(X, topic):
    common = [c for c in X if c.startswith("plant_") or c in {
        "latitude", "longitude", "hour_sin", "hour_cos", "year_day_sin", "year_day_cos",
        "solar_elevation", "solar_azimuth_sin", "solar_azimuth_cos", "clear_ghi"}]
    multi = topic.startswith("multi_")
    if multi:
        topic = topic.removeprefix("multi_")
    tokens = {
        "radiation": ("radiation", "irradiance", "cloud", "temperature", "humidity", "pv_temperature"),
        "revision": ("revision_", "jma1_", "jma2_"),
        "thermal": ("temperature", "humidity", "dew_", "cloud_clear", "radiation", "wind_speed"),
        "physics": ("cloud_clear", "cloud_cover", "temperature", "radiation_clear", "pv_temperature"),
        "cloud": ("cloud", "humidity", "precipitation", "sunshine", "revision_"),
        "weather": ("wind_", "precipitation", "snow", "pressure", "cloud_clear", "temperature", "humidity"),
    }[topic]
    if multi and topic == "revision":
        tokens = ("jma1_", "jma2_", "gfs1_", "gfs2_", "revision_", "nwp_")
    elif multi and topic == "physics":
        tokens = tokens + ("radiation", "irradiance", "nwp_")
    return list(dict.fromkeys(common + [c for c in X if any(t in c for t in tokens)]))


def trial_params(family, trial):
    if family in {"lightgbm", "xgboost", "catboost", "hist"}:
        p = dict(iterations=trial.suggest_int("iterations", 180, 650, step=10),
                 depth=trial.suggest_int("depth", 4, 8),
                 learning_rate=trial.suggest_float("learning_rate", .025, .12, log=True),
                 l2=trial.suggest_float("l2", .5, 15, log=True))
        if family == "lightgbm":
            p["leaves"] = trial.suggest_int("leaves", 20, 72)
        return p
    if family in {"extra", "forest"}:
        return dict(trees=trial.suggest_int("trees", 70, 160, step=10),
                    min_leaf=trial.suggest_int("min_leaf", 5, 45),
                    max_features=trial.suggest_float("max_features", .45, 1.0),
                    depth=trial.suggest_int("depth", 12, 24))
    if family == "ridge":
        return dict(alpha=trial.suggest_float("alpha", .1, 1000, log=True))
    return dict(alpha=trial.suggest_float("alpha", 1e-5, .02, log=True),
                learning_rate=trial.suggest_float("learning_rate", .0003, .003, log=True),
                width=trial.suggest_categorical("width", [32, 64, 96]))


class Expert:
    def __init__(self, name, params, threads=6):
        self.name, self.params, self.threads = name, params, threads
        self.family, self.topic, self.rationale = CATALOG[name]

    def _input(self, X, fitting=False):
        if fitting:
            self.columns = feature_columns(X, self.topic)
            # All-null fields are documented but carry no fitted information.
            self.columns = [c for c in self.columns if X[c].notna().any()]
            if self.family == "catboost":
                self.columns = [c for c in self.columns if not c.startswith("plant_")]
        values = X[self.columns].to_numpy(dtype=np.float32)
        if self.family in {"extra", "forest", "ridge", "mlp"}:
            if fitting:
                self.imputer = SimpleImputer(add_indicator=True, keep_empty_features=True)
                values = self.imputer.fit_transform(values)
            else:
                values = self.imputer.transform(values)
        if self.family in {"ridge", "mlp"}:
            if fitting:
                self.scaler = StandardScaler()
                values = self.scaler.fit_transform(values)
            else:
                values = self.scaler.transform(values)
        if self.family == "catboost":
            values = pd.DataFrame(values, columns=self.columns)
            plants = [c for c in X if c.startswith("plant_")]
            values["plant_category"] = X[plants].idxmax(axis=1).to_numpy()
        return values

    def fit(self, X, y):
        p, f = self.params, self.family
        v = self._input(X, True)
        if f == "lightgbm":
            from lightgbm import LGBMRegressor
            self.model = LGBMRegressor(n_estimators=p["iterations"], max_depth=p["depth"],
                num_leaves=p["leaves"], learning_rate=p["learning_rate"], reg_lambda=p["l2"],
                min_child_samples=40, verbosity=-1, random_state=42, n_jobs=self.threads)
        elif f == "xgboost":
            from xgboost import XGBRegressor
            self.model = XGBRegressor(n_estimators=p["iterations"], max_depth=p["depth"],
                learning_rate=p["learning_rate"], reg_lambda=p["l2"], tree_method="hist",
                subsample=.85, colsample_bytree=.85, random_state=42, n_jobs=self.threads)
        elif f == "catboost":
            from catboost import CatBoostRegressor
            self.model = CatBoostRegressor(iterations=p["iterations"], depth=p["depth"],
                learning_rate=p["learning_rate"], l2_leaf_reg=p["l2"], cat_features=["plant_category"],
                random_seed=42, verbose=False, allow_writing_files=False, thread_count=self.threads)
        elif f == "hist":
            from sklearn.ensemble import HistGradientBoostingRegressor
            self.model = HistGradientBoostingRegressor(max_iter=p["iterations"], max_depth=p["depth"],
                learning_rate=p["learning_rate"], l2_regularization=p["l2"],
                early_stopping=False, random_state=42)
        elif f in {"extra", "forest"}:
            from sklearn.ensemble import ExtraTreesRegressor, RandomForestRegressor
            cls = ExtraTreesRegressor if f == "extra" else RandomForestRegressor
            self.model = cls(n_estimators=p["trees"], min_samples_leaf=p["min_leaf"],
                max_depth=p["depth"], max_features=p["max_features"], n_jobs=self.threads, random_state=42)
        elif f == "ridge":
            from sklearn.linear_model import Ridge
            self.model = Ridge(alpha=p["alpha"])
        else:
            from sklearn.neural_network import MLPRegressor
            self.model = MLPRegressor(hidden_layer_sizes=(p["width"], p["width"] // 2),
                alpha=p["alpha"], learning_rate_init=p["learning_rate"], batch_size=2048,
                max_iter=35, early_stopping=False, random_state=42, tol=1e-4)
        # Training-only response winsorization prevents a handful of extreme source
        # readings from dominating squared losses. Evaluation targets remain untouched.
        self.response_quantile = .9999
        self.response_upper_bound = float(np.quantile(y, self.response_quantile))
        response = np.minimum(np.asarray(y), self.response_upper_bound)
        if f == "hist":
            response = response - self.physical(X)
        self.model.fit(v, response)
        return self

    @staticmethod
    def physical(X):
        return X.jma1_cloud_clear_proxy.fillna(X.clear_ghi).to_numpy() / 1000

    def predict(self, X):
        prediction = self.model.predict(self._input(X))
        if self.family == "hist":
            prediction += self.physical(X)
        return np.maximum(prediction, 0).astype("float32")


class DynamicStack:
    """Weather-conditioned convex mixture; trained on past-only OOF expert errors."""
    def __init__(self, names, temperature=.15, version="Ver1", threads=6):
        self.names, self.temperature, self.version, self.threads = names, temperature, version, threads

    def design(self, predictions, X):
        context = [c for c in X if not c.startswith("plant_") and (
            c in {"hour_sin", "hour_cos", "year_day_sin", "year_day_cos", "solar_elevation",
                  "latitude", "longitude", "clear_ghi"} or
            c.startswith("jma1_") or (self.version == "Ver2" and c.startswith("revision_")))]
        if self.version == "Ver1":
            context = [c for c in context if c in {"hour_sin", "hour_cos", "year_day_sin", "year_day_cos",
                "solar_elevation", "jma1_cloud_cover", "jma1_temperature_2m", "clear_ghi"}]
        v = X[context].reset_index(drop=True).copy()
        for i, name in enumerate(self.names):
            v["expert_" + name] = predictions[:, i]
        v["disagreement"] = predictions.std(axis=1)
        v["ensemble_mean"] = predictions.mean(axis=1)
        return v

    def fit(self, predictions, X, y):
        from lightgbm import LGBMRegressor
        design = self.design(predictions, X)
        self.gates = []
        for i in range(len(self.names)):
            # Predict local absolute error; softmax(-error/T) yields positive weights summing to 1.
            gate = LGBMRegressor(n_estimators=180 if self.version == "Ver1" else 260,
                max_depth=3 if self.version == "Ver1" else 5,
                num_leaves=7 if self.version == "Ver1" else 20, learning_rate=.035,
                min_child_samples=160, reg_lambda=10, n_jobs=self.threads, verbosity=-1, random_state=42)
            gate.fit(design, np.abs(predictions[:, i] - y))
            self.gates.append(gate)
        return self

    def weights(self, predictions, X):
        design = self.design(predictions, X)
        errors = np.column_stack([np.maximum(g.predict(design), 0) for g in self.gates])
        logits = -errors / self.temperature
        logits -= logits.max(axis=1, keepdims=True)
        exp = np.exp(logits)
        return exp / exp.sum(axis=1, keepdims=True)

    def predict(self, predictions, X):
        return (self.weights(predictions, X) * predictions).sum(axis=1)


class FinalSolarModel:
    """The final predictor outputs plant raw-unit generation and dynamic expert weights."""
    def __init__(self, version, experts, stack, scales, feature_names, training_end):
        self.version, self.experts, self.stack, self.scales = version, experts, stack, scales
        self.feature_names, self.training_end = feature_names, training_end

    def predict_features(self, X, plant_ids):
        missing = set(plant_ids) - set(self.scales)
        if missing:
            raise ValueError(f"Untrained plants: {sorted(missing)}")
        X = X.reindex(columns=self.feature_names, fill_value=0)
        predictions = np.column_stack([e.predict(X) for e in self.experts.values()])
        weights = self.stack.weights(predictions, X)
        values = (weights * predictions).sum(axis=1)
        values = np.where(X.solar_elevation < -6, 0, values)
        scale = np.asarray([self.scales[p] for p in plant_ids])
        return values * scale, weights

    def predict(self, frame):
        from scripts.solar_dataset import features
        values, weights = self.predict_features(features(frame), frame.scope_id.tolist())
        result = frame[["scope_id", "target_start"]].copy()
        result["prediction_raw"] = values
        result["model_version"] = self.version
        return result, pd.DataFrame(weights, columns=self.stack.names)
