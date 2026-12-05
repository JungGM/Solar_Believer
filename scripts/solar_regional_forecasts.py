"""Frozen same-valid-hour neighboring NWP features; no generation is stored."""
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from scripts.solar_patch_transformer import CONTEXT_COLUMNS


def known_target_end_hours(X):
    """Decode existing known calendar angles; result is interval-end UTC hour."""
    year=X.year.to_numpy(dtype=int)
    phase=np.mod(np.arctan2(X.year_day_sin.to_numpy(),X.year_day_cos.to_numpy()),2*np.pi)
    d=phase*365.2425/(2*np.pi)
    first=np.rint(d).astype(int);second=np.rint(d+365.2425).astype(int)
    leap=((year%4==0)&((year%100!=0)|(year%400==0))).astype(int)
    use_second=(second<=365+leap)&(abs(d+365.2425-second)<abs(d-first))
    day=np.where(use_second,second,first)
    residual=np.where(use_second,abs(d+365.2425-second),abs(d-first))
    phase_hour=np.mod(np.arctan2(X.hour_sin.to_numpy(),X.hour_cos.to_numpy()),2*np.pi)*24/(2*np.pi)
    hour=np.rint(phase_hour-.5).astype(int)
    if ((day<1)|(day>365+leap)|(residual>.01)|(hour<0)|(hour>23)|(abs(phase_hour-hour-.5)>.01)).any():
        raise ValueError("Invalid frozen known calendar encoding")
    result=np.empty(len(X),dtype="int64")
    for y in np.unique(year):
        own=year==y
        base=int(np.datetime64(f"{y}-01-01","h").astype("int64"))
        result[own]=base+(day[own]-1)*24+hour[own]+1-9
    return result


