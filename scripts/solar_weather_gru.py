"""ANN + GRU over archived forecast contexts; no actual generation at inference."""
import numpy as np
import pandas as pd
import torch
from torch import nn

from scripts.solar_experts import feature_columns


class WeatherGRUNet(nn.Module):
    def __init__(self, static_features, width):
        super().__init__()
        self.gru = nn.GRU(13, width, batch_first=True)
        self.static = nn.Sequential(nn.Linear(static_features, width), nn.ReLU())
        self.output = nn.Sequential(nn.Linear(2*width,width),nn.ReLU(),nn.Linear(width,1))

    def forward(self, sequence, static):
        _, hidden = self.gru(sequence)
        return self.output(torch.cat([hidden[-1],self.static(static)], dim=1)).squeeze(-1)


class WeatherGRUExpert:
    """Forecast contexts at t-3h, t-1h and t, with the offset as a channel.

    These are archived forecast values, not later observations. This is an
    irregular three-step context GRU, not a reproduced 24h trajectory model.
    """
    def __init__(self, spec, params, threads=6):
        self.spec, self.params, self.threads = spec, params, threads

    def arrays(self, X, fitting=False):
        sequence = []
        for lag in (3,1,0):
            columns = [f"gfs{lead}_{'past'+str(lag)+'h_' if lag else ''}{v}"
                       for lead in (1,2) for v in ("temperature_2m","cloud_cover","shortwave_radiation")]
            raw = X[columns].to_numpy(dtype=np.float32)/np.tile([40.,100.,1000.],2)
            sequence.append(np.column_stack([np.nan_to_num(raw, nan=0), np.isfinite(raw), np.full(len(X),lag/3)]))
        seq = np.stack(sequence,axis=1).astype("float32")
        if fitting:
            self.columns = [c for c in feature_columns(X,"multi_revision") if not c.startswith("plant_")
                            and X[c].notna().any()]
        values = X[self.columns].to_numpy(dtype=np.float32)
        if fitting:
            self.mean = np.nanmean(values,axis=0)
            self.std = np.maximum(np.nanstd(values,axis=0),1e-3)
        values = np.clip(np.nan_to_num((values-self.mean)/self.std,nan=0,posinf=0,neginf=0),-20,20)
        return seq, values.astype("float32")

    def fit(self, X, raw_y, plant_ids, times):
        torch.set_num_threads(self.threads)
        torch.manual_seed(2026)
        plants, raw_y = np.asarray(plant_ids), np.asarray(raw_y)
        data = pd.DataFrame(dict(plant=plants,y=raw_y))
        totals = data.groupby("plant").y.sum()
        self.zero_only_plants = set(totals[totals <= 0].index)
        scales = data[data.y>0].groupby("plant").y.quantile(.99).to_dict()
        self.scales = {p:scales.get(p,1.) for p in totals.index}
        y = raw_y/np.array([self.scales[p] for p in plants])
        denom = pd.Series(y).groupby(plants).sum().to_dict()
        weights = np.array([1/max(denom[p],1e-6) if denom[p]>0 else 0 for p in plants],dtype="float32")
        weights = weights/max(weights.mean(),1e-12)
        y = np.minimum(y,np.quantile(y,.9999)).astype("float32")
        seq, values = self.arrays(X,True)
        self.model = WeatherGRUNet(values.shape[1],self.params["width"])
        optimizer = torch.optim.AdamW(self.model.parameters(),lr=self.params["learning_rate"],weight_decay=self.params["alpha"])
        seq, values, y, weights = [torch.from_numpy(a) for a in (seq,values,y,weights)]
        batch = self.params.get("batch_size",2048)
        self.training_loss = []
        for _ in range(self.params["epochs"]):
            order = torch.randperm(len(y))
            total = 0.
            for rows in order.split(batch):
                optimizer.zero_grad(set_to_none=True)
                pred = self.model(seq[rows],values[rows])
                loss = (torch.abs(pred-y[rows])*weights[rows]).mean()
                loss.backward()
                nn.utils.clip_grad_norm_(self.model.parameters(),1.)
                optimizer.step()
                total += float(loss.detach())*len(rows)
            self.training_loss.append(total/len(y))
        self.model.eval()
        self.training_rows = len(y)
        dates = pd.to_datetime(times,utc=True)
        self.training_start, self.training_end = dates.min(), dates.max()
        return self

    def predict(self, X, plants):
        seq,values = self.arrays(X)
        with torch.no_grad():
            result = np.concatenate([self.model(torch.from_numpy(seq[a:a+8192]),
                torch.from_numpy(values[a:a+8192])).numpy() for a in range(0,len(X),8192)])
        plants = np.asarray(plants)
        scale = np.array([self.scales.get(p,0.) for p in plants])
        result = np.maximum(result,0)*scale
        result[np.isin(plants,list(self.zero_only_plants))] = 0
        return np.where(X.solar_elevation.to_numpy() < -6,0,result).astype("float32")
