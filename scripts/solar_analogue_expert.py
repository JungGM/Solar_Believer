"""Past-only, per-plant weather analogs; independent of existing fit code.

Fixed physical feature units and explicit missing masks define similarity.
All fitted labels precede the caller's forecast origin; no query labels enter.
"""
import numpy as np
import pandas as pd
from sklearn.neighbors import NearestNeighbors

from scripts.solar_macro_models import plant_balanced_indices
from scripts.solar_v11_features import known_calendar_features
from scripts.solar_weather_quality import clean_weather_frame, POLICY


INPUT_COLUMNS = ["solar_elevation", "solar_azimuth_sin", "solar_azimuth_cos", "clear_ghi",
    "year", "year_day_sin", "year_day_cos", "history_raw_p99", "state_history_zero_fraction7"] + [
    f"{source}{lead}_{variable}" for source in ("jma", "gfs") for lead in (1, 2)
    for variable in ("cloud_cover", "temperature_2m", "wind_speed_10m", "shortwave_radiation")]


class WeatherAnalogueExpert:
    weather_quality_policy = POLICY

    def __init__(self, spec, threads=2, maximum_rows=100000):
        self.spec, self.threads, self.maximum_rows = dict(spec), threads, maximum_rows

    def features(self, X):
        X=clean_weather_frame(X)
        def get(column):
            return X[column].to_numpy(dtype=float) if column in X else np.full(len(X),np.nan)
        values=dict(elevation=get("solar_elevation")/45., azimuth_sin=get("solar_azimuth_sin"),
            azimuth_cos=get("solar_azimuth_cos"),clear_ghi=get("clear_ghi")/1000.,
            season_sin=.5*get("year_day_sin"),season_cos=.5*get("year_day_cos"),
            past_zero_fraction=get("state_history_zero_fraction7"))
        clear=np.maximum(get("clear_ghi"),50.)
        for lead in (1,2):
            for source in ("jma","gfs"):
                p=f"{source}{lead}_"
                values[p+"cloud"]=get(p+"cloud_cover")/100.
                if source=="gfs":
                    values[p+"clearness"]=np.clip(get(p+"shortwave_radiation")/clear,0.,2.)
                if self.spec.get("features","full")=="full":
                    values[p+"temperature"]=get(p+"temperature_2m")/30.
                    values[p+"wind"]=get(p+"wind_speed_10m")/10.
        if self.spec.get("calendar_features",False):
            calendar=known_calendar_features(X)
            for c in calendar:values[c]=.5*calendar[c].to_numpy()
        names=list(values)
        matrix=np.column_stack(list(values.values()))
        matrix[~np.isfinite(matrix)]=np.nan
        return matrix,names

    def factor(self,X,plants):
        scale=np.array([self.scales.get(p,1.) for p in plants])
        if "history_raw_p99" in X:
            history=X.history_raw_p99.to_numpy(dtype=float)
            base=np.where(np.isfinite(history)&(history>0),np.clip(history/scale,.05,5.),1.)
        else:base=np.ones(len(X))
        if self.spec.get("response","adaptive")=="adaptive_clear_ratio":
            base*=np.maximum(X.clear_ghi.to_numpy(dtype=float)/1000.,.08)
        return base*scale

    def fit(self,X,y,plants,times):
        plants=np.asarray(plants);y=np.asarray(y,dtype=float)
        dates=pd.DatetimeIndex(pd.to_datetime(times,utc=True))
        if len(X)!=len(y) or len(y)!=len(plants) or len(dates)!=len(y):
            raise ValueError("Analogue fitting rows differ")
        if not np.isfinite(y).all() or (y<0).any() or dates.hasnans:
            raise ValueError("Invalid analogue training labels or times")
        if self.spec.get("response","adaptive") not in {"adaptive","adaptive_clear_ratio"}:
            raise ValueError("Unknown analogue response")
        if self.spec.get("aggregation","median") not in {"median","mean"}:
            raise ValueError("Unknown analogue aggregation")
        self.scales={}
        for p in sorted(set(plants)):
            positive=y[(plants==p)&(y>0)]
            self.scales[p]=float(np.quantile(positive,.99)) if len(positive) else 1.
        rows=plant_balanced_indices(np.arange(len(y)),plants,self.maximum_rows)
        raw,self.columns=self.features(X.iloc[rows])
        self.medians=np.array([np.median(c[np.isfinite(c)]) if np.isfinite(c).any() else 0. for c in raw.T])
        features=self._complete(raw)
        target=y[rows]/self.factor(X.iloc[rows],plants[rows])
        age=(dates.max()-dates[rows]).total_seconds().to_numpy()/86400.
        half_life=float(self.spec.get("half_life",365.))
        if half_life<=0:raise ValueError("Analogue recency half life must be positive")
        recency=np.exp2(-age/half_life)
        self.indexes={};self.responses={};self.recency={}
        for p in sorted(set(plants[rows])):
            own=np.flatnonzero(plants[rows]==p)
            estimator=NearestNeighbors(algorithm="ball_tree",leaf_size=40,n_jobs=self.threads)
            self.indexes[p]=estimator.fit(features[own])
            self.responses[p]=target[own]
            self.recency[p]=recency[own]
        # A standard parameter-bearing estimator also describes the bank in
        # the generic final-architecture exporter; plant indexes live above.
        self.model=NearestNeighbors(algorithm="ball_tree",leaf_size=40,n_jobs=self.threads,
            n_neighbors=int(self.spec.get("neighbors",64)))
        self.training_rows,self.fitted_rows=len(y),len(rows)
        self.training_start,self.training_end=str(dates.min()),str(dates.max())
        return self

    def _complete(self,matrix):
        known=np.isfinite(matrix)
        return np.column_stack([np.where(known,matrix,self.medians),.5*(~known)]).astype("float32")

    def predict(self,X,plants):
        plants=np.asarray(plants)
        raw,names=self.features(X)
        if names!=self.columns:raise ValueError("Analogue feature contract changed")
        features=self._complete(raw)
        prediction=np.zeros(len(X))
        k=int(self.spec.get("neighbors",64))
        if k<1:raise ValueError("Analogue neighbor count must be positive")
        for p in sorted(set(plants)):
            if p not in self.indexes:continue
            own=np.flatnonzero(plants==p)
            for offset in range(0,len(own),1024):
                take=own[offset:offset+1024]
                distances,indices=self.indexes[p].kneighbors(features[take],n_neighbors=min(k,len(self.responses[p])))
                targets=self.responses[p][indices]
                weights=self.recency[p][indices]/np.maximum(distances,.05)**2
                if self.spec.get("aggregation","median")=="mean":
                    output=(targets*weights).sum(axis=1)/weights.sum(axis=1)
                else:
                    order=np.argsort(targets,axis=1,kind="stable")
                    sorted_weights=np.take_along_axis(weights,order,axis=1)
                    index=(np.cumsum(sorted_weights,axis=1)>=.5*sorted_weights.sum(axis=1)[:,None]).argmax(axis=1)
                    output=np.take_along_axis(targets,order,axis=1)[np.arange(len(take)),index]
                prediction[take]=output
        prediction*=self.factor(X,plants)
        prediction[X.solar_elevation.to_numpy() < -6]=0.
        return np.maximum(prediction,0.).astype("float32")
