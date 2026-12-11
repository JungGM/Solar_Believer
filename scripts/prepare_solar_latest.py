"""Refresh actual generation while preserving the original forecast archives.

The headline benchmark keys/labels/eligibility remain frozen. Extra historical
labels may train a fold only before its cutoff. Never treats bulk collected_at
timestamps as evidence of historical forecast-time availability.
"""
import argparse
import gc
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.solar_dataset import WEATHER, save_json
from scripts.solar_multinwp_data import forecast_context, multi_features
from scripts.solar_history_models import add_history
from scripts.postgres_store import connect_postgres

BASE = Path("artifacts/jma_gfs_history_v5")
OUT = Path("artifacts/jma_gfs_latest_v10")
REPORT = Path("docs/reports/jma_gfs_latest_v10")


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def forecast_grid(mapping):
    path = OUT/"forecast_grid.parquet"
    if path.exists():
        return path
    locations = set(mapping.location_id)
    grid, sources = None, []
    for model, folder in (("jma", "jma_macro_v2"), ("gfs", "jma_gfs_macro_v3")):
        for lead in (1, 2):
            csv = Path("artifacts")/folder/"snapshot"/(f"weather_lead{lead}.csv" if model == "jma" else f"gfs_lead{lead}.csv")
            names = [f"{model}{lead}_{v}" for v in WEATHER]
            selected = ["location_id", "target_end", "reference_at"]+names
            frames = []
            for chunk in pd.read_csv(csv, usecols=selected, dtype={name:"float32" for name in names}, chunksize=200000):
                chunk = chunk.loc[chunk.location_id.isin(locations)].copy()
                chunk.target_end = pd.to_datetime(chunk.target_end, utc=True)
                frames.append(chunk)
            weather = pd.concat(frames, ignore_index=True)
            del frames
            reference = pd.to_datetime(weather.reference_at, utc=True)
            if not ((weather.target_end-reference) == pd.Timedelta(days=lead)).all():
                raise ValueError("Weather archive lead contract changed")
            if model == "gfs":
                weather = forecast_context(weather, lead)
            weather = weather.drop(columns="reference_at")
            if weather.duplicated(["location_id", "target_end"]).any():
                raise ValueError("Duplicate archived forecast keys")
            grid = weather if grid is None else grid.merge(weather, on=["location_id", "target_end"],
                how="outer", validate="one_to_one")
            sources.append(dict(path=str(csv), sha256=hashlib.file_digest(csv.open("rb"), "sha256").hexdigest()))
            print(json.dumps(dict(stage="weather_archive", model=model, lead=lead, rows=len(weather))), flush=True)
            del weather
            gc.collect()
    grid.to_parquet(path, index=False)
    save_json(REPORT/"forecast_archive_provenance.json", dict(sources=sources, rows=len(grid),
        latest_generation_only_weather_unchanged=True, historical_issuance_verified=False))
    return path


