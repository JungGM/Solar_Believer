"""Train-only cross-site sharing, bounded geographic regions and cloud experts."""
import numpy as np
import pandas as pd
from sklearn.base import clone

from scripts.solar_multinwp_models import MultiExpert


class SharedExpert(MultiExpert):
    """Common normalized response, without a memorized plant identifier."""
    def _input(self, X, fitting=False):
        return super()._input(X.drop(columns=[c for c in X if c.startswith("plant_")]), fitting)


def bounded_regions(sites, max_km):
    """Deterministic complete-link grouping; no cluster exceeds max_km diameter."""
    sites = sites.sort_index()
    xy = np.radians(sites[["latitude", "longitude"]].to_numpy())
    lat, lon = xy.T
    h = np.sin((lat[:,None]-lat)/2)**2
    h += np.cos(lat[:,None])*np.cos(lat)*np.sin((lon[:,None]-lon)/2)**2
    distance = 12742*np.arcsin(np.sqrt(np.clip(h,0,1)))
    clusters = []
    for i in range(len(sites)):
        choices = [c for c in clusters if distance[i,c].max() <= max_km]
        if choices:
            min(choices, key=lambda c: distance[i,c].mean()).append(i)
        else:
            clusters.append([i])
    return {sites.index[i]: group for group, members in enumerate(clusters) for i in members}


def cloud_regimes(X):
    cloud = X.gfs1_cloud_cover.fillna(X.jma1_cloud_cover).to_numpy()
    return np.where(np.isfinite(cloud), np.digitize(np.nan_to_num(cloud), [20,50,80]), 4)


class RegionalExpert:
    """Global response plus shrunk regional/weather response in identical units.

    Regional fitting never sums heterogeneous raw generation units. A fixed
    train-only own-plant normalization is shared by global and group regressors.
    Missing plant calibration returns zero, not a neighboring plant's raw scale.
    """
    def __init__(self, spec, params, threads=6):
        self.spec, self.params, self.threads = spec, params, threads

    def fit(self, X, raw_y, plant_ids, times):
        plants, raw_y = np.asarray(plant_ids), np.asarray(raw_y)
        self.global_model = SharedExpert(self.spec, self.params, self.threads).fit(X, raw_y, plants, times)
        self.scales = self.global_model.scales
        self.columns = self.global_model.columns
        self.training_rows = len(raw_y)
        self.training_start, self.training_end = self.global_model.training_start, self.global_model.training_end
        sites = X[["latitude", "longitude"]].copy()
        sites["scope_id"] = plants
        sites = sites.groupby("scope_id")[["latitude", "longitude"]].first()
        self.region_by_plant = bounded_regions(sites, self.params.get("radius_km",50.))
        self.region_members = {str(g):sorted(p for p,r in self.region_by_plant.items() if r == g)
                               for g in set(self.region_by_plant.values())}
        groups = self.groups(X, plants)
        scale = np.array([self.scales[p] for p in plants])
        y = np.minimum(raw_y/scale, self.global_model.response_cap)
        v = self.global_model._input(self.global_model.with_state(X, plants))
        dates = pd.DatetimeIndex(pd.to_datetime(times,utc=True))
        age = (dates.max()-dates).total_seconds().to_numpy()/86400
        recency = np.exp2(-age/self.params.get("half_life",365))
        totals = pd.Series(recency*raw_y/scale).groupby(plants).sum().to_dict()
        weights = np.array([r/totals[p] if totals[p]>0 else 0 for p,r in zip(plants,recency)])
        weights /= max(weights.mean(),1e-12)
        self.group_models, self.group_support = {}, {}
        for group in sorted(set(groups)):
            rows = np.flatnonzero(groups == group)
            supported = rows[weights[rows]>0]
            nplants = len(set(plants[supported]))
            if len(supported) < 300 or nplants < 2:
                continue
            child = clone(self.global_model.model)
            child.fit(v[rows], y[rows], sample_weight=weights[rows])
            self.group_models[int(group)] = child
            self.group_support[int(group)] = dict(rows=len(supported), plants=nplants)
        return self

    def groups(self, X, plants):
        if self.spec.get("expert_kind") == "regime":
            return cloud_regimes(X)
        return np.array([self.region_by_plant.get(p,-1) for p in plants])

    def predict(self, X, plants):
        plants = np.asarray(plants)
        prediction = self.global_model.predict(X, plants).astype(float)
        groups = self.groups(X, plants)
        v = self.global_model._input(self.global_model.with_state(X, plants))
        scale = np.array([self.scales.get(p,0) for p in plants])
        for group, child in self.group_models.items():
            rows = np.flatnonzero(groups == group)
            if not len(rows):
                continue
            support = self.group_support[group]
            weight = support["rows"]/(support["rows"]+self.params.get("group_shrink_rows",3000))
            local = np.maximum(child.predict(v[rows]),0)*scale[rows]
            prediction[rows] = (1-weight)*prediction[rows]+weight*local
        prediction[np.isin(plants,list(self.global_model.zero_only_plants))] = 0
        prediction[scale <= 0] = 0
        return np.where(X.solar_elevation.to_numpy() < -6,0,prediction).astype("float32")


class PolynomialExpert(SharedExpert):
    """Restricted degree-two physical interactions; avoids feature explosion."""
    def _input(self, X, fitting=False):
        out = X.copy()
        inputs = ["gfs1_temperature_2m", "gfs1_relative_humidity_2m", "gfs1_shortwave_radiation",
                  "jma1_cloud_cover", "clear_ghi"]
        factors = [40.,100.,1000.,100.,1000.]
        for i,(a,sa) in enumerate(zip(inputs,factors)):
            for b,sb in zip(inputs[i:],factors[i:]):
                out[f"state_poly_{a}_{b}"] = (out[a]/sa)*(out[b]/sb)
        return super()._input(out, fitting)


def regional_trend_audit(frame, solar_elevation, expert):
    """Describe fitted regions using common daylight history, without zero fill.

    This post-fit description never selects regions or feeds an evaluation target
    back into fitting. A shared coordinate alone is not proof of similar output.
    """
    rows = frame[["scope_id","target_start","generation_raw"]].copy()
    rows = rows.loc[np.asarray(solar_elevation) > 0]
    rows["normalized"] = rows.generation_raw/rows.scope_id.map(expert.scales)
    result = {}
    for region,members in expert.region_members.items():
        table = rows.loc[rows.scope_id.isin(members)].pivot(index="target_start",columns="scope_id",values="normalized")
        corr = table.corr(min_periods=120)
        valid = table.notna().to_numpy(dtype=np.int64)
        overlap = valid.T @ valid
        pairs = []
        for a in range(len(table.columns)):
            for b in range(a+1,len(table.columns)):
                value = corr.iloc[a,b]
                pairs.append(dict(first=table.columns[a],second=table.columns[b],
                    common_daylight_hours=int(overlap[a,b]),
                    normalized_daylight_correlation=float(value) if np.isfinite(value) else None))
        result[region] = dict(members=members,minimum_common_daylight_hours_for_correlation=120,pairs=pairs,
            used_for_model_selection=False,missing_generation_filled_with_zero=False)
    return result
