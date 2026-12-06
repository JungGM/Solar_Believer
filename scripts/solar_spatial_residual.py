"""Past-only spatial error sharing and topic-specific forecast corrections.

The target is an OOF residual, never an in-sample base-model residual. All
normalizers, regional memberships and regressors are fitted on supplied past
rows. No target generation is required by predict().
"""
import numpy as np
import pandas as pd


def spatial_error_groups(frame, residual, max_km=100., minimum_correlation=.4, minimum_days=30,day_timezone="UTC"):
    """Complete-link groups: EVERY pair must be near and have similar past errors."""
    sites = frame.groupby("scope_id")[["latitude", "longitude"]].first().sort_index()
    lat, lon = np.radians(sites.to_numpy()).T
    h = np.sin((lat[:, None]-lat)/2)**2
    h += np.cos(lat[:, None])*np.cos(lat)*np.sin((lon[:, None]-lon)/2)**2
    distance = 12742*np.arcsin(np.sqrt(np.clip(h, 0, 1)))
    daily = pd.DataFrame(dict(plant=frame.scope_id.to_numpy(),
        day=pd.to_datetime(frame.target_start, utc=True).dt.tz_convert(day_timezone).dt.floor("D").to_numpy(), residual=residual))
    # Hourly normalized errors are reduced to daily mean signed error. Missing
    # days stay absent; no artificial zero correlation from zero filling.
    pivot = daily.groupby(["day", "plant"]).residual.mean().unstack("plant").reindex(columns=sites.index)
    correlation = pivot.corr(min_periods=minimum_days).to_numpy()
    paired = pivot.notna().astype(int).T.dot(pivot.notna().astype(int)).to_numpy()
    compatible = (distance <= max_km) & (correlation >= minimum_correlation) & (paired >= minimum_days)
    if minimum_correlation < -1:
        compatible = distance <= max_km  # Predeclared geography-only ablation.
    clusters = []
    for i in range(len(sites)):
        choices = [group for group in clusters if compatible[i, group].all()]
        if choices:
            min(choices, key=lambda group: distance[i, group].mean()).append(i)
        else:
            clusters.append([i])
    mapping = {str(sites.index[i]): group for group, members in enumerate(clusters) for i in members}
    audit = []
    for group, members in enumerate(clusters):
        pairs = [(a, b) for j, a in enumerate(members) for b in members[j+1:]]
        audit.append(dict(group=group, members=[str(sites.index[i]) for i in members],day_timezone=day_timezone,
            maximum_pair_distance_km=max((float(distance[a, b]) for a, b in pairs), default=0.),
            minimum_pair_correlation=min((float(correlation[a, b]) for a, b in pairs
                if np.isfinite(correlation[a, b])), default=None),
            minimum_common_days=min((int(paired[a, b]) for a, b in pairs), default=0)))
    return mapping, audit


def topic_features(X, P, scales, topic):
    """Prediction-only row-local engineering; input NaNs are retained."""
    names = [c for c in X if not c.startswith("plant_") and c != "year"]
    out = X[names].copy()
    for j in range(P.shape[1]):
        out[f"expert_{j}_normalized"] = P[:, j]/scales
    out["expert_spread"] = np.std(P/scales[:, None], axis=1)
    out["expert_mean"] = np.mean(P/scales[:, None], axis=1)
    clear = out.clear_ghi.clip(lower=30)
    for lead in (1, 2):
        prefix = f"gfs{lead}_"
        ghi = out[prefix+"shortwave_radiation"]
        out[f"eng_clearness{lead}"] = (ghi/clear).clip(0, 3)
        out[f"eng_diffuse_fraction{lead}"] = out[prefix+"diffuse_radiation"]/ghi.clip(lower=20)
        out[f"eng_direct_fraction{lead}"] = out[prefix+"direct_radiation"]/ghi.clip(lower=20)
        cell = out[prefix+"temperature_2m"]+.03*ghi-.15*out[prefix+"wind_speed_10m"]
        out[f"eng_thermal_output{lead}"] = ghi*(1-.004*(cell-25))/1000
        out[f"eng_snow_sun{lead}"] = out[prefix+"snow_depth"]*clear/1000
        for model in ("jma", "gfs"):
            cloud = out[f"{model}{lead}_cloud_cover"]/100
            out[f"eng_{model}{lead}_cloud_attenuation"] = clear*(1-.75*cloud**3.4)/1000
    out["eng_clearness_spread"] = out.eng_clearness1-out.eng_clearness2
    out["eng_cloud_model_spread"] = (out.gfs1_cloud_cover-out.jma1_cloud_cover)/100
    for prefix in ("state_history_lag96_shape", "state_history_same_hour_median_shape",
                   "state_history_recent_scale_ratio", "state_history_zero_fraction7"):
        if prefix in out:
            out[f"eng_history_clearness_{prefix}"] = out[prefix]*out.eng_clearness1
    if topic != "all":
        keep = [c for c in out if c.startswith("expert_") or c in
            {"latitude", "longitude", "hour_sin", "hour_cos", "year_day_sin", "year_day_cos",
             "solar_elevation", "clear_ghi"}]
        terms = {"radiation": ("radiation", "clearness", "diffuse", "direct", "clear_", "cloud"),
                 "thermal": ("temperature", "thermal", "wind", "snow", "humidity"),
                 "history": ("history", "clearness", "cloud", "coverage"),
                 "disagreement": ("revision", "nwp_", "spread", "trend", "cloud")}[topic]
        keep += [c for c in out if any(term in c for term in terms)]
        out = out[list(dict.fromkeys(keep))]
    return out.replace([np.inf, -np.inf], np.nan).astype("float32")