def generation(mapping):
    folder = OUT/"snapshot"
    folder.mkdir(exist_ok=True)
    path = folder/"generation_current.csv"
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET statement_timeout='120s'")
        stamp = conn.execute("SELECT now(),txid_current_snapshot()::text").fetchone()
        with path.open("wb") as stream, conn.cursor() as cursor:
            with cursor.copy("""COPY (SELECT scope_id,observed_at AS target_start,
                values->>'generation_raw' AS generation_raw,source AS observation_source,collected_at
                FROM api_observations WHERE kind='generation' AND NOT is_demo AND scope_id=ANY(%s)
                AND observed_at>=%s AND observed_at<%s AND values->>'generation_raw' IS NOT NULL
                ORDER BY observed_at,scope_id) TO STDOUT WITH (FORMAT CSV,HEADER)""",
                (mapping.scope_id.tolist(),pd.Timestamp("2022-01-01",tz="Asia/Seoul").to_pydatetime(),
                    pd.Timestamp("2026-11-01",tz="Asia/Seoul").to_pydatetime())) as copy:
                for block in copy:
                    stream.write(block)
    f = pd.read_csv(path)
    f.target_start = pd.to_datetime(f.target_start, utc=True)
    f.generation_raw = pd.to_numeric(f.generation_raw, errors="coerce")
    if f.duplicated(["scope_id", "target_start"]).any():
        raise ValueError("New source has ambiguous duplicate generation keys")
    valid = np.isfinite(f.generation_raw) & (f.generation_raw >= 0)
    invalid = int((~valid).sum())
    f = f.loc[valid].merge(mapping, on="scope_id", validate="many_to_one")
    f["target_end"] = f.target_start+pd.Timedelta(hours=1)
    return f, dict(db_snapshot_at=str(stamp[0]), db_transaction_snapshot=stamp[1], invalid_generation_rows=invalid,
        generation_source_sha256=hashlib.file_digest(path.open("rb"), "sha256").hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weather-only", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    REPORT.mkdir(parents=True, exist_ok=True)
    original = read(BASE/"snapshot/snapshot.json")
    plan = read(BASE/"plan.json")
    mapping = pd.DataFrame(original["mapping"])
    mapping = mapping.loc[~mapping.scope_id.isin(plan["source_quality_exclusions"])].drop_duplicates("scope_id")
    weather_path = forecast_grid(mapping)
    if args.weather_only:
        return
    f, provenance = generation(mapping)
    weather = pd.read_parquet(weather_path)
    f = f.merge(weather, on=["location_id", "target_end"], how="left", validate="many_to_one")
    del weather
    gc.collect()
    missing = f[["jma1_temperature_2m", "jma1_cloud_cover"]].isna().all(axis=1)
    if missing.any():
        raise ValueError(f"{int(missing.sum())} current labels have no primary forecast; audit before proceeding")
    # Retain the original benchmark's actual values and eligibility exactly.
    reference = pd.read_parquet("artifacts/jma_gfs_wape_v6/cv_final_predictions.parquet",
        columns=["scope_id", "target_start", "generation_raw", "evaluation_eligible"])
    current = f[["scope_id", "target_start", "generation_raw"]].merge(reference,
        on=["scope_id", "target_start"], suffixes=("_current", "_reference"), validate="one_to_one")
    if len(current) != len(reference) or not np.allclose(current.generation_raw_current,
            current.generation_raw_reference, rtol=1e-12, atol=1e-9):
        raise ValueError("Frozen benchmark actual values changed; do not silently overwrite scoring truth")
    f = f.sort_values(["target_start", "scope_id"]).reset_index(drop=True)
    f.to_parquet(OUT/"snapshot/dataset.parquet", index=False)
    manifest = dict(original, rows=len(f), plants=f.scope_id.nunique(), **provenance,
        base_jma_gfs_snapshot_sha256=original["sha256"],
        sha256=hashlib.file_digest((OUT/"snapshot/dataset.parquet").open("rb"), "sha256").hexdigest(),
        source_quality_exclusions=plan["source_quality_exclusions"],
        frozen_benchmark_rows=len(reference), paired_benchmark_actuals_unchanged=True,
        generation_source="current DB actuals; same normal 88 scope domain", forecast_source="original frozen JMA/GFS full-grid archives")
    save_json(OUT/"snapshot/snapshot.json", manifest)
    print(json.dumps(dict(stage="engineering_current_features", rows=len(f))), flush=True)
    X = add_history(f, multi_features(f), f)
    X.to_parquet(OUT/"features.parquet", index=False)
    save_json(REPORT/"input_snapshot_manifest.json", manifest)
    save_json(OUT/"data_ready.json", dict(rows=len(f), plants=f.scope_id.nunique(),
        snapshot_sha256=manifest["sha256"], feature_columns=list(X.columns),
        frozen_benchmark_rows=len(reference), paired_benchmark_actuals_unchanged=True))
    print(json.dumps(dict(stage="data_ready", rows=len(f), plants=f.scope_id.nunique())), flush=True)


if __name__ == "__main__":
    main()
