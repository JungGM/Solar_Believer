"""Feature-only weather bounds; raw DB, labels and old model inputs stay intact."""
import re

import numpy as np
import pandas as pd


BOUNDS=dict(temperature_2m=(-80.,65.),relative_humidity_2m=(0.,100.),
    cloud_cover=(0.,100.),cloud_cover_low=(0.,100.),cloud_cover_mid=(0.,100.),cloud_cover_high=(0.,100.),
    wind_speed_10m=(0.,120.),shortwave_radiation=(0.,2000.),direct_radiation=(0.,2000.),
    diffuse_radiation=(0.,2000.),direct_normal_irradiance=(0.,2000.),precipitation=(0.,1000.),snow_depth=(0.,20.))
POLICY='physical_bounds_mild_overshoot_v1'


def clean_values(values,variable):
    values=np.asarray(values)
    if not np.issubdtype(values.dtype,np.floating):
        values=values.astype(float)
    result=values.copy()
    low,high=BOUNDS[variable];finite=np.isfinite(values)
    outside=finite&((values<low)|(values>high))
    tolerance=1.000001 if variable.startswith('cloud_cover') or variable=='relative_humidity_2m' else (
        .100001 if variable in ('precipitation','wind_speed_10m','shortwave_radiation','direct_radiation',
                              'diffuse_radiation','direct_normal_irradiance') else 0.)
    # Positive precipitation/radiation extremes are never repaired as rounding.
    upper=high+tolerance if variable.startswith('cloud_cover') or variable=='relative_humidity_2m' else high
    clipped=outside&(values>=low-tolerance)&(values<=upper)
    invalid=(outside&~clipped)|np.isinf(values)
    result[clipped]=np.clip(values[clipped],low,high)
    result[invalid]=np.nan
    return result,clipped,invalid


def clean_weather_frame(X):
    updates={};changed=np.zeros(len(X),dtype=bool)
    provider_changed={key:np.zeros(len(X),dtype=bool) for key in ('jma','gfs')}
    for name in X:
        match=re.fullmatch(r'(?:jma|gfs)[12]_(?:past[13]h_)?(.+)',name)
        if match is None or match[1] not in BOUNDS:
            continue
        values,clipped,invalid=clean_values(X[name].to_numpy(),match[1])
        updates[name]=values
        for kind,flags in (('clipped',clipped),('invalid',invalid)):
            key=f'forecast_qc_{name}_{kind}'
            if key in X:
                flags|=X[key].to_numpy()==1
            updates[key]=flags.astype('uint8')
        changed|=clipped|invalid
        provider_changed[name[:3]]|=clipped|invalid
    # Cross-provider summaries were calculated before this transform. Remove
    # their stale cells instead of retaining values derived from a bad input.
    for name in X:
        mask=(changed if name.startswith('nwp_') else provider_changed['gfs'] if name.startswith('revision_gfs_')
              else provider_changed['jma'] if name.startswith('revision_') else None)
        if mask is not None:
            values=X[name].to_numpy(dtype=float,copy=True);values[mask]=np.nan;updates[name]=values
    updates['forecast_qc_any_adjusted']=changed.astype('uint8')
    base=X.drop(columns=[name for name in updates if name in X])
    result=pd.concat([base,pd.DataFrame(updates,index=X.index)],axis=1)
    return result[list(X)+[name for name in updates if name not in X]]


def clean_forecast_cube(values,channels):
    result=np.asarray(values).copy()
    for i,name in enumerate(channels):
        variable=name.split('_',1)[1]
        if variable in BOUNDS:
            result[:,:,i]=clean_values(result[:,:,i],variable)[0]
    return result
