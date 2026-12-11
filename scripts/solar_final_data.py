"""Frozen fresh-data preparation for final feedback-driven experiments."""
import gc
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from scripts.solar_dataset import save_json
from scripts.solar_patch_transformer import CONTEXT_COLUMNS, ForecastBank, power_context

ROOT = Path("artifacts/jma_gfs_latest_v10")
REPORT = Path("docs/reports/jma_gfs_latest_v10")
BASE = Path("artifacts/jma_gfs_history_v5")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def enrich(frame,X,history):
    extra=power_context(frame,history)
    extra["context_location"]=frame.location_id.to_numpy()
    extra["context_hour"]=pd.to_datetime(frame.target_end,utc=True).astype("int64").to_numpy()//3600000000000
    return pd.concat([X.reset_index(drop=True),extra.reset_index(drop=True)],axis=1)


def load():
    ready=read(ROOT/"data_ready.json")
    manifest=read(ROOT/"snapshot/snapshot.json")
    if ready["snapshot_sha256"]!=manifest["sha256"]:
        raise ValueError("Fresh snapshot preparation has not finished")
    if not ready.get("strict_generation_qc_passed"):
        raise ValueError("Training requires the finalized strict source-QC snapshot")
    f=pd.read_parquet(ROOT/"snapshot/dataset.parquet")
    X=pd.read_parquet(ROOT/"features.parquet")
    if len(f)!=len(X) or len(f)!=ready["rows"]:
        raise ValueError("Feature/label snapshot differs")
    if set(f.scope_id)&set(manifest["source_quality_exclusions"]):
        raise ValueError("Excluded plant reached a training loader")
    if (ROOT/"power_context.parquet").exists():
        extra=pd.read_parquet(ROOT/"power_context.parquet")
        if len(extra)!=len(f):
            raise ValueError("Stale sequence cache")
        X=pd.concat([X,extra],axis=1)
    else:
        X=enrich(f,X,f)
        X[[c for c in X if c.startswith(("patch_power_","context_"))]].to_parquet(ROOT/"power_context.parquet",index=False)
    # Score ONLY the frozen retained benchmark; source-QC cohort changes are
    # explicit in data_ready.json and compared on identical common target keys.
    benchmark=pd.read_parquet(ROOT/"benchmark_reference.parquet")
    keys=["scope_id","target_start"]
    joined=benchmark[keys+["generation_raw","evaluation_eligible"]].merge(
        f[keys+["generation_raw"]].reset_index(names="fresh_index"),on=keys,suffixes=("_old","_new"),validate="one_to_one")
    if len(joined)!=len(benchmark):
        raise ValueError("Benchmark key missing in fresh data")
    np.testing.assert_allclose(joined.generation_raw_old,joined.generation_raw_new,rtol=1e-12,atol=1e-9)
    scoring=np.zeros(len(f),dtype=bool)
    scoring[joined.fresh_index]=joined.evaluation_eligible
    return f,X,scoring,benchmark


def build_bank():
    path=ROOT/"weather_bank.joblib"
    if path.exists():
        return joblib.load(path)
    grid=pd.read_parquet(ROOT/"forecast_grid.parquet",columns=["location_id","target_end"]+CONTEXT_COLUMNS)
    # Extra forecast inputs contain no generation labels. Freeze them to make
    # November inference independent of current DB contents.
    from scripts.postgres_store import connect_postgres
    start=grid.target_end.max()
    end=pd.Timestamp("2026-12-06",tz="Asia/Seoul")
    chunks=[]
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET statement_timeout='5min'")
        stamp=conn.execute("SELECT now(),txid_current_snapshot()::text").fetchone()
        for model in ("jma","gfs"):
            for lead in (1,2):
                columns=[c for c in CONTEXT_COLUMNS if c.startswith(f"{model}{lead}_")]
                expressions=",".join("(variables->>'"+c.split("_",1)[1]+"')::real AS "+c for c in columns)
                rows=conn.execute("SELECT DISTINCT ON (location_id,target_at) location_id,target_at AS target_end,reference_at,"+
                    expressions+" FROM api_weather_hourly WHERE model=%s AND mode='historical_fixed_lead' AND lead_days=%s "
                    "AND target_at>%s AND target_at<=%s AND location_id=ANY(%s) "
                    "ORDER BY location_id,target_at,received_at,request_id",(
                        "jma_gsm" if model=="jma" else "gfs_global",lead,start.to_pydatetime(),end.to_pydatetime(),grid.location_id.unique().tolist())).fetchall()
                block=pd.DataFrame(rows,columns=["location_id","target_end","reference_at"]+columns)
                block.target_end=pd.to_datetime(block.target_end,utc=True)
                refs=pd.to_datetime(block.reference_at,utc=True)
                if not ((block.target_end-refs)==pd.Timedelta(days=lead)).all():
                    raise ValueError("Context reference escaped fixed lead")
                chunks.append(block.drop(columns="reference_at"))
    extra=chunks[0]
    for block in chunks[1:]:
        extra=extra.merge(block,on=["location_id","target_end"],how="outer",validate="one_to_one")
    grid=pd.concat([grid,extra],ignore_index=True)
    bank=ForecastBank(grid)
    joblib.dump(bank,path,compress=3)
    save_json(REPORT/"weather_context_manifest.json",dict(rows=len(grid),columns=CONTEXT_COLUMNS,
        weather_context_hours=24,generation_context_lags_hours=[119,96],
        fixed_leads_hours=[24,48],historical_availability_verified=False,
        db_snapshot_at=str(stamp[0]),db_transaction_snapshot=stamp[1],
        artifact_sha256=hashlib.file_digest(path.open("rb"),"sha256").hexdigest(),
        forecast_context_after_training_contains_labels=False))
    del grid,extra
    gc.collect()
    return bank
