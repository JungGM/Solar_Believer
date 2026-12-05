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
    lines=["# 정상 전체 학습 자료의 예보 가용성","",
        f"2022-01-01~2026-10-31의 {labels.scope_id.nunique()}개 발전소 {offset:,}행을 전부 대조했다. 원자료와 학습 정답은 수정하지 않았다.","",
        "| 입력 | 24시간 리드 가용 행 | 48시간 리드 가용 행 |","|---|---:|---:|"]
    for label,field in (("JMA 기온·구름·풍속 동시 존재","jma"),("GFS 기온·구름·풍속 동시 존재","gfs")):
        lines.append(f"| {label} | {sums[field+'1_core_available_rows']:,} | {sums[field+'2_core_available_rows']:,} |")
    for field in ("jma","gfs"):
        lines.append(f"| {field.upper()} 단파 일사 | {sums[field+'1_shortwave_radiation_available_rows']:,} | {sums[field+'2_shortwave_radiation_available_rows']:,} |")
    lines += ["","JMA 단파·직달·산란 일사는 전 기간 결측이다. GFS의 실제 일사 0과 결측은 구분한다. 트리의 결측 처리, RF의 과거 학습 중앙값과 결측 표시, 신경망의 과거 학습 평균과 결측 표시를 사용하며 미래 값으로 보완하지 않는다.","",
        "| 연도 | 학습 행 | GFS 24시간 단파 일사 존재 비율 |","|---|---:|---:|"]
    yearly=annual.groupby("year")[["rows","gfs1_shortwave_radiation_available_rows"]].sum()
    for year,row in yearly.iterrows():
        lines.append(f"| {year} | {int(row['rows']):,} | {100*row.gfs1_shortwave_radiation_available_rows/row['rows']:.2f}% |")
    lines += ["","발전소별 실측 시작·종료·결측 구간과 예보 존재 비율은 training_forecast_coverage_by_plant.csv 및 by_plant_year.csv를 따른다. 해당 CSV의 시간은 UTC이며 한국 시각은 9시간을 더한다.","",
        "존재 여부가 당시 실제 발행·전달 시각을 인증하지는 않는다. 같은 목표에 대한 24/48시간 고정 리드 비교이며 하나의 검증된 발행 시각으로부터 나온 예보 궤적이라고 표시하지 않는다.",""]
    (REPORT/"TRAINING_FORECAST_COVERAGE.md").write_text("\n".join(lines),encoding="utf8")


if __name__=="__main__":
    main()
