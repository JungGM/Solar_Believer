"""Source-only generation QC; never uses predictions or forecast errors."""
import numpy as np
import pandas as pd


POLICY=dict(clock_hour_energy_share=.80,daily_dominant_hour_energy_share=.80,
    fraction_of_positive_days_dominated_by_one_hour=.90,solar_night_elevation_deg=-6.,
    maximum_solar_night_energy_fraction=.10,minimum_positive_rows_for_concentration=1,
    isolated_spike_p99_multiple=8.,isolated_spike_neighbor_multiple=8.,
    spike_minimum_positive_days=30,cumulative_minimum_days=14,cumulative_day_fraction=.90,
    monthly_minimum_positive_days=14,monthly_concentration_minimum_positive_days=7,
    monthly_maximum_night_energy_fraction=.20,
    monthly_minimum_energy_relative_to_peak=.02)


def inspect_generation(frame,previous_exclusions=()):
    """Return plant inventory and per-row exclusion evidence in original order.

    A one-hour report is unsuitable for hourly PV learning even if its total is
    a legitimate daily aggregate. Numeric source data is never rewritten.
    Statistical scale shifts alone are review flags, not automatic exclusions.
    """
    f=frame.reset_index(drop=True).copy()
    numeric=pd.to_numeric(f.generation_raw,errors="coerce")
    reason=np.full(len(f),"",dtype=object)
    reason[~np.isfinite(numeric) | (numeric<0)]="nonfinite_or_negative_generation"
    duplicate=f.duplicated(["scope_id","target_start"],keep=False)
    if duplicate.any():
        # Do not pick an arbitrary source value for an ambiguous hourly label.
        reason[duplicate]="duplicate_generation_key"
    local=pd.to_datetime(f.target_start,utc=True).dt.tz_convert("Asia/Seoul")
    f["day"],f["hour"],f["numeric"]=local.dt.normalize(),local.dt.hour,numeric
    f["row_id"]=np.arange(len(f))
    f["solar_elevation"]=np.nan
    import pvlib
    midpoint=pd.to_datetime(f.target_start,utc=True)+pd.Timedelta(minutes=30)
    for _,indices in f.groupby("location_id",sort=False).groups.items():
        first=f.loc[indices[0]]
        positions=pvlib.solarposition.get_solarposition(pd.DatetimeIndex(midpoint.loc[indices]),first.latitude,first.longitude)
        f.loc[indices,"solar_elevation"]=positions.elevation.to_numpy()
    # Flag only isolated, extreme excursions with surrounding measurements and
    # a substantial positive history. Large sustained regime changes stay review.
    for _,indices in f.groupby("scope_id",sort=False).groups.items():
        own=f.loc[indices].sort_values("target_start")
        good=own.loc[(reason[own.index]=="") & (own.numeric>0)]
        if good.day.nunique()<POLICY["spike_minimum_positive_days"]:
            continue
        q99=float(good.numeric.quantile(.99))
        series=own.set_index("target_start").numeric
        if not series.index.is_unique:
            continue
        index=series.index
        prior=series.reindex(index-pd.Timedelta(hours=1)).to_numpy()
        after=series.reindex(index+pd.Timedelta(hours=1)).to_numpy()
        neighbors=np.maximum(prior,after)
        candidate=(own.numeric.to_numpy()>q99*POLICY["isolated_spike_p99_multiple"]) & np.isfinite(neighbors) & (
            own.numeric.to_numpy()>np.maximum(neighbors,q99*.01)*POLICY["isolated_spike_neighbor_multiple"])
        selected=own.index[candidate & (reason[own.index]=="")]
        reason[selected]="isolated_extreme_spike_quarantine"
    valid=f.loc[reason==""].copy()
    inventory=[]
    for plant,original in f.groupby("scope_id",sort=True):
        own=valid.loc[valid.scope_id==plant].sort_values("target_start")
        rows=len(original)
        if own.empty:
            inventory.append(dict(scope_id=plant,name=original.name.iloc[0],source=original.source.iloc[0],
                raw_rows=rows,excluded=True,reasons=["no_valid_numeric_generation"],valid_numeric_rows=0))
            continue
        y=own.numeric
        total=float(y.sum())
        positives=own.loc[y>0]
        hourly=own.groupby("hour").numeric.sum().reindex(range(24),fill_value=0)
        clock_share=float(hourly.max()/total) if total>0 else 0.
        daily=own.groupby("day").numeric.agg(["sum","max"])
        positive_days=daily.loc[daily["sum"]>0]
        dominant=float((positive_days["max"]/positive_days["sum"]>=POLICY["daily_dominant_hour_energy_share"]).mean()) if len(positive_days) else 0.
        night=float(own.loc[own.solar_elevation<POLICY["solar_night_elevation_deg"],"numeric"].sum())
        night_share=night/total if total>0 else 0.
        cumulative_days=0
        eligible_cumulative_days=0
        cumulative_months={}
        for _,day in positives.groupby("day",sort=False):
            if len(day)<5 or day.hour.max()-day.hour.min()<5:
                continue
            eligible_cumulative_days+=1
            month=day.day.iloc[0].strftime("%Y-%m")
            counts=cumulative_months.setdefault(month,[0,0])
            counts[0]+=1
            differences=np.diff(day.numeric.to_numpy())
            # Strict increases distinguish a counter from a legitimate cap.
            if np.mean(differences>0)>=.8 and day.numeric.iloc[-1]>=.98*day.numeric.max():
                cumulative_days+=1
                counts[1]+=1
        cumulative_fraction=cumulative_days/eligible_cumulative_days if eligible_cumulative_days else 0.
        reasons=[]
        if total<=0:
            reasons.append("zero_only_no_operational_response_hold")
        if plant in set(previous_exclusions):
            reasons.append("prior_hourly_contract_failure_preserved")
        if total>0 and clock_share>=POLICY["clock_hour_energy_share"]:
            reasons.append("one_clock_hour_energy_concentration")
        if len(positive_days) and dominant>=POLICY["fraction_of_positive_days_dominated_by_one_hour"]:
            reasons.append("daily_one_hour_reporting_pattern")
        if night_share>POLICY["maximum_solar_night_energy_fraction"]:
            reasons.append("solar_night_generation_time_contract_unresolved")
        # A multi-year mean can hide a broken historical recording regime.
        # Quarantine the whole source, never shift or spread its labels.
        monthly_contract=[]
        month_key=own.day.dt.strftime("%Y-%m")
        month_energy=own.groupby(month_key).numeric.sum()
        peak_month=float(month_energy.max())
        for month,part in own.groupby(month_key,sort=True):
            energy=float(part.numeric.sum())
            days=int(part.loc[part.numeric>0,"day"].nunique())
            share=float(part.loc[part.solar_elevation<POLICY["solar_night_elevation_deg"],"numeric"].sum())/energy if energy>0 else 0.
            relative=energy/peak_month if peak_month>0 else 0.
            failures=[]
            if (days>=POLICY["monthly_minimum_positive_days"] and
                share>POLICY["monthly_maximum_night_energy_fraction"] and
                relative>=POLICY["monthly_minimum_energy_relative_to_peak"]):
                failures.append("solar_night")
            monthly_clock=float(part.groupby("hour").numeric.sum().max())/energy if energy>0 else 0.
            daily_part=part.groupby("day").numeric.agg(["sum","max"])
            daily_part=daily_part.loc[daily_part["sum"]>0]
            monthly_dominant=float((daily_part["max"]/daily_part["sum"]>=POLICY["daily_dominant_hour_energy_share"]).mean()) if days else 0.
            if days>=POLICY["monthly_concentration_minimum_positive_days"]:
                if monthly_clock>=POLICY["clock_hour_energy_share"]:
                    failures.append("one_clock_hour")
                if monthly_dominant>=POLICY["fraction_of_positive_days_dominated_by_one_hour"]:
                    failures.append("daily_one_hour")
            eligible_count,cumulative_count=cumulative_months.get(month,[0,0])
            if eligible_count>=POLICY["cumulative_minimum_days"] and cumulative_count/eligible_count>=POLICY["cumulative_day_fraction"]:
                failures.append("cumulative_counter")
            if failures:
                monthly_contract.append(dict(month=str(month),positive_days=days,
                    solar_night_energy_fraction=share,energy_relative_to_peak_month=relative,
                    peak_clock_share=monthly_clock,one_hour_day_fraction=monthly_dominant,failures=failures))
        if monthly_contract:
            reasons.append("monthly_generation_time_contract_unresolved")
        if eligible_cumulative_days>=POLICY["cumulative_minimum_days"] and cumulative_fraction>=POLICY["cumulative_day_fraction"]:
            reasons.append("cumulative_meter_pattern_quarantine")
        # Monthly shifts may be actual capacity changes. Record, do not invent a
        # unit conversion or remove them only because a model predicts poorly.
        monthly=positives.groupby(positives.day.dt.strftime("%Y-%m")).numeric.agg(["count",lambda s:s.quantile(.9)])
        monthly.columns=["count","p90"]
        monthly=monthly.loc[monthly["count"]>=24]
        ratios=monthly.p90/monthly.p90.shift(1)
        scale_changes=[dict(month=str(month),ratio=float(ratio)) for month,ratio in ratios.items()
            if np.isfinite(ratio) and (ratio>=4 or ratio<=.25)]
        gaps=own.target_start.diff().dt.total_seconds()/3600
        ordered=own.numeric.to_numpy()
        same=(np.r_[False,np.diff(ordered)==0]) & (ordered>0) & (gaps.fillna(0).to_numpy()==1)
        longest_positive_constant_run=0
        current=0
        for flag in same:
            current=current+1 if flag else 0
            longest_positive_constant_run=max(longest_positive_constant_run,current+1 if flag else 0)
        inventory.append(dict(scope_id=plant,name=str(original.name.iloc[0]),source=str(original.source.iloc[0]),
            raw_rows=rows,valid_numeric_rows=len(own),row_quarantine_count=int((reason[original.index]!="").sum()),
            first_actual=str(local.iloc[original.index].min()),last_actual=str(local.iloc[original.index].max()),
            positive_hours=len(positives),positive_days=len(positive_days),total_energy_raw=total,
            peak_clock_hour=int(hourly.idxmax()),peak_clock_hour_share=clock_share,
            one_hour_day_fraction=dominant,solar_night_energy_fraction=night_share,
            monthly_time_contract_failures=monthly_contract,
            cumulative_pattern_day_fraction=cumulative_fraction,cumulative_pattern_eligible_days=eligible_cumulative_days,
            missing_hours_inside_recorded_span=max(0,int((own.target_start.max()-own.target_start.min()).total_seconds()/3600)+1-own.target_start.nunique()),
            non_hourly_gap_count=int(((gaps>0)&(gaps!=1)).sum()),maximum_gap_hours=float(gaps.max()) if len(own)>1 else 0.,
            positive_p99=float(positives.numeric.quantile(.99)) if len(positives) else None,
            maximum_positive_constant_run_hours=longest_positive_constant_run,scale_changes_for_review=scale_changes,
            zero_only=total<=0,excluded=bool(reasons),reasons=reasons))
    table=pd.DataFrame(inventory)
    excluded=set(table.loc[table.excluded,"scope_id"])
    plant_excluded=f.scope_id.isin(excluded).to_numpy()
    row_table=f[["row_id","scope_id","target_start"]].copy()
    row_table["row_reason"]=reason
    row_table["plant_excluded"]=plant_excluded
    row_table["training_allowed"]=(reason=="") & ~plant_excluded
    return table,row_table
