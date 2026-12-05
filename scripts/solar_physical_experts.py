"""New DIRECT solar forecasters. No predictions from old models are inputs."""
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from scripts.solar_spatial_residual import topic_features


def physical_features(X, scales, topic="all"):
    # Reuse row-local physics formulas, deliberately discard every old-expert
    # feature. A zero dummy never enters the fitted matrix.
    out = topic_features(X, np.zeros((len(X), 1)), np.ones(len(X)), topic)
    out = out.drop(columns=[c for c in out if c.startswith("expert_")])
    if "history_raw_p99" in out:
        out["history_scale_relative"] = out.history_raw_p99/np.where(scales > 0, scales, np.nan)
        out = out.drop(columns="history_raw_p99")
    out["eng_sun_height_squared"] = np.maximum(np.sin(np.radians(X.solar_elevation)), 0)**2
    out["eng_cloud_layers_interaction"] = X.jma1_cloud_cover_low*X.jma1_cloud_cover_high/10000
    out["eng_saturated_air"] = (X.gfs1_relative_humidity_2m/100)**3
    out["eng_precipitation_cloud"] = X.gfs1_precipitation*X.gfs1_cloud_cover/100
    return out.replace([np.inf, -np.inf], np.nan)


class PhysicalDirectExpert:
    def __init__(self, spec, threads=4, maximum_rows=250000):
        self.spec, self.threads, self.maximum_rows = dict(spec), threads, maximum_rows

    def factor(self, X):
        if self.spec.get("response") == "clear_ratio":
            return np.maximum(X.clear_ghi.to_numpy()/1000, .08)
        return np.ones(len(X))

    def matrix(self, X, plants, fitting=False):
        scales = np.array([self.scales.get(p, 1.) for p in plants])
        out = physical_features(X, scales, self.spec.get("topic", "all"))
        if self.spec.get("family", "lightgbm") == "catboost":
            if fitting:
                self.columns = [c for c in out if out[c].notna().any()]
            values = out.reindex(columns=self.columns).copy()
            values.columns = [f"feature_{i}" for i in range(len(self.columns))]
            values["plant"] = np.asarray(plants, dtype=str)
            return values
        if fitting:
            self.fitted_plants = sorted(set(plants))
        for p in self.fitted_plants:
            out[f"plant_{p}"] = (plants == p).astype("float32")
        if fitting:
            self.columns = [c for c in out if out[c].notna().any() and out[c].nunique(dropna=False) > 1]
            if not self.columns:
                self.columns = ["clear_ghi"]
        return out.reindex(columns=self.columns).to_numpy(dtype=np.float32)

    def fit(self, X, y, plants, times):
        from scripts.solar_macro_models import plant_balanced_indices
        plants, y = np.asarray(plants), np.asarray(y, dtype=float)
        dates = pd.DatetimeIndex(pd.to_datetime(times, utc=True))
        labels = pd.DataFrame(dict(p=plants, y=y))
        self.scales = labels.loc[labels.y > 0].groupby("p").y.quantile(.99).to_dict()
        self.scales = {p: self.scales.get(p, 1.) for p in set(plants)}
        self.zero_only = set(labels.groupby("p").y.sum().loc[lambda v: v <= 0].index)
        scales = np.array([self.scales[p] for p in plants])
        factor = self.factor(X)
        target = y/scales/factor
        rows = plant_balanced_indices(np.arange(len(y)), plants, self.maximum_rows)
        age = (dates.max()-dates).total_seconds().to_numpy()/86400
        recency = np.exp2(-age/self.spec.get("half_life", 365))
        # Sampling probability differs by plant. Recompute sample plant energy
        # normalizers so the sampled objective remains equal-plant WAPE.
        totals = pd.Series((recency*y/scales)[rows]).groupby(plants[rows]).sum().to_dict()
        weight = np.array([recency[i]*factor[i]/totals[plants[i]] if totals[plants[i]] > 0 else 0. for i in rows])
        from scripts.solar_loss_reliability import plant_loss_reliability
        self.loss_reliability=plant_loss_reliability(plants,y,times)
        weight*=np.array([self.loss_reliability[p] for p in plants[rows]])
        weight /= max(weight.mean(), 1e-12)
        v = self.matrix(X.iloc[rows], plants[rows], True)
        family = self.spec.get("family", "lightgbm")
        if family == "catboost":
            from catboost import CatBoostRegressor
            self.model = CatBoostRegressor(loss_function="MAE", iterations=600, depth=6,
                learning_rate=.045, l2_leaf_reg=10., cat_features=["plant"], verbose=False,
                thread_count=self.threads, allow_writing_files=False, random_seed=20261203)
        elif family == "xgboost":
            from xgboost import XGBRegressor
            self.model = XGBRegressor(objective="reg:absoluteerror", n_estimators=650, max_depth=6,
                learning_rate=.04, reg_lambda=10., tree_method="hist", subsample=.85,
                colsample_bytree=.85, n_jobs=self.threads, random_state=20261203)
        else:
            from lightgbm import LGBMRegressor
            objective = "quantile" if "quantile" in self.spec else "regression_l1"
            self.model = LGBMRegressor(objective=objective, alpha=self.spec.get("quantile", .5),
                n_estimators=self.spec.get("iterations", 600), learning_rate=self.spec.get("learning_rate", .04),
                num_leaves=self.spec.get("leaves", 31), min_child_samples=self.spec.get("min_leaf", 50),
                reg_lambda=self.spec.get("reg_lambda", 10.), colsample_bytree=self.spec.get("feature_fraction", .9), verbosity=-1,
                n_jobs=self.threads, random_state=20261203)
        if not weight.sum():
            weight = np.ones(len(rows))  # Zero-only site: learn its actual zeros.
        self.model.fit(v, target[rows], sample_weight=weight)
        self.training_rows, self.fitted_rows = len(y), len(rows)
        self.training_start, self.training_end = str(dates.min()), str(dates.max())
        return self

    def predict(self, X, plants):
        plants = np.asarray(plants)
        values = self.model.predict(self.matrix(X, plants))
        scale = np.array([self.scales.get(p, 0.) for p in plants])
        values = np.maximum(values*self.factor(X)*scale, 0.)
        values[X.solar_elevation.to_numpy() < -6] = 0.
        values[np.isin(plants, list(self.zero_only))] = 0.
        return values.astype("float32")


