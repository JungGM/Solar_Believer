"""Freeze and audit ALL mapped PV generation, preserving source DB unchanged."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.postgres_store import connect_postgres
from scripts.solar_dataset import save_json
from scripts.solar_generation_qc import POLICY,inspect_generation

ROOT=Path("artifacts/generation_quality_v10")
REPORT=Path("docs/reports/generation_quality_v10")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def freeze():
    original=read("artifacts/jma_gfs_history_v5/snapshot/snapshot.json")
    mapping=pd.DataFrame(original["mapping"]).drop_duplicates("scope_id")
    ROOT.mkdir(parents=True,exist_ok=True)
    path=ROOT/"all_generation.csv"
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET statement_timeout='5min'")
        stamp=conn.execute("SELECT now(),txid_current_snapshot()::text").fetchone()
        with path.open("wb") as stream,conn.cursor() as cursor:
            with cursor.copy("COPY (SELECT scope_id,observed_at AS target_start,values->>'generation_raw' AS generation_raw,"
                "source AS observation_source,collected_at FROM api_observations WHERE kind='generation' AND NOT is_demo "
                "AND scope_id=ANY(%s) AND observed_at>=%s AND observed_at<%s ORDER BY observed_at,scope_id) "
                "TO STDOUT WITH (FORMAT CSV,HEADER)",(
                    mapping.scope_id.tolist(),pd.Timestamp("2022-01-01",tz="Asia/Seoul").to_pydatetime(),
                    pd.Timestamp("2026-11-01",tz="Asia/Seoul").to_pydatetime())) as copy:
                for block in copy:
                    stream.write(block)
    f=pd.read_csv(path,dtype={"scope_id":"string"})
    f.target_start=pd.to_datetime(f.target_start,utc=True)
    f.collected_at=pd.to_datetime(f.collected_at,utc=True)
    f=f.merge(mapping,on="scope_id",validate="many_to_one")
    f=f.sort_values(["target_start","scope_id"]).reset_index(drop=True)
    f.to_parquet(ROOT/"raw_dataset.parquet",index=False)
    manifest=dict(start="2022-01-01T00:00:00+09:00",end_exclusive="2026-11-01T00:00:00+09:00",
        db_snapshot_at=str(stamp[0]),db_transaction_snapshot=stamp[1],rows=len(f),plants=f.scope_id.nunique(),
        mapping=original["mapping"],source_database_modified=False,
        csv_sha256=hashlib.file_digest(path.open("rb"),"sha256").hexdigest(),
        raw_sha256=hashlib.file_digest((ROOT/"raw_dataset.parquet").open("rb"),"sha256").hexdigest())
    save_json(ROOT/"snapshot.json",manifest)
    print(dict(stage="raw_snapshot",rows=len(f),plants=f.scope_id.nunique()),flush=True)
    return f,manifest


def plots(f,inventory,rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family":"Malgun Gothic","axes.unicode_minus":False,"font.size":10})
    destination=REPORT/"figures"
    destination.mkdir(exist_ok=True)
    values=pd.to_numeric(f.generation_raw,errors="coerce").clip(lower=0).fillna(0)
    hour=f.target_start.dt.tz_convert("Asia/Seoul").dt.hour
    profiles=pd.DataFrame(dict(scope_id=f.scope_id,hour=hour,value=values)).groupby(["scope_id","hour"]).value.sum().unstack(fill_value=0)
    profiles=profiles.div(profiles.sum(axis=1).replace(0,np.nan),axis=0).fillna(0)
    order=inventory.sort_values(["excluded","peak_clock_hour_share"],ascending=[False,False]).scope_id
    fig,ax=plt.subplots(figsize=(12,15))
    im=ax.imshow(profiles.reindex(order).to_numpy(),aspect="auto",cmap="magma",vmin=0,vmax=1)
    lookup=inventory.set_index("scope_id")
    ax.set_yticks(np.arange(len(order)),[str(lookup.loc[p,"name"])+( " [제외]" if lookup.loc[p,"excluded"] else "") for p in order],fontsize=6)
    ax.set_xticks(range(24))
    ax.set_xlabel("한국 시각")
    ax.set_title("전체 발전소 시간대별 발전량 비중 · 예측 오차를 사용하지 않은 원자료 점검")
    fig.colorbar(im,ax=ax,label="해당 시간대 발전량 / 발전소 전체 발전량",shrink=.5)
    fig.tight_layout()
    fig.savefig(destination/"all_plants_hourly_profile.png",dpi=180)
    plt.close(fig)
    bad=inventory.loc[inventory.excluded].sort_values("peak_clock_hour_share",ascending=False)
    normal=inventory.loc[~inventory.excluded & (inventory.positive_days>=90)].sort_values("positive_days",ascending=False)
    selections=[]
    # Include newly discovered midday concentration, a solar-night failure and
    # a normal curve. Selection is based on source diagnostics, not prediction.
    for p in ("komipo:d35c23c6063a3a500cf297d6","komipo:49bbe2bdd156d4086d89b31d"):
        if p in set(bad.scope_id):
            selections.append(p)
    selections += [p for p in bad.scope_id if p not in selections][:1]
    selections += normal.scope_id.head(1).tolist()
    fig,axes=plt.subplots(len(selections),2,figsize=(13,3*len(selections)),squeeze=False)
    for i,p in enumerate(selections):
        own=f.loc[f.scope_id==p].copy()
        own["value"]=pd.to_numeric(own.generation_raw,errors="coerce")
        own["local"]=own.target_start.dt.tz_convert("Asia/Seoul")
        positive=own.loc[own.value>0]
        origin=positive.local.iloc[0].normalize() if len(positive) else own.local.iloc[0].normalize()
        segment=own.loc[(own.local>=origin)&(own.local<origin+pd.Timedelta(days=7))]
        label=str(lookup.loc[p,"name"])
        axes[i,0].bar(range(24),profiles.loc[p].reindex(range(24),fill_value=0),color="#dc5b4b" if lookup.loc[p,"excluded"] else "#238b8d")
        axes[i,0].set(title=label+" · 전체 기간 시간대 비중",xlabel="한국 시각",ylabel="발전량 비중",ylim=(0,1.05))
        axes[i,0].set_xticks(range(0,24,3))
        axes[i,1].plot(segment.local,segment.value,linewidth=1.,marker=".",markersize=2)
        axes[i,1].set(title=label+" · 첫 양수 기록 주변 7일",ylabel="원천 발전량 단위")
        axes[i,1].tick_params(axis="x",rotation=25)
    fig.suptitle("학습 제외 사례와 정상 곡선 · 값은 보정·분산하지 않고 원자료 그대로 표시",y=1.01)
    fig.tight_layout()
    fig.savefig(destination/"representative_quality_cases.png",dpi=180,bbox_inches="tight")
    plt.close(fig)
    plt.figure(figsize=(9,4))
    counts=[len(f),int((~rows.plant_excluded).sum()),int(rows.training_allowed.sum())]
    bars=plt.bar(["전체 원자료","발전소 단위 제외 후","행 단위 격리 후"],counts,color=["#6b7b8c","#e99a4b","#238b8d"])
    for bar,value in zip(bars,counts):
        plt.text(bar.get_x()+bar.get_width()/2,bar.get_height(),f"{value:,}",ha="center",va="bottom")
    plt.ylim(0,max(counts)*1.15)
    plt.ylabel("실측 행 수")
    plt.title("원자료 점검과 학습 입력 분리 · 원본 DB 보존")
    plt.tight_layout()
    plt.savefig(destination/"cleaning_counts.png",dpi=180)
    plt.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reuse-snapshot",action="store_true")
    args=parser.parse_args()
    REPORT.mkdir(parents=True,exist_ok=True)
    if args.reuse_snapshot:
        f=pd.read_parquet(ROOT/"raw_dataset.parquet")
        manifest=read(ROOT/"snapshot.json")
    else:
        f,manifest=freeze()
    previous=read("artifacts/jma_gfs_history_v5/plan.json")["source_quality_exclusions"]
    inventory,rows=inspect_generation(f,previous_exclusions=previous)
    save_json(REPORT/"policy.json",dict(**POLICY,uses_predictions=False,uses_model_errors=False,
        original_database_modified=False,ambiguous_scale_changes_not_automatically_discarded=True,
        previous_unresolved_source_exclusions_preserved=previous))
    save_json(REPORT/"plant_inventory.json",json.loads(inventory.to_json(orient="records")))
    tabular=inventory.copy()
    tabular["reasons"]=tabular.reasons.apply(lambda values:";".join(values))
    tabular["scale_changes_for_review"]=tabular.scale_changes_for_review.apply(lambda values:json.dumps(values,ensure_ascii=False))
    tabular.to_csv(REPORT/"plant_inventory.csv",index=False,encoding="utf-8-sig")
    tabular.loc[tabular.excluded].to_csv(REPORT/"excluded_plants.csv",index=False,encoding="utf-8-sig")
    rows.loc[~rows.training_allowed].to_parquet(ROOT/"excluded_rows.parquet",index=False)
    rows.to_parquet(ROOT/"row_decisions.parquet",index=False)
    clean=f.loc[rows.training_allowed].copy()
    clean.generation_raw=pd.to_numeric(clean.generation_raw)
    clean["target_end"]=clean.target_start+pd.Timedelta(hours=1)
    clean.to_parquet(ROOT/"clean_generation.parquet",index=False)
    # Check whether the new source exclusions affect the published benchmark.
    benchmark=pd.read_parquet("artifacts/jma_gfs_wape_v6/cv_final_predictions.parquet")
    keys=["scope_id","target_start"]
    paired=benchmark[keys+["generation_raw","evaluation_eligible"]].merge(
        clean[keys+["generation_raw"]],on=keys,how="left",suffixes=("_old","_clean"),validate="one_to_one")
    affected=paired.generation_raw_clean.isna()
    excluded_plants=inventory.loc[inventory.excluded,"scope_id"].tolist()
    original_numeric=pd.to_numeric(f.generation_raw,errors="coerce")
    summary=dict(source_snapshot=manifest,policy=POLICY,raw_rows=len(f),raw_plants=f.scope_id.nunique(),
        excluded_plants=len(excluded_plants),excluded_scope_ids=excluded_plants,
        retained_plants=clean.scope_id.nunique(),retained_rows=len(clean),
        row_quarantines_outside_excluded_plants=int(((rows.row_reason!="")&~rows.plant_excluded).sum()),
        original_benchmark_rows=len(benchmark),original_scored_rows=int(benchmark.evaluation_eligible.sum()),
        benchmark_rows_affected=int(affected.sum()),scored_benchmark_rows_affected=int((affected&paired.evaluation_eligible).sum()),
        retained_scored_actuals_unchanged=bool(np.allclose(paired.loc[~affected & paired.evaluation_eligible,"generation_raw_old"],
            paired.loc[~affected & paired.evaluation_eligible,"generation_raw_clean"],rtol=1e-12,atol=1e-9)),
        nonfinite_or_missing_generation_rows=int((~np.isfinite(original_numeric)).sum()),
        negative_generation_rows=int((original_numeric<0).sum()),duplicate_key_rows=int(f.duplicated(keys,keep=False).sum()),
        previous_source_exclusions=len(previous),new_source_exclusions=sorted(set(excluded_plants)-set(previous)),
        zero_only_operational_holds=inventory.loc[inventory.zero_only,"scope_id"].tolist(),
        source_modified=False,clean_generation_sha256=hashlib.file_digest((ROOT/"clean_generation.parquet").open("rb"),"sha256").hexdigest())
    save_json(REPORT/"summary.json",summary)
    save_json(ROOT/"audit_complete.json",summary)
    print(dict(stage="qc_complete",raw_rows=len(f),excluded_plants=len(excluded_plants),
        retained_rows=len(clean),retained_plants=clean.scope_id.nunique(),scored_benchmark_rows_affected=summary["scored_benchmark_rows_affected"]),flush=True)
    plots(f,inventory,rows)
    print(dict(stage="figures_complete"),flush=True)


if __name__=="__main__":
    main()
