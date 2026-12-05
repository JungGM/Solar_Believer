"""Reproducible source-time QC and plant coverage audit for the fresh snapshot."""
import json

import numpy as np
import pandas as pd

from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT,REPORT,read
from scripts.solar_validation import quality_inventory


def main():
    f=pd.read_parquet(ROOT/"snapshot/dataset.parquet")
    quality=quality_inventory(f)
    invalid=int((~np.isfinite(f.generation_raw)|(f.generation_raw<0)).sum())
    duplicated=int(f.duplicated(["scope_id","target_start"]).sum())
    result=dict(rows=len(f),plants=f.scope_id.nunique(),invalid_rows=invalid,duplicate_keys=duplicated,
        new_bad_plants=quality[quality.excluded].to_dict(orient="records"),per_plant=quality.to_dict(orient="records"),
        rule="Original QC: >=90 percent energy at 23h and >=3 positive hours; or >10 percent solar-night energy and >=30 positive hours")
    save_json(REPORT/"fresh_quality_audit.json",result)
    if invalid or duplicated or quality.excluded.any():
        raise ValueError("Fresh snapshot fails the original source-quality contract")
    local=f.target_start.dt.tz_convert("Asia/Seoul")
    base=f.assign(local_time=local,day=local.dt.strftime("%Y-%m-%d"),year=local.dt.year)
    periods=base.groupby("scope_id").agg(source=("source","first"),name=("name","first"),
        location_id=("location_id","first"),first_actual=("local_time","min"),last_actual=("local_time","max"),
        actual_rows=("target_start","size"),days_with_any_actual=("day","nunique"))
    annual=base.groupby(["scope_id","year"]).size().unstack(fill_value=0).add_prefix("actual_rows_")
    periods=periods.join(annual)
    missing={}
    for model in ("jma","gfs"):
        for lead in (1,2):
            p=f"{model}{lead}_"
            for v in ("temperature_2m","cloud_cover","shortwave_radiation"):
                missing[p+v+"_nonnull_fraction"]=f[p+v].notna().groupby(f.scope_id).mean()
    periods=periods.join(pd.DataFrame(missing)).reset_index()
    periods.to_csv(REPORT/"plant_input_coverage.csv",index=False,encoding="utf-8-sig")
    save_json(REPORT/"plant_input_coverage.json",dict(plants=json.loads(periods.to_json(orient="records",date_format="iso")),
        training_start="2022-01-01",training_end="2026-10-31",rows=len(f),
        nonnull_forecast_is_not_proof_of_historical_availability=True,
        row_weather_years=json.loads(base.groupby("year").agg(rows=("scope_id","size"),
            jma_temperature_nonnull=("jma1_temperature_2m","count"),gfs_radiation_nonnull=("gfs1_shortwave_radiation","count"))
            .reset_index().to_json(orient="records")),source_snapshot=read(ROOT/"snapshot/snapshot.json")["sha256"]))
    print(dict(rows=len(f),plants=f.scope_id.nunique(),source_qc_passed=True),flush=True)


if __name__=="__main__":
    main()