class LocalPhysicalDirectExpert:
    def __init__(self, spec, threads=4, maximum_rows=0):
        self.spec, self.threads, self.maximum_rows = dict(spec), threads, maximum_rows

    def fit(self, X, y, plants, times):
        plants, y = np.asarray(plants), np.asarray(y)
        dates = pd.Series(pd.to_datetime(times, utc=True)).reset_index(drop=True)
        def fit_one(p):
            rows = np.flatnonzero(plants == p)
            model = PhysicalDirectExpert(self.spec, 1, self.maximum_rows)
            return p, model.fit(X.iloc[rows], y[rows], plants[rows], dates.iloc[rows])
        with ThreadPoolExecutor(max_workers=self.threads) as pool:
            self.models = dict(pool.map(fit_one, sorted(set(plants))))
        self.scales = {p: m.scales[p] for p, m in self.models.items()}
        self.training_rows, self.fitted_rows = len(y), sum(m.fitted_rows for m in self.models.values())
        self.training_start, self.training_end = str(dates.min()), str(dates.max())
        return self

    def predict(self, X, plants):
        plants = np.asarray(plants)
        prediction = np.zeros(len(X), dtype="float32")
        for p in set(plants):
            rows = np.flatnonzero(plants == p)
            if p in self.models:
                prediction[rows] = self.models[p].predict(X.iloc[rows], plants[rows])
        return prediction
