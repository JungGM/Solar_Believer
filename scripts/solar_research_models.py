"""Ver4 experts: equal-plant losses, physical responses and forecast diversity.

No measured generation is required at inference. Every calibration and
normalization below is fitted separately inside each chronological fold.
"""
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from scripts.solar_experts import feature_columns
from scripts.solar_multinwp_models import MULTI_SPECS, MultiHistoryModel, MultiStack


def new_spec(name, algorithm="lightgbm", **options):
    return dict(name=name, family=algorithm, topic="multi_revision", nwp_mode="jma_gfs",
                expert_kind="research", loss="regression_l1", **options)


RESEARCH_SPECS = [dict(s) for s in MULTI_SPECS] + [
    new_spec("개별청천응답_LightGBM", local=True, response="clear_ratio"),
    new_spec("개별예보교호항_LightGBM", local=True),
    new_spec("개별과소경향_Q40_LightGBM", local=True, quantile=.40),
    new_spec("개별과대경향_Q60_LightGBM", local=True, quantile=.60),
    new_spec("개별평균응답_LightGBM", local=True, objective="regression"),
    new_spec("공통청천응답_LightGBM", response="clear_ratio", shared=True),
    new_spec("공통예보교호항_LightGBM", shared=True),
    new_spec("기상과소경향_Q35_LightGBM", quantile=.35),
    new_spec("기상과대경향_Q65_LightGBM", quantile=.65),
    new_spec("일사효율응답_LightGBM", response="radiation_ratio"),
    new_spec("양기상로그응답_XGBoost", "xgboost", response="log"),
    new_spec("양기상범주반응_CatBoost", "catboost"),
    new_spec("GFS단독교호항_LightGBM", weather="gfs"),
    new_spec("JMA단독교호항_LightGBM", weather="jma"),
    new_spec("48시간예보전문_LightGBM", weather="lead2"),
    new_spec("양기상배깅_RandomForest", "forest"),
]


def engineered_weather(X):
    """Row-local inputs; predictions must be independent of request batch size."""
    # Only append new columns; share the immutable original blocks to bound RAM.
    out = X.copy(deep=False)
    clear = out.clear_ghi.clip(lower=30)
    for lead in (1, 2):
        p = f"gfs{lead}_"
        ghi = out[p+"shortwave_radiation"]
        temperature = out[p+"temperature_2m"]
        out[f"state_{p}thermal_efficiency"] = 1-.004*(temperature+.03*ghi-25)
        out[f"state_{p}thermal_radiation"] = ghi*out[f"state_{p}thermal_efficiency"]/1000
        out[f"state_{p}clearness_squared"] = (ghi/clear).clip(0,3)**2
        out[f"state_{p}radiation_elevation"] = ghi*np.sin(np.radians(out.solar_elevation))/1000
        out[f"state_{p}diffuse_cloud"] = out[p+"diffuse_radiation"]*out[p+"cloud_cover"]/100000
        out[f"state_{p}wind_cooling"] = ghi*out[p+"wind_speed_10m"]/10000
        for model in ("jma", "gfs"):
            cloud = out[f"{model}{lead}_cloud_cover"]/100
            out[f"state_{model}{lead}_cloud_squared"] = cloud**2
            out[f"state_{model}{lead}_cloud_elevation"] = cloud*np.sin(np.radians(out.solar_elevation))
    out["state_model_cloud_disagreement"] = abs(out.jma1_cloud_cover-out.gfs1_cloud_cover)/100
    out["state_forecast_radiation_disagreement"] = abs(out.gfs1_shortwave_radiation-out.gfs2_shortwave_radiation)/clear
    return out