class SpatialResidualExpert:
    """Normalized OOF-error regressor with global/local/coherent-region sharing."""
    def __init__(self, spec):
        self.spec = dict(spec)

    def fit(self, X, P, frame):
        from lightgbm import LGBMRegressor
        from sklearn.base import clone
        from scripts.solar_macro_models import plant_balanced_indices
        plants = frame.scope_id.to_numpy()
        y = frame.generation_raw.to_numpy(dtype=float)
        self.scales = frame.loc[frame.generation_raw > 0].groupby("scope_id").generation_raw.quantile(.99).to_dict()
        self.zero_only = set(frame.groupby("scope_id").generation_raw.sum().loc[lambda s: s <= 0].index)
        scale = np.array([self.scales.get(p, 1.) for p in plants])
        residual = (y-P.mean(axis=1))/scale
        v = topic_features(X, P, scale, self.spec.get("topic", "all"))
        if self.spec["sharing"] == "global":
            for p in sorted(set(plants)):
                v[f"plant_{p}"] = (plants == p).astype("float32")
        self.columns = [c for c in v if v[c].notna().any()]
        v = v[self.columns].to_numpy(dtype=np.float32)
        train = np.flatnonzero(X.solar_elevation.to_numpy() >= -6)
        chosen = plant_balanced_indices(train, plants, self.spec.get("maximum_rows", 220000))
        means = pd.Series(y/scale).groupby(plants).mean().to_dict()
        counts = pd.Series(plants[chosen]).value_counts().to_dict()
        weights = np.array([1/max(counts[p]*means[p], 1e-8) if means[p] > 0 else 0 for p in plants[chosen]])
        weights /= max(weights.mean(), 1e-12)
        family = self.spec.get("family", "lightgbm")
        self.imputer = None
        if family == "catboost":
            from catboost import CatBoostRegressor
            # Numeric NaNs are supported by CatBoost as well as LightGBM.
            model = CatBoostRegressor(loss_function="MAE", iterations=350, depth=self.spec.get("depth", 5),
                learning_rate=.04, l2_leaf_reg=10., thread_count=4, verbose=False,
                allow_writing_files=False, random_seed=20261203)
        elif family == "xgboost":
            from xgboost import XGBRegressor
            model = XGBRegressor(objective="reg:absoluteerror", n_estimators=350, max_depth=4,
                learning_rate=.04, reg_lambda=10., subsample=.85, colsample_bytree=.85,
                tree_method="hist", n_jobs=4, random_state=20261203)
        elif family in {"extra", "ridge", "mlp"}:
            from sklearn.impute import SimpleImputer
            self.imputer = SimpleImputer(add_indicator=True, keep_empty_features=True)
            v = self.imputer.fit_transform(v[chosen])
            # Fit transform must use only training rows; v now contains chosen rows.
            if family == "extra":
                from sklearn.ensemble import ExtraTreesRegressor
                model = ExtraTreesRegressor(n_estimators=80, max_depth=16, min_samples_leaf=40,
                    max_features=.7, n_jobs=4, random_state=20261203)
            else:
                from sklearn.pipeline import make_pipeline
                from sklearn.preprocessing import StandardScaler
                if family == "ridge":
                    from sklearn.linear_model import Ridge
                    estimator = Ridge(alpha=100.)
                else:
                    from sklearn.neural_network import MLPRegressor
                    estimator = MLPRegressor(hidden_layer_sizes=(64, 32), max_iter=70,
                        batch_size=2048, alpha=.01, early_stopping=False, random_state=20261203)
                model = make_pipeline(StandardScaler(), estimator)
        else:
            model = LGBMRegressor(objective="regression_l1", n_estimators=self.spec.get("iterations", 350),
                num_leaves=self.spec.get("leaves", 15), max_depth=-1, learning_rate=.035,
                min_child_samples=self.spec.get("min_leaf", 100), reg_lambda=10.,
                colsample_bytree=.85, verbosity=-1, n_jobs=4, random_state=20261203)
        chosen_v = v if self.imputer is not None else v[chosen]
        if family in {"ridge", "mlp"}:
            model.fit(chosen_v, residual[chosen], **{f"{model.steps[-1][0]}__sample_weight": weights})
        else:
            model.fit(chosen_v, residual[chosen], sample_weight=weights)
        self.global_model = model
        self.groups, self.group_audit, self.children = {}, [], {}
        sharing = self.spec["sharing"]
        if sharing == "region":
            self.groups, self.group_audit = spatial_error_groups(frame, residual,
                self.spec.get("max_km", 100.), self.spec.get("correlation", .4),
                day_timezone=self.spec.get("day_timezone","UTC"))
        elif sharing == "local":
            self.groups = {p: i for i, p in enumerate(sorted(set(plants)))}
        if sharing != "global":
            group_ids = np.array([self.groups[p] for p in plants])
            for group in sorted(set(group_ids)):
                rows = train[group_ids[train] == group]
                if len(rows) < 300:
                    continue
                # Singletons use the global fallback in the region-sharing ablation.
                if sharing == "region" and len(set(plants[rows])) < 2:
                    continue
                own = plant_balanced_indices(rows, plants, 100000)
                own_count = pd.Series(plants[own]).value_counts().to_dict()
                w = np.array([1/max(own_count[p]*means[p], 1e-8) if means[p] > 0 else 0 for p in plants[own]])
                if not w.sum():
                    continue
                child = clone(model)
                child.fit(v[own], residual[own], sample_weight=w/max(w.mean(), 1e-12))
                self.children[int(group)] = (child, len(rows))
        self.training_rows = len(frame)
        self.training_start, self.training_end = str(frame.target_start.min()), str(frame.target_start.max())
        self.fitted_rows_global = len(chosen)
        return self

    def predict(self, X, P, plants):
        plants = np.asarray(plants)
        scale = np.array([self.scales.get(p, 0.) for p in plants])
        v = topic_features(X, P, np.where(scale > 0, scale, 1.), self.spec.get("topic", "all"))
        for column in self.columns:
            if column.startswith("plant_"):
                v[column] = (plants == column[6:]).astype("float32")
        v = v.reindex(columns=self.columns).to_numpy(dtype=np.float32)
        if self.imputer is not None:
            v = self.imputer.transform(v)
        delta = self.global_model.predict(v)
        groups = np.array([self.groups.get(p, -1) for p in plants])
        for group, (child, count) in self.children.items():
            rows = np.flatnonzero(groups == group)
            if len(rows):
                amount = count/(count+self.spec.get("shrink", 2000.))
                delta[rows] = amount*child.predict(v[rows])+(1-amount)*delta[rows]
        delta[X.solar_elevation.to_numpy() < -6] = 0
        delta[np.isin(plants, list(self.zero_only))] = 0
        return delta*scale


