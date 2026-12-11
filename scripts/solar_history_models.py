"""Ver5: past-output state at a conservative 96h lag plus JMA/GFS weather.

Historical benchmarks assume release within 24h of interval end. Live loading
uses recorded collected_at <= earliest forecast origin (target start - 48h).
Neither mode uses the current target's measured production as an input.
"""
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from scripts.solar_research_models import RESEARCH_SPECS,ResearchExpert,ResearchStack,new_spec,engineered_weather
from scripts.solar_multinwp_data import multi_features
from scripts.solar_macro_models import FullHistoryModel


LAG_HOURS = 96
HISTORY_SPECS = [dict(s) for s in RESEARCH_SPECS] + [
    {**new_spec("과거발전상태_공유_LightGBM",shared=True),"history_features":True},
    {**new_spec("과거발전상태_개별_LightGBM",local=True),"history_features":True},
    {**new_spec("청천발전이력_개별_LightGBM",local=True,response="clear_ratio"),"history_features":True},
    {**new_spec("가동이력_Q40_개별_LightGBM",local=True,quantile=.4),"history_features":True},
    {**new_spec("가동이력_Q60_개별_LightGBM",local=True,quantile=.6),"history_features":True},
    {**new_spec("예보발전이력_XGBoost","xgboost"),"history_features":True},
    {**new_spec("예보발전이력_CatBoost","catboost"),"history_features":True},
    {**new_spec("규모변화이력_LightGBM"),"history_features":True},
]


def history_features(frame,history):
    """Row-time causal and batch-independent. Missing readings remain missing.

Recorded availability mode conservatively excludes observations delivered more
than 48h after their start. Every retained record is therefore known by any
target origin at target-48h when its observation is at least 96h old.
"""
    required = ["scope_id","target_start","generation_raw"]
    h = history[required+(["available_at"] if "available_at" in history else [])].copy()
    h.target_start = pd.to_datetime(h.target_start,utc=True)
    if h.duplicated(["scope_id","target_start"]).any():
        raise ValueError("Duplicate historical generation keys")
    valid = np.isfinite(h.generation_raw)&(h.generation_raw>=0)
    if "available_at" in h:
        available = pd.to_datetime(h.available_at,utc=True)
        valid &= available.notna()&(available<=h.target_start+pd.Timedelta(hours=48))&(available>=h.target_start+pd.Timedelta(hours=1))
    h = h.loc[valid]
    columns = ["raw_p99","recent_scale_ratio","mean3_shape","mean7_shape","mean30_shape",
        "recent_mean_ratio","zero_fraction7","coverage7","coverage30","last_observation_age_days",
        "lag96_shape","lag120_shape","lag168_shape","lag240_shape","same_hour_median_shape"]
    out = pd.DataFrame(np.nan,index=frame.index,columns=["state_history_"+c for c in columns],dtype="float32")
    groups = {p:g for p,g in h.groupby("scope_id",sort=False)}
    targets = pd.to_datetime(frame.target_start,utc=True)
    for plant,positions in frame.groupby("scope_id",sort=False).indices.items():
        if plant not in groups:
            continue
        own = groups[plant].sort_values("target_start")
        target = pd.DatetimeIndex(targets.iloc[positions])
        first = min(own.target_start.min(),target.min()-pd.Timedelta(hours=24*35+LAG_HOURS))
        last = max(own.target_start.max(),target.max())
        index = pd.date_range(first,last,freq="h",tz="UTC")
        y = own.set_index("target_start").generation_raw.reindex(index)
        shifted = y.shift(LAG_HOURS)
        q99 = shifted.rolling(24*30,min_periods=24).quantile(.99)
        q7 = shifted.rolling(24*7,min_periods=12).quantile(.99)
        denominator = q99.where(q99>0)
        mean3 = shifted.rolling(24*3,min_periods=12).mean()
        mean7 = shifted.rolling(24*7,min_periods=12).mean()
        mean30 = shifted.rolling(24*30,min_periods=24).mean()
        past_stamp = pd.Series(index,index=index).where(y.notna()).ffill().shift(LAG_HOURS)
        data = dict(raw_p99=q99,recent_scale_ratio=q7/denominator,
            mean3_shape=mean3/denominator,mean7_shape=mean7/denominator,mean30_shape=mean30/denominator,
            recent_mean_ratio=mean3/mean30.where(mean30>0),
            zero_fraction7=shifted.eq(0).where(shifted.notna()).rolling(24*7,min_periods=12).mean(),
            coverage7=shifted.notna().rolling(24*7,min_periods=1).mean(),
            coverage30=shifted.notna().rolling(24*30,min_periods=1).mean(),
            last_observation_age_days=(pd.Series(index,index=index)-past_stamp).dt.total_seconds()/86400)
        lags = []
        for lag in (96,120,168,240):
            data[f"lag{lag}_shape"] = y.shift(lag)/denominator
        for lag in range(96,241,24):
            lags.append(y.shift(lag))
        data["same_hour_median_shape"] = pd.concat(lags,axis=1).median(axis=1)/denominator
        values = pd.DataFrame(data,index=index).reindex(target)
        out.iloc[positions] = values[columns].replace([np.inf,-np.inf],np.nan).to_numpy(dtype="float32")
    return out.rename(columns={"state_history_raw_p99":"history_raw_p99"})


