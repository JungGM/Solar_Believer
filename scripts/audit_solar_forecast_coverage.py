"""Audit weather availability on every frozen, QC-approved training observation."""
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT, REPORT, read


def main():
    manifest=read(ROOT/"snapshot/snapshot.json")
    ready=read(ROOT/"data_ready.json")
    if not ready.get("strict_generation_qc_passed") or ready["snapshot_sha256"]!=manifest["sha256"]:
        raise ValueError("Source QC not finalized")
    labels=pd.read_parquet(ROOT/"snapshot/dataset.parquet",columns=["scope_id","target_start"])
    if set(labels.scope_id)&set(manifest["source_quality_exclusions"]):
        raise ValueError("Source-QC excluded plant in coverage audit")
    columns=[f"{source}{lead}_{variable}" for source in ("jma","gfs") for lead in (1,2)
        for variable in ("temperature_2m","cloud_cover","wind_speed_10m","shortwave_radiation","direct_radiation","diffuse_radiation")]
    parts=[]
    offset=0
    for batch in pq.ParquetFile(ROOT/"features.parquet").iter_batches(batch_size=32768,columns=columns):
        X=batch.to_pandas()
        own=labels.iloc[offset:offset+len(X)].reset_index(drop=True)
        offset+=len(X)
        own["year"]=own.target_start.dt.tz_convert("Asia/Seoul").dt.year
        own["rows"]=1
        for source in ("jma","gfs"):
            for lead in (1,2):
                prefix=f"{source}{lead}_"
                core=[prefix+c for c in ("temperature_2m","cloud_cover","wind_speed_10m")]
                own[prefix+"core_available_rows"]=X[core].notna().all(axis=1).astype(int)
                for variable in ("shortwave_radiation","direct_radiation","diffuse_radiation"):
                    own[prefix+variable+"_available_rows"]=X[prefix+variable].notna().astype(int)
                own[prefix+"ghi_known_zero_rows"]=(X[prefix+"shortwave_radiation"].notna()&X[prefix+"shortwave_radiation"].eq(0)).astype(int)
        own["both24_core_available_rows"]=(own.jma1_core_available_rows&own.gfs1_core_available_rows).astype(int)
        counts=[c for c in own if c.endswith("_rows") or c=="rows"]
        part=own.groupby(["scope_id","year"]).agg(first_actual=("target_start","min"),last_actual=("target_start","max"),
            **{c:(c,"sum") for c in counts})
        parts.append(part)
    if offset!=len(labels) or offset!=ready["rows"]:
        raise ValueError("Weather/label row alignment changed")
    combined=pd.concat(parts)
    counts=[c for c in combined if c.endswith("_rows") or c=="rows"]
    annual=combined.groupby(level=[0,1]).agg(dict(first_actual="min",last_actual="max",**{c:"sum" for c in counts})).reset_index()
    overall=annual.groupby("scope_id").agg(dict(first_actual="min",last_actual="max",**{c:"sum" for c in counts})).reset_index()
    inventory=pd.read_csv("docs/reports/generation_quality_v10/plant_inventory.csv")
    for table,name in ((annual,"training_forecast_coverage_by_plant_year.csv"),(overall,"training_forecast_coverage_by_plant.csv")):
        for column in counts:
            if column!="rows":
                table[column.removesuffix("_rows")+"_pct"]=100*table[column]/table.rows
        table=table.merge(inventory[["scope_id","name","positive_days","missing_hours_inside_recorded_span","maximum_gap_hours"]],
            on="scope_id",validate="many_to_one")
        table.to_csv(REPORT/name,index=False,encoding="utf-8-sig")
    sums=overall[counts].sum().to_dict()
    save_json(REPORT/"training_forecast_coverage_summary.json",dict(snapshot_sha256=manifest["sha256"],rows=offset,
        plants=labels.scope_id.nunique(),all_qc_passed_rows_checked=True,source_data_modified=False,counts=sums,
        missing_values_not_relabelled_as_zero=True,
        coverage_definitions="Core=temperature/cloud/wind all present. Radiation=each forecast component present; known 0 retained separately.",
        availability_is_value_presence_not_verified_historical_delivery=True))
    print(dict(stage="full_training_forecast_coverage_audited",rows=offset,plants=labels.scope_id.nunique(),counts=sums),flush=True)


if __name__=="__main__":
    main()
