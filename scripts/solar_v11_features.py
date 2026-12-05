"""New, row-local physics hypotheses for Ver11; no generation labels are read.

Plane-of-array values use hypothetical orientations, not verified plant metadata.
Missing forecast components remain missing, including all historical JMA GHI.
"""
import numpy as np
import pandas as pd


def known_calendar_features(X):
    """Recover the already-known local date from the frozen calendar encoding."""
    year=X.year.to_numpy(dtype=int)
    phase=np.mod(np.arctan2(X.year_day_sin.to_numpy(),X.year_day_cos.to_numpy()),2*np.pi)
    day_float=phase*365.2425/(2*np.pi)
    first=np.rint(day_float).astype(int)
    second=np.rint(day_float+365.2425).astype(int)
    leap=((year%4==0)&((year%100!=0)|(year%400==0))).astype(int)
    use_second=(second<=365+leap)&(abs(day_float+365.2425-second)<abs(day_float-first))
    day=np.where(use_second,second,first)
    residual=np.where(use_second,abs(day_float+365.2425-second),abs(day_float-first))
    if ((day<1)|(day>365+leap)|(residual>.01)).any():
        raise ValueError("Invalid known calendar encoding")
    values=np.empty((len(X),3),dtype="float32")
    for own_year in np.unique(year):
        own=year==own_year
        days=366 if int(own_year)%4==0 and (int(own_year)%100!=0 or int(own_year)%400==0) else 365
        weekday=pd.date_range(f"{own_year}-01-01",periods=days).dayofweek.to_numpy()
        lookup=np.column_stack([np.sin(2*np.pi*weekday/7),np.cos(2*np.pi*weekday/7),weekday>=5])
        values[own]=lookup[day[own]-1]
    return pd.DataFrame(values,index=X.index,columns=["calendar_weekday_sin","calendar_weekday_cos","calendar_weekend"])


def new_physics_features(X):
    extra = {}
    elevation = np.radians(X.solar_elevation)
    sin_e, cos_e = np.sin(elevation), np.cos(elevation)
    az_sin, az_cos = X.solar_azimuth_sin, X.solar_azimuth_cos
    clear = X.clear_ghi.clip(lower=30)
    for lead in (1, 2):
        prefix = f"gfs{lead}_"
        ghi = X[prefix+"shortwave_radiation"]
        dhi = X[prefix+"diffuse_radiation"]
        dni = X[prefix+"direct_normal_irradiance"]
        temperature = X[prefix+"temperature_2m"]
        wind = X[prefix+"wind_speed_10m"].clip(lower=0)
        # scripts/collect_open_meteo.py explicitly requests wind_speed_unit=ms.
        # 10 m wind is only a cooling proxy, not calibrated module-height wind.
        wind_ms = wind
        cell = temperature + ghi/(25. + 6.84*wind_ms)
        extra[prefix+"v11_cell_temperature_wind"] = cell
        extra[prefix+"v11_thermal_efficiency"] = 1-.004*(cell-25)
        extra[prefix+"v11_thermal_radiation"] = ghi*(1-.004*(cell-25))/1000
        extra[prefix+"v11_direct_diffuse_balance"] = (ghi-dhi)/ghi.clip(lower=20)
        extra[prefix+"v11_radiation_closure"] = (dni*sin_e+dhi-ghi)/clear
        extra[prefix+"v11_sun_cloud_sensitivity"] = (ghi/clear)*sin_e
        for label, tilt, azimuth in (("east20", 20., 90.), ("south20", 20., 180.),
                                      ("south35", 35., 180.), ("west20", 20., 270.)):
            beta, gamma = np.radians(tilt), np.radians(azimuth)
            projection = (sin_e*np.cos(beta)+cos_e*np.sin(beta)*
                          (az_cos*np.cos(gamma)+az_sin*np.sin(gamma))).clip(lower=0)
            poa = dni*projection + dhi*(1+np.cos(beta))/2 + .2*ghi*(1-np.cos(beta))/2
            extra[prefix+"v11_poa_"+label] = poa.where(X.solar_elevation > 0)/1000
            poa_cell = temperature+poa/(25.+6.84*wind_ms)
            extra[prefix+"v11_poa_thermal_"+label] = (poa*(1-.004*(poa_cell-25))).where(X.solar_elevation > 0)/1000
        extra[prefix+"v11_poa_east_west_difference"] = extra[prefix+"v11_poa_east20"]-extra[prefix+"v11_poa_west20"]
        for source in ("jma", "gfs"):
            p = f"{source}{lead}_"
            low, mid, high = [X[p+"cloud_cover_"+layer]/100 for layer in ("low", "mid", "high")]
            extra[p+"v11_layer_transmittance"] = (1-.85*low**2)*(1-.55*mid**2)*(1-.25*high**2)
            extra[p+"v11_layer_radiation_proxy"] = clear*extra[p+"v11_layer_transmittance"]/1000
    extra["v11_poa_lead_disagreement"] = extra["gfs1_v11_poa_south20"]-extra["gfs2_v11_poa_south20"]
    extra["v11_thermal_lead_disagreement"] = extra["gfs1_v11_thermal_radiation"]-extra["gfs2_v11_thermal_radiation"]
    for source in ("jma","gfs"):
        for variable in ("temperature_2m","cloud_cover","wind_speed_10m","shortwave_radiation",
                         "direct_radiation","diffuse_radiation","direct_normal_irradiance"):
            first,second=f"{source}1_{variable}",f"{source}2_{variable}"
            if first not in X or second not in X:
                continue
            best=X[first].combine_first(X[second])
            extra[f"{source}_v11_best_{variable}"]=best
            extra[f"{source}_v11_best_{variable}_uses48h"]=pd.Series(
                np.where(X[first].notna(),0.,np.where(X[second].notna(),1.,np.nan)),index=X.index)
    return pd.DataFrame(extra, index=X.index).replace([np.inf, -np.inf], np.nan).astype("float32")