class ResearchExpert:
    def __init__(self, spec, params, threads=6):
        self.spec, self.params, self.threads = spec, params, threads

    def _input(self, X, fitting=False):
        if "state_model_cloud_disagreement" not in X:
            X = engineered_weather(X)
        if fitting:
            columns = feature_columns(X,"multi_revision")+[c for c in X if c.startswith("state_")]
            # Absolute year extrapolation is unsuitable for a stationary weather response.
            self.columns = [c for c in dict.fromkeys(columns) if c != "year" and X[c].notna().any()]
            if self.spec.get("shared") or self.spec["family"] == "catboost":
                self.columns = [c for c in self.columns if not c.startswith("plant_")]
            mode = self.spec.get("weather")
            if mode in {"gfs","jma"}:
                other = "jma" if mode == "gfs" else "gfs"
                self.columns = [c for c in self.columns if other not in c and
                    not c.startswith(("nwp_","revision_","state_model_","state_forecast_"))]
            if mode == "lead2":
                self.columns = [c for c in self.columns if not any(t in c for t in ("jma1_","gfs1_","nwp_","revision_","disagreement"))]
            if self.spec.get("local"):
                self.columns = [c for c in self.columns if X[c].nunique(dropna=False)>1]
            if not self.columns:
                self.columns = ["clear_ghi"]
        out = X[self.columns].copy()
        if self.spec["family"] == "catboost" and not self.spec.get("local"):
            plant_cols = [c for c in X if c.startswith("plant_")]
            out["plant_category"] = X[plant_cols].idxmax(axis=1).astype(str).to_numpy()
        if self.spec["family"] == "forest":
            from sklearn.impute import SimpleImputer
            if fitting:
                self.imputer = SimpleImputer(add_indicator=True,keep_empty_features=True)
                return self.imputer.fit_transform(out)
            return self.imputer.transform(out)
        # Plant identifiers contain ':' in production. LightGBM rejects these
        # as feature names; preserve source names in self.columns and transmit
        # the identical ordered numeric matrix to native tree implementations.
        return out if self.spec["family"] == "catboost" else out.to_numpy(dtype=np.float32)

    def factor(self, X):
        response = self.spec.get("response")
        if response == "clear_ratio":
            return np.maximum(X.clear_ghi.to_numpy()/1000,.08)
        if response == "radiation_ratio":
            radiation = X.gfs1_shortwave_radiation.fillna(X.gfs2_shortwave_radiation)
            radiation = radiation.fillna(X.jma1_cloud_clear_proxy).fillna(X.clear_ghi)
            return np.maximum(radiation.to_numpy()/1000,.10)
        return np.ones(len(X))

    def fit(self, X, raw_y, plant_ids, times):
        plants, raw_y = np.asarray(plant_ids), np.asarray(raw_y,dtype=float)
        dates = pd.DatetimeIndex(pd.to_datetime(times,utc=True))
        data = pd.DataFrame(dict(plant=plants,y=raw_y))
        positive = data[data.y>0].groupby("plant").y.quantile(.99)
        self.scales = {p:float(positive.get(p,1.)) for p in set(plants)}
        self.zero_only_plants = set(data.groupby("plant").y.sum().loc[lambda v:v<=0].index)
        scale = np.array([self.scales[p] for p in plants])
        y = raw_y/scale
        recency = np.exp2(-(dates.max()-dates).total_seconds().to_numpy()/86400/self.params["half_life"])
        totals = pd.Series(recency*y).groupby(plants).sum().to_dict()
        weights = np.array([r/totals[p] if totals[p]>0 else 0 for p,r in zip(plants,recency)],dtype=float)
        factor = self.factor(X)
        target = y/factor
        # For MAE, factor*abs(target-prediction) is exactly original-unit MAE.
        weights *= factor
        if self.spec.get("response") == "log":
            target = np.log1p(y)
            weights *= (1+y)  # derivative compensation; an approximation, explicitly recorded.
        weights /= max(weights.mean(),1e-12)
        v = self._input(X,True)
        p = self.params
        if self.spec["family"] == "lightgbm":
            from lightgbm import LGBMRegressor
            objective = "quantile" if "quantile" in self.spec else self.spec.get("objective","regression_l1")
            self.model = LGBMRegressor(objective=objective, alpha=self.spec.get("quantile",.9),
                n_estimators=p["iterations"],learning_rate=p["learning_rate"],max_depth=p["depth"],
                num_leaves=p["leaves"],min_child_samples=p["min_leaf"],reg_lambda=p["l2"],
                colsample_bytree=p["feature_fraction"],verbosity=-1,random_state=20261130,n_jobs=self.threads)
        elif self.spec["family"] == "xgboost":
            from xgboost import XGBRegressor
            self.model = XGBRegressor(objective="reg:absoluteerror",n_estimators=p["iterations"],
                learning_rate=p["learning_rate"],max_depth=p["depth"],reg_lambda=p["l2"],
                subsample=.85,colsample_bytree=.85,tree_method="hist",n_jobs=self.threads,random_state=20261130)
        elif self.spec["family"] == "catboost":
            from catboost import CatBoostRegressor
            self.model = CatBoostRegressor(loss_function="MAE",iterations=p["iterations"],
                depth=p["depth"],learning_rate=p["learning_rate"],l2_leaf_reg=p["l2"],
                cat_features=["plant_category"],verbose=False,allow_writing_files=False,
                thread_count=self.threads,random_seed=20261130)
        else:
            from sklearn.ensemble import RandomForestRegressor
            self.model = RandomForestRegressor(n_estimators=p["trees"],max_depth=p["depth"],
                min_samples_leaf=p["min_leaf"],max_features=.65,n_jobs=self.threads,random_state=20261130)
        self.model.fit(v,target,sample_weight=weights if weights.sum()>0 else np.ones(len(weights)))
        self.training_rows = len(raw_y)
        self.training_start,self.training_end = dates.min(),dates.max()
        return self

    def predict(self, X, plants):
        plants = np.asarray(plants)
        value = self.model.predict(self._input(X))
        if self.spec.get("response") == "log":
            value = np.expm1(np.clip(value,-20,10))
        value = np.maximum(value,0)*self.factor(X)*np.array([self.scales.get(p,0) for p in plants])
        value[np.isin(plants,list(self.zero_only_plants))] = 0
        return np.where(X.solar_elevation.to_numpy() < -6,0,value).astype("float32")


