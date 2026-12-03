"""Full-feature GRU/TCN/attention experts with row-causal multiscale sequences.

Sequence steps are old same-hour power at -240/-168/-120/-96h and archived
weather contexts at -3/-1/0h. This is an irregular seven-step fusion model,
NOT a claimed 24-hour weather-trajectory reproduction. Current power is absent.
Weights are stored as NumPy arrays, so inference needs no DirectML plugin.
"""
import numpy as np
import pandas as pd
import torch
from torch import nn

from scripts.solar_physical_experts import physical_features


class PortableAdamW:
    """AdamW using basic tensor ops, avoiding DirectML's CPU lerp fallback."""
    def __init__(self, parameters, lr=.0007, weight_decay=.001):
        self.parameters = list(parameters)
        self.states = [(torch.zeros_like(p), torch.zeros_like(p)) for p in self.parameters]
        self.lr, self.decay, self.step_number = lr, weight_decay, 0

    def zero_grad(self):
        for parameter in self.parameters:
            parameter.grad = None

    @torch.no_grad()
    def step(self):
        self.step_number += 1
        for parameter, (mean, variance) in zip(self.parameters, self.states):
            if parameter.grad is None:
                continue
            gradient = parameter.grad
            mean.mul_(.9).add_(gradient, alpha=.1)
            variance.mul_(.999).add_(gradient*gradient, alpha=.001)
            corrected_mean = mean/(1-.9**self.step_number)
            corrected_variance = variance/(1-.999**self.step_number)
            parameter.mul_(1-self.lr*self.decay)
            parameter.add_(-self.lr*corrected_mean/(torch.sqrt(corrected_variance)+1e-8))


class FusionNetwork(nn.Module):
    def __init__(self, static_count, plants, architecture="gru", width=64):
        super().__init__()
        self.architecture, self.width = architecture, width
        self.embedding = nn.Embedding(plants+1, 12)
        self.static = nn.Sequential(nn.Linear(static_count+12, width), nn.ReLU(), nn.Dropout(.1))
        if architecture == "gru":
            self.sequence_input = nn.Linear(15, 3*width)
            self.recurrent = nn.Linear(width, 3*width)
        elif architecture == "tcn":
            self.convolutions = nn.ModuleList([nn.Conv1d(15 if i == 0 else width, width,
                kernel_size=3, dilation=2**i) for i in range(3)])
        elif architecture == "transformer":
            self.sequence_input = nn.Linear(15, width)
            self.position = nn.Parameter(torch.zeros(7, width))
            self.qkv = nn.Linear(width, 3*width)
            self.attention_output = nn.Linear(width, width)
            self.norm1, self.norm2 = nn.LayerNorm(width), nn.LayerNorm(width)
            self.feedforward = nn.Sequential(nn.Linear(width, 2*width), nn.ReLU(), nn.Linear(2*width, width))
        else:
            raise ValueError("Unknown sequence architecture")
        self.output = nn.Sequential(nn.Linear(2*width, width), nn.ReLU(), nn.Linear(width, 1), nn.Softplus())

    def forward(self, sequence, static, plants):
        if self.architecture == "gru":
            projected = self.sequence_input(sequence)
            hidden = torch.zeros((len(sequence), self.width), device=sequence.device)
            for step in range(7):
                ir, iz, inn = projected[:, step].chunk(3, dim=-1)
                hr, hz, hn = self.recurrent(hidden).chunk(3, dim=-1)
                reset, update = torch.sigmoid(ir+hr), torch.sigmoid(iz+hz)
                candidate = torch.tanh(inn+reset*hn)
                hidden = (1-update)*candidate+update*hidden
        elif self.architecture == "tcn":
            values = sequence.transpose(1, 2)
            for i, convolution in enumerate(self.convolutions):
                values = torch.relu(convolution(nn.functional.pad(values, (2*(2**i), 0))))
            hidden = values[:, :, -1]
        else:
            values = self.sequence_input(sequence)+self.position
            q, k, v = self.qkv(values).chunk(3, dim=-1)
            # Explicit small attention avoids CUDA-only fused attention kernels.
            score = torch.bmm(q, k.transpose(1, 2))/(self.width**.5)
            attended = torch.bmm(torch.softmax(score, dim=-1), v)
            values = self.norm1(values+self.attention_output(attended))
            hidden = self.norm2(values+self.feedforward(values))[:, -1]
        static = self.static(torch.cat([static, self.embedding(plants)], dim=-1))
        return self.output(torch.cat([static, hidden], dim=-1)).squeeze(-1)