def add_history(frame,weather,history):
    return pd.concat([weather,history_features(frame,history)],axis=1)


class HistoryExpert(ResearchExpert):
    def _input(self,X,fitting=False):
        out = X.copy(deep=False)
        ids = X[[c for c in X if c.startswith("plant_")]].idxmax(axis=1).str.removeprefix("plant_")
        scale = ids.map(self.scales)
        out["state_history_scale_relative"] = out.history_raw_p99/scale.where(scale>0)
        return super()._input(out,fitting)


class LocalHistoryExpert:
    def __init__(self,spec,params,threads=6):
        self.spec,self.params,self.threads = spec,params,threads

    def fit(self,X,y,plants,times):
        X = engineered_weather(X)
        plants,y = np.asarray(plants),np.asarray(y)
        dates = pd.Series(pd.to_datetime(times,utc=True)).reset_index(drop=True)
        def one(p):
            idx = np.flatnonzero(plants==p)
            return p,HistoryExpert(self.spec,self.params,1).fit(X.iloc[idx],y[idx],plants[idx],dates.iloc[idx])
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


class HistoryStack(ResearchStack):
    def design(self,P,X):
        out = super().design(P,X)
        names = list(out.attrs["source_features"])
        columns = [c for c in X if c.startswith("state_history_") and c!="state_history_raw_p99"]
        for c in columns:
            out[f"feature_{len(out.columns)}"] = X[c].to_numpy()
        out.attrs["source_features"] = names+columns
        return out


def load_recorded_history(frame):
    from scripts.postgres_store import connect_postgres
    first = pd.to_datetime(frame.target_start,utc=True).min()
    last = pd.to_datetime(frame.target_start,utc=True).max()
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET statement_timeout='1min'")
        rows = conn.execute("""SELECT scope_id,observed_at,(values->>'generation_raw')::double precision,collected_at
            FROM api_observations WHERE kind='generation' AND NOT is_demo AND scope_id=ANY(%s)
            AND observed_at >= %s AND observed_at <= %s AND collected_at <= %s
            AND values->>'generation_raw' IS NOT NULL""",(frame.scope_id.unique().tolist(),
                (first-pd.Timedelta(days=40)).to_pydatetime(),(last-pd.Timedelta(hours=LAG_HOURS)).to_pydatetime(),
                (first-pd.Timedelta(hours=48)).to_pydatetime())).fetchall()
    return pd.DataFrame(rows,columns=["scope_id","target_start","generation_raw","available_at"])


class HistoryModel(FullHistoryModel):
    uses_generation_history = True
    minimum_generation_lag_hours = LAG_HOURS

    def predict(self,frame,history=None):
        if history is None:
            history = load_recorded_history(frame)
        if history.empty:
            raise ValueError("Ver5 needs past generation known at forecast origin; historical simulation must supply explicit frozen history")
        if set(frame.scope_id)&set(self.excluded):
            raise ValueError("Excluded source-quality plant")
        known = set().union(*(set(e.scales) for e in self.experts.values()))
        if set(frame.scope_id)-known:
            raise ValueError("Plant not fitted in final model")
        X = add_history(frame,multi_features(frame),history).reindex(columns=self.feature_names,fill_value=0)
        plants = frame.scope_id.to_numpy()
        P = np.column_stack([e.predict(X,plants) for e in self.experts.values()])
        signals = self.stack.signals(P,X,plants)
        values = self.stack.predict(P,X,plants,signals=signals)
        weights,correction = self.stack.contributions(P,X,plants,signals=signals)
        result = frame[["scope_id","target_start"]].reset_index(drop=True)
        result["prediction_raw"],result["model_version"] = values,self.version
        result["additive_correction_raw"] = correction
        result["history_coverage7"] = X.state_history_coverage7.to_numpy()
        return result,pd.DataFrame(weights,columns=self.stack.names)


def predict_with_frozen_training_history(model,frame,directory,extra_history=None):
    if not getattr(model,"uses_generation_history",False):
        return model.predict(frame)
    first = pd.to_datetime(frame.target_start,utc=True).min()-pd.Timedelta(days=40)
    history = pd.read_parquet(directory/"snapshot/dataset.parquet",columns=["scope_id","target_start","generation_raw"])
    history = history[history.target_start>=first]
    if extra_history is not None:
        history = pd.concat([history,extra_history[["scope_id","target_start","generation_raw"]]],ignore_index=True)
    return model.predict(frame,history=history)
