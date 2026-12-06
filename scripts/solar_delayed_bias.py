"""Stateless delayed forecast-error calibration with explicit label arrival.

Only historical paired forecasts/actuals whose hourly interval ended at least
96 hours before a query can affect its coefficient. Future labels in an
offline bank cannot affect an earlier query.
"""
import numpy as np
import pandas as pd

HOUR_NS=3_600_000_000_000


class DelayedBiasBank:
    def __init__(self,plants,target_starts,predictions,actuals,lag_hours=96):
        plants=np.asarray(plants,dtype=str);p=np.asarray(predictions,dtype=float);y=np.asarray(actuals,dtype=float)
        times=pd.DatetimeIndex(pd.to_datetime(target_starts,utc=True)).asi8
        if any(len(v)!=len(plants) for v in (times,p,y)):raise ValueError('Bias history rows differ')
        if not np.isfinite(p).all() or not np.isfinite(y).all() or (p<0).any() or (y<0).any():
            raise ValueError('Invalid paired bias history')
        if pd.DatetimeIndex(pd.to_datetime(target_starts,utc=True)).hasnans or lag_hours<96:
            raise ValueError('Invalid history time or forecast-error availability lag')
        self.lag_hours=lag_hours;self.groups={}
        for plant in sorted(set(plants)):
            rows=np.flatnonzero(plants==plant);rows=rows[np.argsort(times[rows],kind='stable')]
            t=times[rows]
            if (np.diff(t)<=0).any():raise ValueError('Duplicate or unordered plant forecast intervals')
            informative=((p[rows]>0)|(y[rows]>0)).astype(float)
            def prefix(v):return np.r_[0.,np.cumsum(v,dtype=float)]
            self.groups[plant]=(t,t+(lag_hours+1)*HOUR_NS,prefix(p[rows]),prefix(y[rows]),prefix(informative))

    def coefficients(self,plants,target_starts,window_days=30,prior_hours=72.,bounds=(.5,1.5)):
        plants=np.asarray(plants,dtype=str);times=pd.DatetimeIndex(pd.to_datetime(target_starts,utc=True))
        if len(plants)!=len(times) or times.hasnans:raise ValueError('Invalid bias query rows')
        if window_days<=0 or prior_hours<=0 or not 0<bounds[0]<=1<=bounds[1]:
            raise ValueError('Invalid delayed bias configuration')
        query=times.asi8;factor=np.ones(len(plants));counts=np.zeros(len(plants))
        for plant in sorted(set(plants)):
            if plant not in self.groups:continue
            own=np.flatnonzero(plants==plant)
            t,available,sp,sy,sn=self.groups[plant]
            hi=np.searchsorted(available,query[own],side='right')
            lo=np.searchsorted(t,query[own]-(self.lag_hours+window_days*24)*HOUR_NS,side='left')
            # A window can be empty even if a future record exists in the bank.
            lo=np.minimum(lo,hi)
            total_p=sp[hi]-sp[lo];total_y=sy[hi]-sy[lo];n=sn[hi]-sn[lo]
            known=(total_p>0)&(n>0)
            ratio=np.ones(len(own));ratio[known]=total_y[known]/total_p[known]
            strength=n/(n+prior_hours)
            factor[own]=np.clip(1.+strength*(ratio-1.),*bounds)
            counts[own]=n
        return factor,counts

    def correct(self,plants,target_starts,predictions,**kwargs):
        values=np.asarray(predictions,dtype=float)
        factor,counts=self.coefficients(plants,target_starts,**kwargs)
        if values.shape!=factor.shape or not np.isfinite(values).all() or (values<0).any():
            raise ValueError('Invalid base forecast values')
        return values*factor,dict(coefficients=factor,informative_past_hours=counts)