class LocalResearchExpert:
    def __init__(self,spec,params,threads=6):
        self.spec,self.params,self.threads = spec,params,threads

    def fit(self,X,raw_y,plant_ids,times):
        X = engineered_weather(X)
        plants,y = np.asarray(plant_ids),np.asarray(raw_y)
        dates = pd.Series(pd.to_datetime(times,utc=True)).reset_index(drop=True)
        def one(plant):
            idx = np.flatnonzero(plants==plant)
            return plant,ResearchExpert(self.spec,self.params,1).fit(X.iloc[idx],y[idx],plants[idx],dates.iloc[idx])
        with ThreadPoolExecutor(max_workers=self.threads) as pool:
            self.models = dict(pool.map(one,sorted(set(plants))))
        self.scales = {p:m.scales[p] for p,m in self.models.items()}
        self.training_rows,self.training_start,self.training_end = len(y),dates.min(),dates.max()
        return self

    def predict(self,X,plants):
        X = engineered_weather(X)
        plants = np.asarray(plants)
        result = np.zeros(len(plants),dtype="float32")
        for p in set(plants):
            idx = np.flatnonzero(plants==p)
            if p in self.models:
                result[idx] = self.models[p].predict(X.iloc[idx],plants[idx])
        return result


class ResearchStack(MultiStack):
    """Use stationary calendar and weather context in dynamic signed-error gates."""
    def design(self,P,X):
        out = super().design(P,X)
        names = list(out.attrs["source_features"])
        keep = [i for i,c in enumerate(names) if c != "year"]
        out = out.iloc[:,keep].copy()
        out.columns = [f"feature_{i}" for i in range(len(keep))]
        out.attrs["source_features"] = [names[i] for i in keep]
        return out


class ResearchHistoryModel(MultiHistoryModel):
    pass
