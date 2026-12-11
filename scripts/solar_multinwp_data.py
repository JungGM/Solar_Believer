"""Frozen JMA+GFS inputs with the exact generation cohort of the JMA experiment."""
from pathlib import Path
import hashlib
import json
import shutil

import numpy as np
import pandas as pd

from scripts.postgres_store import connect_postgres
from scripts.solar_dataset import WEATHER, START, END, features, save_json
from scripts.predict_solar_jma import forecast_frame as jma_forecast_frame

LAG_VARIABLES = ("shortwave_radiation", "cloud_cover", "temperature_2m")


def forecast_context(frame, lead):
    """Only earlier valid times from the same fixed lead, never future forecasts."""
    frame = frame.sort_values(["location_id", "target_end"]).reset_index(drop=True)
    if frame.duplicated(["location_id", "target_end"]).any():
        raise ValueError("Duplicate GFS forecast keys")
    references = pd.to_datetime(frame.reference_at, utc=True)
    if not ((frame.target_end-references) == pd.Timedelta(days=lead)).all():
        raise ValueError("Invalid GFS fixed-lead reference")
    groups = frame.groupby("location_id", sort=False)
    for lag in (1, 3):
        earlier = groups.target_end.shift(lag)
        contiguous = (frame.target_end-earlier) == pd.Timedelta(hours=lag)
        for variable in LAG_VARIABLES:
            column = f"gfs{lead}_{variable}"
            frame[f"gfs{lead}_past{lag}h_{variable}"] = groups[column].shift(lag).where(contiguous)
    return frame


def read_gfs(conn, locations, first, last, lead):
    columns = ",".join(f"(variables->>'{v}')::real AS gfs{lead}_{v}" for v in WEATHER)
    query = """SELECT DISTINCT ON (location_id,target_at) location_id,target_at AS target_end,
        reference_at,request_id,"""+columns+""" FROM api_weather_hourly
        WHERE model='gfs_global' AND mode='historical_fixed_lead' AND lead_days=%s
        AND target_at>%s AND target_at<=%s AND location_id=ANY(%s)
        ORDER BY location_id,target_at,received_at,request_id"""
    return query, (lead, first, last, list(locations))


def snapshot_gfs(directory, jma_directory):
    directory, jma_directory = Path(directory), Path(jma_directory)
    directory.mkdir(parents=True, exist_ok=True)
    if (directory / "dataset.parquet").exists() and (directory / "snapshot.json").exists():
        return json.loads((directory / "snapshot.json").read_text(encoding="utf-8"))
    base = json.loads((jma_directory / "snapshot/snapshot.json").read_text(encoding="utf-8"))
    original = jma_directory / "snapshot/dataset.parquet"
    if hashlib.file_digest(original.open("rb"), "sha256").hexdigest() != base["sha256"]:
        raise ValueError("JMA baseline snapshot checksum changed")
    f = pd.read_parquet(original)
    original_keys = f[["scope_id", "target_start"]].copy()
    records = []
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET statement_timeout='20min'")
        stamp = conn.execute("SELECT now(),txid_current_snapshot()::text").fetchone()
        for lead in (1, 2):
            query, params = read_gfs(conn, f.location_id.unique(),
                (pd.Timestamp(START)-pd.Timedelta(hours=3)).to_pydatetime(), pd.Timestamp(END).to_pydatetime(), lead)
            path = directory / f"gfs_lead{lead}.csv"
            with path.open("wb") as output, conn.cursor() as cur:
                with cur.copy("COPY ("+query+") TO STDOUT WITH (FORMAT CSV, HEADER)", params) as copy:
                    for block in copy:
                        output.write(block)
            weather = pd.read_csv(path)
            if weather.empty:
                raise ValueError(f"Missing GFS lead {lead}")
            weather.target_end = pd.to_datetime(weather.target_end, utc=True)
            numeric = [f"gfs{lead}_{v}" for v in WEATHER]
            weather[numeric] = weather[numeric].astype("float32")
            weather = forecast_context(weather, lead)
            units = conn.execute("SELECT units FROM api_weather_hourly WHERE model='gfs_global' "
                "AND mode='historical_fixed_lead' AND lead_days=%s LIMIT 1", (lead,)).fetchone()[0]
            records.append(dict(model="gfs_global", lead=lead, rows=len(weather), units=units,
                non_null_by_year=weather.groupby(weather.target_end.dt.tz_convert("Asia/Seoul").dt.year)[numeric]
                    .count().reset_index().to_dict(orient="records")))
            f = f.merge(weather.drop(columns=["reference_at", "request_id"]),
                        on=["location_id", "target_end"], how="left", validate="many_to_one", sort=False)
            print(f"GFS snapshot lead {lead}: {len(weather):,} forecast rows", flush=True)
    pd.testing.assert_frame_equal(original_keys.reset_index(drop=True), f[["scope_id", "target_start"]].reset_index(drop=True))
    path = directory / "dataset.parquet"
    f.to_parquet(path, index=False)
    manifest = {**base, "sha256": hashlib.file_digest(path.open("rb"), "sha256").hexdigest(),
        "created_at": stamp[0], "transaction_snapshot": stamp[1],
        "base_jma_snapshot_sha256": base["sha256"], "base_jma_experiment": str(jma_directory.resolve()),
        "forecast_models": ["jma_gsm", "gfs_global"], "gfs": records,
        "generation_and_jma_inputs_identical_to_baseline": True,
        "context_contract": "GFS past 1h/3h forecasts only; fixed-lead references precede current reference"}
    save_json(directory / "snapshot.json", manifest)
    shutil.copy2(jma_directory / "quality_inventory.json", directory.parent / "quality_inventory.json")
    return manifest


