"""Robust boosting with an optional monotonic irradiance physics prior."""
import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor

from scripts.solar_macro_models import plant_balanced_indices
from scripts.solar_loss_reliability import plant_loss_reliability
from scripts.solar_v11_features import new_physics_features
from scripts.solar_weather_quality import clean_weather_frame, POLICY

WEATHER_VARIABLES=('temperature_2m','relative_humidity_2m','dew_point_2m','apparent_temperature',
    'precipitation','rain','snowfall','snow_depth','pressure_msl','surface_pressure',
    'cloud_cover','cloud_cover_low','cloud_cover_mid','cloud_cover_high',
    'wind_speed_10m','wind_direction_10m','wind_gusts_10m',
    'shortwave_radiation','direct_radiation','diffuse_radiation','direct_normal_irradiance')
RADIATION_VARIABLES=('shortwave_radiation','direct_radiation','diffuse_radiation','direct_normal_irradiance')
GEOMETRY=('latitude','longitude','year','year_day_sin','year_day_cos','hour_sin','hour_cos',
    'solar_elevation','solar_azimuth_sin','solar_azimuth_cos','clear_ghi')


def input_columns(columns):
    raw={f'{s}{lead}_{v}' for s in ('jma','gfs') for lead in (1,2) for v in WEATHER_VARIABLES}
    return [c for c in columns if c in raw or c in GEOMETRY or c.startswith(('history_','state_'))]


def thermal_radiation_derivative(ghi,temperature,wind):
    """For beta=.004, derivative >=.2 on GHI<=2000,T<=65,wind>=0."""
    return 1.-.004*(temperature-25.)-.008*ghi/(25.+6.84*wind)


class MonotonePhysicsExpert:
    weather_quality_policy=POLICY

    def __init__(self,spec,threads=1,maximum_rows=150000):
        self.spec,self.threads,self.maximum_rows=dict(spec),threads,maximum_rows

    def factor(self,X,plants):
        scale=np.array([self.scales.get(p,1.) for p in plants])
        history=X.history_raw_p99.to_numpy(dtype=float)
        relative=np.where(np.isfinite(history)&(history>0),np.clip(history/scale,.05,5.),1.)
        return scale*relative

    def matrix(self,X,plants,fitting=False):
        X=clean_weather_frame(X)
        out=X[input_columns(X.columns)].copy()
        # Every included GHI-dependent transform is nondecreasing in each
        # irradiance component on its documented physical validity interval.
        engineered=new_physics_features(X)
        selected=[f'gfs{lead}_v11_poa_{orientation}' for lead in (1,2)
            for orientation in ('east20','south20','south35','west20')]
        selected += [f'gfs{lead}_v11_thermal_radiation' for lead in (1,2)]
        out=pd.concat([out,engineered[selected]],axis=1)
        if fitting:self.fitted_plants=sorted(set(plants))
        for p in self.fitted_plants:out[f'plant_{p}']=(plants==p).astype('float32')
        if fitting:
            self.columns=[c for c in out if out[c].notna().any() and out[c].nunique(dropna=False)>1]
            self.radiation_columns=[c for c in self.columns if c.endswith(RADIATION_VARIABLES)
                or c in selected]
        return out.reindex(columns=self.columns).to_numpy(dtype='float32')

    def fit(self,X,y,plants,times):
        y=np.asarray(y,dtype=float);plants=np.asarray(plants)
        dates=pd.DatetimeIndex(pd.to_datetime(times,utc=True))
        if len(X)!=len(y) or len(y)!=len(plants) or len(dates)!=len(y):raise ValueError('Physics fitting rows differ')
        if not np.isfinite(y).all() or (y<0).any() or dates.hasnans:raise ValueError('Invalid physics fitting data')
        self.scales={}
        for p in sorted(set(plants)):
            positive=y[(plants==p)&(y>0)];self.scales[p]=float(np.quantile(positive,.99)) if len(positive) else 1.
        rows=plant_balanced_indices(np.arange(len(y)),plants,self.maximum_rows)
        factor=self.factor(X,plants);target=y/factor
        recency=np.exp2(-(dates.max()-dates).total_seconds().to_numpy()/86400./365.)
        scales=np.array([self.scales[p] for p in plants])
        totals=pd.Series((recency*y/scales)[rows]).groupby(plants[rows]).sum().to_dict()
        weights=np.array([recency[i]*(factor[i]/scales[i])/totals[plants[i]] if totals[plants[i]]>0 else 0. for i in rows])
        self.loss_reliability=plant_loss_reliability(plants,y,times)
        weights*=np.array([self.loss_reliability[p] for p in plants[rows]])
        if not weights.sum():weights=np.ones(len(rows))
        weights/=weights.mean()
        matrix=self.matrix(X.iloc[rows],plants[rows],True)
        constraints=dict(monotone_constraints=[int(c in self.radiation_columns) for c in self.columns],
            monotone_constraints_method=self.spec.get('constraint_method','basic')) if self.spec.get('monotone',True) else {}
        # LightGBM rejects monotonic constraints with regression_l1. Both
        # constrained and unconstrained controls therefore use the same Huber
        # surrogate and are selected by the unchanged actual macro WAPE.
        self.model=LGBMRegressor(objective='huber',alpha=self.spec.get('alpha',.9),
            n_estimators=self.spec.get('iterations',500),num_leaves=self.spec.get('leaves',31),
            learning_rate=.04,min_child_samples=self.spec.get('min_leaf',50),reg_lambda=10.,
            n_jobs=self.threads,verbosity=-1,random_state=20261206,**constraints)
        self.model.fit(matrix,target[rows],sample_weight=weights)
        self.training_rows,self.fitted_rows=len(y),len(rows)
        self.training_start,self.training_end=str(dates.min()),str(dates.max())
        return self

    def predict(self,X,plants):
        plants=np.asarray(plants)
        values=np.maximum(self.model.predict(self.matrix(X,plants))*self.factor(X,plants),0.)
        values[X.solar_elevation.to_numpy() < -6]=0.
        values[~np.isin(plants,list(self.scales))]=0.
        return values.astype('float32')
