"""Inspect positive training history on the unchanged primary evaluation cohort."""
import pandas as pd

from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT, REPORT


def main():
    f=pd.read_parquet(ROOT/"snapshot/dataset.parquet",columns=["scope_id","target_start","generation_raw"])
    reference=pd.read_parquet(ROOT/"benchmark_reference.parquet")
    reference=reference.loc[reference.evaluation_eligible]
    records=[]
    for start in pd.date_range("2026-01-01","2026-10-01",freq="QS",tz="Asia/Seoul"):
        end=min(start+pd.DateOffset(months=3),pd.Timestamp("2026-11-01",tz="Asia/Seoul"))
        cohort=reference.loc[(reference.target_start>=start)&(reference.target_start<end)]
        train=f.loc[f.target_start<start-pd.Timedelta(hours=96)].copy()
        train["day"]=train.target_start.dt.tz_convert("Asia/Seoul").dt.date
        hours=train.groupby(["scope_id","day"]).target_start.nunique()
        observed=hours[hours>=18].groupby(level=0).size().to_dict()
        positive=train.loc[train.generation_raw>0]
        positive_days=positive.groupby("scope_id").day.nunique().to_dict()
        positive_energy=positive.groupby("scope_id").generation_raw.sum().to_dict()
        last_positive=positive.groupby("scope_id").target_start.max().to_dict()
        for plant,own in cohort.groupby("scope_id"):
            records.append(dict(scope_id=plant,quarter_start=start,scored_rows=len(own),
                observed_days_before_training_cut=int(observed.get(plant,0)),
                positive_days_before_training_cut=int(positive_days.get(plant,0)),
                positive_energy_before_training_cut=float(positive_energy.get(plant,0)),
                last_positive_before_training_cut=last_positive.get(plant),
                has_no_positive_training_history=not positive_energy.get(plant,0)>0,
                fewer_than_90_positive_training_days=positive_days.get(plant,0)<90))
    bad=[r for r in records if r["has_no_positive_training_history"]]
    short=[r for r in records if r["fewer_than_90_positive_training_days"]]
    save_json(REPORT/"evaluation_history_sufficiency_audit.json",dict(
        primary_population_changed=False,scored_rows=len(reference),training_embargo_hours=96,
        original_policy="90 observed days with >=18 records/day before 48h embargo; fixed benchmark flags retained",
        zero_positive_training_history_cases=bad,fewer_than_90_positive_training_days_cases=short,
        all_plant_quarters=records))
    print(dict(scored_rows=len(reference),plant_quarters=len(records),
        zero_positive_training_history_cases=len(bad),fewer_than_90_positive_training_days_cases=len(short)))


if __name__=="__main__":
    main()