class WeatherNeuralExpert:
    def __init__(self, spec):
        self.spec = dict(spec)
        self._cpu_model = None

    def prepare(self, X, y, plants, times, normalization_indices):
        plants, y = np.asarray(plants), np.asarray(y)
        labels = pd.DataFrame(dict(p=plants, y=y))
        self.scales = labels.loc[labels.y > 0].groupby("p").y.quantile(.99).to_dict()
        self.scales = {p:self.scales.get(p, 1.) for p in set(plants)}
        self.zero_only = set(labels.groupby("p").y.sum().loc[lambda v:v <= 0].index)
        self.vocabulary = {p:i+1 for i,p in enumerate(sorted(set(plants)))}
        rows = np.asarray(normalization_indices)
        scale = np.array([self.scales[p] for p in plants[rows]])
        features = physical_features(X.iloc[rows], scale)
        self.columns = [c for c in features if features[c].notna().any()]
        v = features[self.columns].to_numpy(dtype="float32")
        self.mean = np.nanmean(v, axis=0)
        self.std = np.maximum(np.nanstd(v, axis=0), 1e-3)
        self.static_count = 2*len(self.columns)
        self.training_rows = len(y)
        self.training_start, self.training_end = str(pd.to_datetime(times, utc=True).min()), str(pd.to_datetime(times, utc=True).max())
        return self

    def arrays(self, X, plants):
        plants = np.asarray(plants)
        scale = np.array([self.scales.get(p, 1.) for p in plants])
        raw = physical_features(X, scale).reindex(columns=self.columns).to_numpy(dtype="float32")
        static = np.concatenate([np.clip(np.nan_to_num((raw-self.mean)/self.std,
            nan=0., posinf=0., neginf=0.), -12, 12), np.isfinite(raw)], axis=1).astype("float32")
        sequence = np.zeros((len(X), 7, 15), dtype="float32")
        for step, lag in enumerate((240, 168, 120, 96)):
            raw_power = X[f"state_history_lag{lag}_shape"].to_numpy()*X.history_raw_p99.to_numpy()/scale
            sequence[:, step, 12] = np.nan_to_num(raw_power, nan=0.)
            sequence[:, step, 13] = np.isfinite(raw_power)
            sequence[:, step, 14] = -lag/240
        for step, lag in enumerate((3, 1, 0), start=4):
            columns = [f"gfs{lead}_{'past'+str(lag)+'h_' if lag else ''}{variable}"
                for lead in (1,2) for variable in ("temperature_2m", "cloud_cover", "shortwave_radiation")]
            weather = X[columns].to_numpy(dtype="float32")/np.tile([40., 100., 1000.], 2)
            sequence[:, step, :6] = np.nan_to_num(weather, nan=0.)
            sequence[:, step, 6:12] = np.isfinite(weather)
            sequence[:, step, 14] = -lag/240
        sequence = np.clip(np.nan_to_num(sequence, nan=0., posinf=0., neginf=0.), -12, 12)
        ids = np.array([self.vocabulary.get(p, 0) for p in plants], dtype="int64")
        daylight = (X.solar_elevation.to_numpy() >= -6).astype("float32")
        return sequence, static, ids, daylight

    def network(self):
        model = FusionNetwork(self.static_count, len(self.vocabulary),
            self.spec["architecture"], self.spec.get("width", 64))
        if hasattr(self, "weights_numpy"):
            model.load_state_dict({name:torch.from_numpy(value.copy()) for name,value in self.weights_numpy.items()})
        return model

    def store_network(self, network):
        self.weights_numpy = {name:value.detach().cpu().numpy().copy() for name,value in network.state_dict().items()}
        self._cpu_model = None

    def predict(self, X, plants):
        if self._cpu_model is None:
            self._cpu_model = self.network().eval()
        plants = np.asarray(plants)
        chunks = []
        with torch.no_grad():
            for start in range(0, len(X), 2048):
                stop = min(start+2048, len(X))
                sequence, static, ids, daylight = self.arrays(X.iloc[start:stop], plants[start:stop])
                normalized = self._cpu_model(torch.from_numpy(sequence), torch.from_numpy(static), torch.from_numpy(ids)).numpy()
                scale = np.array([self.scales.get(p, 0.) for p in plants[start:stop]])
                values = np.maximum(normalized*scale*daylight, 0.)
                values[np.isin(plants[start:stop], list(self.zero_only))] = 0.
                chunks.append(values)
        return np.concatenate(chunks).astype("float32")

    def __getstate__(self):
        state = self.__dict__.copy()
        state["_cpu_model"] = None
        return state
