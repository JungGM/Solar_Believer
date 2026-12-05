"""Compact patch Transformer with causal power and fixed-lead weather contexts.

Inspired by patch tokenization, not a claimed PatchTST reproduction: channels
are mixed inside a patch and the task is one solar generation interval.
"""
import numpy as np
import pandas as pd
import torch
from torch import nn

from scripts.solar_neural_models import WeatherNeuralExpert


CONTEXT_COLUMNS = [f"{model}{lead}_{v}" for model, variables in (
    ("jma", ("temperature_2m", "cloud_cover", "wind_speed_10m")),
    ("gfs", ("temperature_2m", "cloud_cover", "shortwave_radiation")))
    for lead in (1, 2) for v in variables]
CONTEXT_SCALE = np.array([40., 100., 15.]*2+[40., 100., 1000.]*2, dtype="float32")


def static_frame(X):
    return X[[c for c in X if not c.startswith(("context_", "patch_power_"))]]


class ForecastBank:
    """Dense hourly forecast lookup. Indexing never depends on inference batch."""
    def __init__(self, frame):
        if frame.duplicated(["location_id", "target_end"]).any():
            raise ValueError("Ambiguous weather context keys")
        self.locations = {p:i for i,p in enumerate(sorted(frame.location_id.unique()))}
        hours = pd.to_datetime(frame.target_end, utc=True).astype("int64").to_numpy()//3600000000000
        self.first_hour, self.last_hour = int(hours.min()), int(hours.max())
        self.values = np.full((len(self.locations), self.last_hour-self.first_hour+1, len(CONTEXT_COLUMNS)),
            np.nan, dtype="float32")
        rows = frame.location_id.map(self.locations).to_numpy()
        self.values[rows, hours-self.first_hour] = frame[CONTEXT_COLUMNS].to_numpy(dtype="float32")

    def gather(self, locations, hours):
        li = np.array([self.locations.get(p, -1) for p in locations])
        hi = np.asarray(hours)[:, None]-np.arange(23, -1, -1)[None, :]-self.first_hour
        valid = (li[:, None] >= 0) & (hi >= 0) & (hi < self.values.shape[1])
        out = self.values[np.maximum(li, 0)[:, None], np.clip(hi, 0, self.values.shape[1]-1)].copy()
        out[~valid] = np.nan
        return out


def power_context(frame, history):
    """24 consecutive hourly measurements ending 96h before each target."""
    h = history[["scope_id", "target_start", "generation_raw"]+
        (["available_at"] if "available_at" in history else [])].copy()
    h.target_start = pd.to_datetime(h.target_start, utc=True)
    valid = np.isfinite(h.generation_raw) & (h.generation_raw >= 0)
    if "available_at" in h:
        release = pd.to_datetime(h.available_at, utc=True)
        valid &= (release >= h.target_start+pd.Timedelta(hours=1)) & (
            release <= h.target_start+pd.Timedelta(hours=48))
    h = h.loc[valid]
    if h.duplicated(["scope_id", "target_start"]).any():
        raise ValueError("Ambiguous power history keys")
    values = h.set_index(["scope_id", "target_start"]).generation_raw
    pieces = {}
    times = pd.to_datetime(frame.target_start, utc=True)
    for lag in range(96, 120):
        index = pd.MultiIndex.from_arrays([frame.scope_id, times-pd.Timedelta(hours=lag)])
        pieces[f"patch_power_lag{lag}"] = values.reindex(index).to_numpy(dtype="float32")
    return pd.DataFrame(pieces, index=frame.index)


def compact_columns(features):
    keep = {"latitude", "longitude", "solar_elevation", "clear_ghi", "hour_sin", "hour_cos",
        "doy_sin", "doy_cos", "year_day_sin", "year_day_cos"}
    weather = {f"{model}{lead}_{variable}" for model in ("jma", "gfs") for lead in (1, 2)
        for variable in ("temperature_2m", "cloud_cover", "cloud_cover_low", "relative_humidity_2m",
            "wind_speed_10m", "shortwave_radiation", "precipitation", "snow_depth")}
    return [c for c in features if c in keep or c in weather or c.startswith("state_history_")
        or c.startswith("eng_clearness") or c.startswith("eng_cloud_model_spread")]