class ResidualForecastModel:
    """Self-contained final base experts + a separately fitted OOF correction."""
    uses_generation_history = True
    minimum_generation_lag_hours = 96

    def __init__(self, base, correction, strength, version):
        self.base, self.correction, self.strength, self.version = base, correction, strength, version

    def predict(self, frame, history=None):
        from scripts.solar_history_models import load_recorded_history, add_history
        from scripts.solar_multinwp_data import multi_features
        if history is None:
            history = load_recorded_history(frame)
        if history.empty:
            raise ValueError("Past generation required; missing history is not a zero observation")
        if set(frame.scope_id) & set(self.base.excluded):
            raise ValueError("Excluded source-quality plant")
        known = set().union(*(set(e.scales) for e in self.base.experts.values()))
        if set(frame.scope_id)-known:
            raise ValueError("Plant not fitted in base experts")
        X = add_history(frame, multi_features(frame), history).reindex(columns=self.base.feature_names)
        plants = frame.scope_id.to_numpy()
        P = np.column_stack([e.predict(X, plants) for e in self.base.experts.values()])
        delta = self.correction.predict(X, P, plants)*self.strength
        base = P.mean(axis=1)
        predicted = np.maximum(base+delta, 0.)
        predicted[X.solar_elevation.to_numpy() < -6] = 0.
        result = frame[["scope_id", "target_start"]].reset_index(drop=True)
        result["prediction_raw"], result["model_version"] = predicted, self.version
        result["additive_correction_raw"] = predicted-base
        weights = pd.DataFrame(np.full(P.shape, 1/P.shape[1]), columns=self.base.stack.names)
        return result, weights