class FrozenRegionalForecasts:
    """Distances are geography-only; normalization never fits generation labels."""
    def __init__(self,bank,coordinates):
        self.channels=[c for c in CONTEXT_COLUMNS if c.endswith(("temperature_2m","cloud_cover","shortwave_radiation"))]
        self.values=np.asarray(bank.values[:,:,[CONTEXT_COLUMNS.index(c) for c in self.channels]],dtype="float32").copy()
        self.first_hour=int(bank.first_hour)
        self.locations=dict(bank.locations)
        self.coordinates=np.empty((len(bank.locations),2),dtype=float)
        for location,index in bank.locations.items():
            self.coordinates[index]=coordinates[location]
        if not np.isfinite(self.coordinates).all():
            raise ValueError("Unknown spatial forecast coordinates")

    def summary(self,radius_km):
        return dict(channels=self.channels,forecast_locations=len(self.locations),
            location_indices=self.locations,coordinates_lat_lon=self.coordinates.tolist(),
            first_valid_hour_utc=self.first_hour,last_valid_hour_utc=self.first_hour+self.values.shape[1]-1,
            radius_km=radius_km,maximum_neighbors=5,minimum_other_location_distance_km=1.,
            aggregation="inverse squared distance, distance floor 10 km, re-normalized over finite neighbors per channel",
            features="mean, standard deviation, mean minus own forecast, valid count; geographic count and nearest distance",
            interval_contract="same interval-end UTC hour and same fixed 24/48h lead per channel",
            frozen_source_bank_sha256=getattr(self,"source_bank_sha256",None),
            generation_observations_stored=False,historical_delivery_certified=False,
            outside_frozen_period="read-only fixed-lead DB refresh for all frozen weather locations; no weight updates")

    def for_frame(self,frame):
        """Refresh only weather outside frozen bounds; never mutate fitted state."""
        from copy import copy
        from types import SimpleNamespace
        from scripts.solar_feedback_model import bank_for_frame
        hours=pd.to_datetime(frame.target_end,utc=True).astype("int64").to_numpy()//3600000000000
        if len(hours)==0 or (hours.min()>=self.first_hour and hours.max()<self.first_hour+self.values.shape[1]):
            return self
        request=pd.MultiIndex.from_product([list(self.locations),frame.target_end.unique()],
            names=["location_id","target_end"]).to_frame(index=False)
        proxy=SimpleNamespace(first_hour=self.first_hour,last_hour=self.first_hour+self.values.shape[1]-1,
            locations=self.locations)
        bank=bank_for_frame(proxy,request)
        refreshed=copy(self)
        refreshed.first_hour=int(bank.first_hour)
        refreshed.values=np.full((len(self.locations),bank.values.shape[1],len(self.channels)),np.nan,dtype="float32")
        columns=[CONTEXT_COLUMNS.index(c) for c in self.channels]
        for location,index in bank.locations.items():
            if location in self.locations:
                refreshed.values[self.locations[location]]=bank.values[index][:,columns]
        return refreshed

    @classmethod
    def from_frozen_root(cls,root):
        root=Path(root)
        manifest=json.loads((Path("docs/reports")/root.name/"weather_context_manifest.json").read_text(encoding="utf8"))
        path=root/"weather_bank.joblib"
        if hashlib.file_digest(path.open("rb"),"sha256").hexdigest()!=manifest["artifact_sha256"]:
            raise ValueError("Frozen spatial weather bank checksum changed")
        mapping=json.loads(Path("artifacts/generation_quality_v10/snapshot.json").read_text(encoding="utf8"))["mapping"]
        coordinates={}
        for item in mapping:
            value=(float(item["latitude"]),float(item["longitude"]))
            key=item["location_id"]
            if key in coordinates and not np.allclose(coordinates[key],value,atol=1e-7,rtol=0):
                raise ValueError("Ambiguous frozen weather location coordinates")
            coordinates[key]=value
        result=cls(joblib.load(path),coordinates)
        result.source_bank_sha256=manifest["artifact_sha256"]
        return result

    def features(self,X,radius_km,regime="jma_gfs"):
        if regime not in {"jma_gfs","jma_only","gfs_only"} or radius_km<=0:
            raise ValueError("Invalid regional feature configuration")
        times=known_target_end_hours(X)-self.first_hour
        valid_time=(times>=0)&(times<self.values.shape[1])
        points,inverse=np.unique(X[["latitude","longitude"]].to_numpy(),axis=0,return_inverse=True)
        if not np.isfinite(points).all():
            raise ValueError("Missing plant coordinates for regional forecasts")
        result=np.full((len(X),len(self.channels)*4+2),np.nan,dtype="float32")
        lat,lon=np.radians(self.coordinates).T
        for i,point in enumerate(points):
            rows=np.flatnonzero(inverse==i)
            p_lat,p_lon=np.radians(point)
            hav=np.sin((lat-p_lat)/2)**2+np.cos(lat)*np.cos(p_lat)*np.sin((lon-p_lon)/2)**2
            distance=12742*np.arcsin(np.sqrt(np.clip(hav,0,1)))
            own=int(distance.argmin())
            if distance[own]>1.:
                raise ValueError("Plant does not match a frozen forecast location")
            neighbors=np.flatnonzero((distance>1.)&(distance<=radius_km))
            neighbors=neighbors[np.argsort(distance[neighbors],kind="stable")[:5]]
            result[rows,-2]=len(neighbors)
            result[rows,-1]=float(distance[neighbors].min()) if len(neighbors) else np.nan
            if not len(neighbors):
                result[rows,3:-2:4]=0.
                continue
            # Bound temporary neighbor tensors even on full-row final fits.
            for start in range(0,len(rows),32768):
                chosen=rows[start:start+32768]
                t=np.clip(times[chosen],0,self.values.shape[1]-1)
                values=self.values[neighbors[None,:],t[:,None],:].copy()
                values[~valid_time[chosen]]=np.nan
                own_values=self.values[own,t].copy()
                own_values[~valid_time[chosen]]=np.nan
                for j,channel in enumerate(self.channels):
                    if (regime=="jma_only" and channel.startswith("gfs")) or (regime=="gfs_only" and channel.startswith("jma")):
                        values[:,:,j]=np.nan;own_values[:,j]=np.nan
                valid=np.isfinite(values)
                weights=valid/(np.maximum(distance[neighbors],10.)[None,:,None]**2)
                total=weights.sum(axis=1)
                mean=np.divide((np.where(valid,values,0.)*weights).sum(axis=1),total,
                    out=np.full_like(total,np.nan),where=total>0)
                variance=np.divide((np.where(valid,values-mean[:,None,:],0.)**2*weights).sum(axis=1),total,
                    out=np.full_like(total,np.nan),where=total>0)
                result[chosen,:-2:4]=mean
                result[chosen,1:-2:4]=np.sqrt(np.maximum(variance,0.))
                result[chosen,2:-2:4]=mean-own_values
                result[chosen,3:-2:4]=valid.sum(axis=1)
        columns=[f"regional_{channel}_{stat}" for channel in self.channels for stat in ("mean","std","minus_own","valid_neighbors")]
        return pd.DataFrame(result,index=X.index,columns=columns+["regional_neighbor_locations","regional_nearest_distance_km"])