class PatchAttentionBlock(nn.Module):
    def __init__(self, width, heads, dropout):
        super().__init__()
        self.heads, self.width = heads, width
        self.norm1, self.norm2 = nn.LayerNorm(width), nn.LayerNorm(width)
        self.qkv, self.project = nn.Linear(width, width*3), nn.Linear(width, width)
        self.ff = nn.Sequential(nn.Linear(width, width*2), nn.GELU(), nn.Dropout(dropout),
            nn.Linear(width*2, width))
        self.dropout = nn.Dropout(dropout)

    def forward(self, value):
        b, t, d = value.shape
        q, k, v = self.qkv(self.norm1(value)).reshape(b,t,3,self.heads,d//self.heads).unbind(2)
        q,k,v = [x.transpose(1,2).reshape(b*self.heads,t,d//self.heads) for x in (q,k,v)]
        attention = torch.softmax(torch.bmm(q,k.transpose(1,2))/((d//self.heads)**.5), dim=-1)
        mixed = torch.bmm(self.dropout(attention),v).reshape(b,self.heads,t,d//self.heads)
        mixed = mixed.transpose(1,2).reshape(b,t,d)
        value = value+self.dropout(self.project(mixed))
        return value+self.dropout(self.ff(self.norm2(value)))


class PatchSolarNetwork(nn.Module):
    def __init__(self, static_count, plants, spec):
        super().__init__()
        width, patch = spec.get("width",64), spec.get("patch",4)
        self.patch, self.architecture, self.width = patch, spec.get("architecture","patch_transformer"), width
        self.embedding = nn.Embedding(plants+1, 8)
        drop = spec.get("dropout", .1)
        self.static = nn.Sequential(nn.Linear(static_count+8,width), nn.GELU(), nn.Dropout(drop))
        self.projection = nn.Linear(26*patch,width)
        self.position = nn.Parameter(torch.zeros(24//patch,width))
        self.blocks = nn.ModuleList([PatchAttentionBlock(width,spec.get("heads",4),drop)
            for _ in range(spec.get("layers",2))])
        self.output = nn.Sequential(nn.Linear(2*width,width),nn.GELU(),nn.Dropout(drop),nn.Linear(width,1))

    def forward(self, sequence, static, plants):
        value = self.projection(sequence.reshape(len(sequence),24//self.patch,26*self.patch))+self.position
        for block in self.blocks:
            value = block(value)
        static = self.static(torch.cat([static,self.embedding(plants)],dim=-1))
        return nn.functional.softplus(self.output(torch.cat([static,value.mean(dim=1)],dim=-1))).squeeze(-1)


class PatchSolarExpert(WeatherNeuralExpert):
    def __init__(self, spec, bank):
        super().__init__(spec)
        self.bank = bank

    def prepare(self, X, y, plants, times, normalization_indices):
        super().prepare(static_frame(X),y,plants,times,normalization_indices)
        if self.spec.get("features","compact") == "compact":
            columns = compact_columns(pd.DataFrame(columns=self.columns))
            indices = [self.columns.index(c) for c in columns]
            self.columns, self.mean, self.std = columns,self.mean[indices],self.std[indices]
            self.static_count = len(columns)*2
        return self

    def arrays(self, X, plants, bank=None):
        # Use the same learned scaler for static fields and old raw power.
        from scripts.solar_physical_experts import physical_features
        plants = np.asarray(plants)
        scales = np.array([self.scales.get(p,1.) for p in plants])
        raw = physical_features(static_frame(X),scales).reindex(columns=self.columns).to_numpy(dtype="float32")
        static = np.concatenate([np.clip(np.nan_to_num((raw-self.mean)/self.std,
            nan=0.,posinf=0.,neginf=0.),-12,12),np.isfinite(raw)],axis=1).astype("float32")
        weather = (bank or self.bank).gather(X.context_location.to_numpy(),X.context_hour.to_numpy())/CONTEXT_SCALE
        old = X[[f"patch_power_lag{lag}" for lag in range(119,95,-1)]].to_numpy(dtype="float32")/scales[:,None]
        sequence = np.concatenate([np.nan_to_num(weather,nan=0.),np.isfinite(weather),
            np.nan_to_num(old,nan=0.)[:,:,None],np.isfinite(old)[:,:,None]],axis=2)
        sequence = np.clip(np.nan_to_num(sequence,nan=0.,posinf=0.,neginf=0.),-12,12).astype("float32")
        ids = np.array([self.vocabulary.get(p,0) for p in plants],dtype="int64")
        day = (X.solar_elevation.to_numpy() >= -6).astype("float32")
        return sequence,static,ids,day

    def factor(self,X):
        if self.spec.get("response","clear_ratio") == "clear_ratio":
            return np.clip(X.clear_ghi.to_numpy()/800.,.03,1.5)
        return np.ones(len(X),dtype="float32")

    def network(self):
        model = PatchSolarNetwork(self.static_count,len(self.vocabulary),self.spec)
        if hasattr(self,"weights_numpy"):
            model.load_state_dict({k:torch.from_numpy(v.copy()) for k,v in self.weights_numpy.items()})
        return model

    def predict(self,X,plants,bank=None):
        if self._cpu_model is None:
            self._cpu_model = self.network().eval()
        plants, chunks = np.asarray(plants),[]
        with torch.no_grad():
            for a in range(0,len(X),1024):
                b=min(a+1024,len(X))
                seq,static,ids,day=self.arrays(X.iloc[a:b],plants[a:b],bank)
                norm=self._cpu_model(torch.from_numpy(seq),torch.from_numpy(static),torch.from_numpy(ids)).numpy()
                scale=np.array([self.scales.get(p,0.) for p in plants[a:b]])
                value=np.maximum(norm*self.factor(X.iloc[a:b])*scale*day,0.)
                value[np.isin(plants[a:b],list(self.zero_only))]=0.
                chunks.append(value)
        return np.concatenate(chunks).astype("float32")
