import numpy as np
import pandas as pd
import pvlib

from scripts.solar_generation_qc import inspect_generation


def normal(days=40):
    times=pd.date_range("2025-05-01",periods=days*24,freq="h",tz="Asia/Seoul")
    elevation=pvlib.solarposition.get_solarposition(times+pd.Timedelta(minutes=30),35.,127.).elevation.to_numpy()
    return pd.DataFrame(dict(scope_id="P",name="PV",source="test",location_id="L",latitude=35.,longitude=127.,
        target_start=times,generation_raw=np.maximum(elevation,0.)))


def test_single_positive_hour_is_excluded_without_a_minimum_sample_escape():
    f=normal(2)
    f.generation_raw=0.
    f.loc[11,"generation_raw"]=100.
    table,rows=inspect_generation(f)
    assert table.excluded.iloc[0]
    assert "one_clock_hour_energy_concentration" in table.reasons.iloc[0]
    assert not rows.training_allowed.any()


def test_daily_aggregate_with_varying_report_hour_is_excluded():
    f=normal(10)
    f.generation_raw=0.
    for day in range(10):
        f.loc[day*24+10+day%5,"generation_raw"]=100.
    table,_=inspect_generation(f)
    assert table.peak_clock_hour_share.iloc[0]<.8
    assert table.excluded.iloc[0]
    assert "daily_one_hour_reporting_pattern" in table.reasons.iloc[0]


def test_normal_solar_curve_passes_and_zero_only_is_separate_operational_hold():
    f=normal()
    table,rows=inspect_generation(f)
    assert not table.excluded.iloc[0] and rows.training_allowed.all()
    f.generation_raw=0.
    table,rows=inspect_generation(f)
    assert table.zero_only.iloc[0] and table.excluded.iloc[0]
    assert table.reasons.iloc[0]==["zero_only_no_operational_response_hold"]


def test_cumulative_counter_pattern_is_quarantined_instead_of_differenced():
    f=normal(20)
    hour=f.target_start.dt.hour
    f.generation_raw=np.where(hour.between(8,16),hour-7.,0.)
    table,rows=inspect_generation(f)
    assert "cumulative_meter_pattern_quarantine" in table.reasons.iloc[0]
    assert not rows.training_allowed.any()


def test_isolated_extreme_row_does_not_discard_an_otherwise_normal_plant():
    f=normal(60)
    index=30*24+12
    f.loc[index,"generation_raw"]=100000.
    table,rows=inspect_generation(f)
    assert rows.row_reason.iloc[index]=="isolated_extreme_spike_quarantine"
    assert not rows.training_allowed.iloc[index]
    assert not table.excluded.iloc[0]
    assert rows.training_allowed.sum()==len(f)-1


def test_conflicting_duplicate_labels_are_not_chosen_arbitrarily():
    f=normal()
    duplicate=f.iloc[[10]].copy()
    duplicate.generation_raw=999.
    f=pd.concat([f,duplicate],ignore_index=True)
    _,rows=inspect_generation(f)
    assert (rows.row_reason=="duplicate_generation_key").sum()==2


def test_previously_unresolved_contract_is_not_readmitted_by_dilution():
    table,rows=inspect_generation(normal(),previous_exclusions=["P"])
    assert table.excluded.iloc[0]
    assert "prior_hourly_contract_failure_preserved" in table.reasons.iloc[0]
    assert not rows.training_allowed.any()


def test_bad_month_cannot_be_hidden_by_years_of_normal_generation():
    f=normal(730)
    h=f.target_start.dt.hour
    month=f.target_start.dt.strftime("%Y-%m")
    bad=(month=="2025-11") & h.between(19,20)
    f.loc[bad,"generation_raw"]=100.
    table,rows=inspect_generation(f)
    assert table.solar_night_energy_fraction.iloc[0]<.10
    assert "monthly_generation_time_contract_unresolved" in table.reasons.iloc[0]
    assert table.monthly_time_contract_failures.iloc[0][0]["month"]=="2025-11"
    assert not rows.training_allowed.any()


def test_monthly_one_hour_dump_is_excluded_even_if_full_history_is_normal():
    f=normal(400)
    bad=f.target_start.dt.strftime("%Y-%m")=="2025-07"
    f.loc[bad,"generation_raw"]=np.where(f.loc[bad,"target_start"].dt.hour==11,100.,0.)
    table,rows=inspect_generation(f)
    assert table.peak_clock_hour_share.iloc[0]<.8
    assert table.one_hour_day_fraction.iloc[0]<.9
    assert table.excluded.iloc[0] and not rows.training_allowed.any()
    assert "daily_one_hour" in table.monthly_time_contract_failures.iloc[0][0]["failures"]