def multi_features(frame):
    out = features(frame)
    extra = {c: frame[c].astype("float32") for c in frame if c.startswith("gfs")}
    for lead in (1, 2):
        p = f"gfs{lead}_"
        ghi = frame[p+"shortwave_radiation"]
        extra[p+"radiation_clear_ratio"] = ghi/out.clear_ghi.clip(lower=20)
        extra[p+"diffuse_fraction"] = frame[p+"diffuse_radiation"]/ghi.clip(lower=20)
        extra[p+"direct_fraction"] = frame[p+"direct_radiation"]/ghi.clip(lower=20)
        extra[p+"pv_temperature_proxy"] = frame[p+"temperature_2m"]+.03*ghi
        extra[p+"cloud_clear_proxy"] = out.clear_ghi*(1-.75*(frame[p+"cloud_cover"]/100)**3.4)
        extra[p+"dew_spread"] = frame[p+"temperature_2m"]-frame[p+"dew_point_2m"]
        extra[p+"radiation_available"] = ghi.notna().astype("float32")
        for lag in (1, 3):
            column = p+f"past{lag}h_shortwave_radiation"
            extra[p+f"radiation_trend_{lag}h"] = ghi-frame[column]
    for variable in WEATHER:
        extra["revision_gfs_"+variable] = frame["gfs1_"+variable]-frame["gfs2_"+variable]
    for variable in ("temperature_2m", "relative_humidity_2m", "cloud_cover", "pressure_msl", "precipitation"):
        extra["nwp_spread_"+variable] = frame["jma1_"+variable]-frame["gfs1_"+variable]
    extra["nwp_radiation_proxy_spread"] = frame.gfs1_shortwave_radiation-out.jma1_cloud_clear_proxy
    out = pd.concat([out, pd.DataFrame(extra, index=frame.index).astype("float32")], axis=1)
    out.replace([np.inf, -np.inf], np.nan, inplace=True)
    return out


def augment_gfs_forecast(frame, first, last):
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        for lead in (1, 2):
            query, params = read_gfs(conn, frame.location_id.unique(), first-pd.Timedelta(hours=3), last, lead)
            rows = conn.execute(query, params).fetchall()
            columns = ["location_id", "target_end", "reference_at", "request_id"]+[f"gfs{lead}_{v}" for v in WEATHER]
            weather = pd.DataFrame(rows, columns=columns)
            if weather.empty:
                raise ValueError(f"No GFS lead {lead} forecasts for inference")
            weather.target_end = pd.to_datetime(weather.target_end, utc=True)
            weather = forecast_context(weather, lead)
            frame = frame.merge(weather.drop(columns=["reference_at", "request_id"]),
                on=["location_id", "target_end"], how="left", validate="many_to_one", sort=False)
    return frame


def forecast_frame(first, last, directory):
    base = jma_forecast_frame(first, last, directory)
    return augment_gfs_forecast(base, first, last)
