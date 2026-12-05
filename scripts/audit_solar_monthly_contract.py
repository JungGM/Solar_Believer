"""Check whether a good overall profile masks a bad month; read-only audit."""
import numpy as np
import pandas as pd

from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT, REPORT, read


def main():
    f=pd.read_parquet(ROOT/"snapshot/dataset.parquet",columns=["scope_id","target_start","generation_raw"])
    solar=pd.read_parquet(ROOT/"features.parquet",columns=["solar_elevation"])
    if len(f)!=len(solar) or len(f)!=read(ROOT/"data_ready.json")["rows"]:
        raise ValueError("Frozen feature/label alignment changed")
    f["night_energy"]=np.where(solar.solar_elevation.to_numpy() < -6,f.generation_raw,0.)
    f=f.loc[f.generation_raw>0].copy()
    local=f.target_start.dt.tz_convert("Asia/Seoul")
    f["day"]=local.dt.floor("D")
    f["month"]=local.dt.year*12+local.dt.month
    f["hour"]=local.dt.hour
    f=f.sort_values(["scope_id","target_start"])
    group=f.groupby(["scope_id","day"],observed=True)
    delta=group.generation_raw.diff()
    f["increasing"]=np.where(delta.notna(),(delta>0).astype(float),np.nan)
    daily=f.groupby(["scope_id","day"],observed=True).agg(
        total=("generation_raw","sum"),maximum=("generation_raw","max"),last=("generation_raw","last"),
        hours=("generation_raw","size"),first_at=("target_start","min"),last_at=("target_start","max"),
        increasing_fraction=("increasing","mean"),month=("month","first")).reset_index()
    daily["one_hour_day"]=(daily.maximum/daily.total)>=.8
    daily["cumulative_eligible"]=(daily.hours>=5)&((daily.last_at-daily.first_at).dt.total_seconds()>=5*3600)
    daily["cumulative_day"]=daily.cumulative_eligible&(daily.increasing_fraction>=.8)&(daily["last"]>=.98*daily.maximum)
    monthly=f.groupby(["scope_id","month"],observed=True).agg(
        positive_days=("day","nunique"),positive_hours=("generation_raw","size"),
        energy=("generation_raw","sum"),night_energy=("night_energy","sum"))
    clock=f.groupby(["scope_id","month","hour"],observed=True).generation_raw.sum()
    monthly["peak_clock_share"]=clock.groupby(level=[0,1]).max()/monthly.energy
    monthly["one_hour_day_fraction"]=daily.groupby(["scope_id","month"],observed=True).one_hour_day.mean()
    monthly["cumulative_eligible_days"]=daily.groupby(["scope_id","month"],observed=True).cumulative_eligible.sum()
    monthly["cumulative_days"]=daily.groupby(["scope_id","month"],observed=True).cumulative_day.sum()
    monthly["cumulative_fraction"]=monthly.cumulative_days/monthly.cumulative_eligible_days.where(monthly.cumulative_eligible_days>0)
    monthly["night_share"]=monthly.night_energy/monthly.energy
    peak=monthly.energy.groupby(level=0).max().to_dict()
    monthly=monthly.reset_index()
    monthly["relative_to_own_peak_month"]=monthly.energy/ monthly.scope_id.map(peak)
    monthly["persistent_clock_concentration"]=(monthly.positive_days>=7)&(monthly.peak_clock_share>=.8)
    monthly["persistent_one_hour_days"]=(monthly.positive_days>=7)&(monthly.one_hour_day_fraction>=.9)
    monthly["persistent_cumulative_pattern"]=(monthly.cumulative_eligible_days>=14)&(monthly.cumulative_fraction>=.9)
    monthly["material_night_pattern"]=(monthly.positive_days>=14)&(monthly.night_share>.2)&(monthly.relative_to_own_peak_month>=.02)
    flags=["persistent_clock_concentration","persistent_one_hour_days","persistent_cumulative_pattern","material_night_pattern"]
    flagged=monthly.loc[monthly[flags].any(axis=1)].copy()
    flagged["month_label"]=flagged.month.map(lambda v:f"{(v-1)//12:04d}-{(v-1)%12+1:02d}")
    save_json(REPORT/"monthly_time_contract_audit.json",dict(
        source_snapshot_sha256=read(ROOT/"snapshot/snapshot.json")["sha256"],
        source_data_modified=False,training_inputs_modified=False,primary_population_changed=False,
        positive_plant_months=len(monthly),flagged_plant_months=len(flagged),
        thresholds=dict(minimum_positive_days=7,clock_share=.8,one_hour_day_fraction=.9,
            cumulative_eligible_days=14,cumulative_fraction=.9,night_positive_days=14,
            night_energy_share=.2,night_minimum_relative_to_own_peak_month=.02),
        review_cases=flagged.replace({np.nan:None}).to_dict(orient="records")))
    print(dict(positive_plant_months=len(monthly),flagged_plant_months=len(flagged),
        flagged_scopes=flagged.scope_id.unique().tolist()))


if __name__=="__main__":
    main()
