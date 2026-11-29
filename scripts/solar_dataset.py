"""Read-only, reproducible JMA fixed-lead / plant generation training snapshot."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.postgres_store import connect_postgres

START = "2022-01-01T00:00:00+09:00"
END = "2026-11-01T00:00:00+09:00"
WEATHER = [
    "temperature_2m", "relative_humidity_2m", "dew_point_2m", "cloud_cover",
    "cloud_cover_low", "cloud_cover_mid", "cloud_cover_high", "wind_speed_10m",
    "wind_direction_10m", "pressure_msl", "precipitation", "snowfall", "snow_depth",
    "shortwave_radiation", "direct_radiation", "diffuse_radiation",
    "direct_normal_irradiance", "terrestrial_radiation", "sunshine_duration", "is_day",
]


def save_json(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def snapshot(directory):
    """No writes to source DB; one repeatable-read transaction for all source tables."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET statement_timeout='20min'")
        stamp = conn.execute("SELECT now(),txid_current_snapshot()::text").fetchone()
        locations = conn.execute("SELECT location_id,latitude,longitude,members FROM open_meteo_locations").fetchall()
        registry = {(s, r): (scope, name, meta) for s, r, scope, name, meta in conn.execute(
            "SELECT source,resource,scope_id,name,metadata FROM collector_resource_registry")}
        members = []
        for loc, lat, lon, items in locations:
            for item in items:
                key = (item.get("source"), item.get("resource_id"))
                if key not in registry:
                    continue
                scope, name, meta = registry[key]
                if not meta.get("is_solar_by_name"):
                    continue
                members.append(dict(scope_id=scope, source=key[0], resource=key[1], name=name,
                                    location_id=loc, latitude=lat, longitude=lon,
                                    coordinate_status=item.get("coordinate_status", "registered_unverified"),
                                    coordinate_source=item.get("coordinate_source")))
        mapping = pd.DataFrame(members).drop_duplicates()
        if mapping.empty or mapping.scope_id.duplicated().any():
            raise ValueError("Missing or ambiguous solar resource/location mapping")
        scopes = mapping.scope_id.tolist()
        print(f"Snapshot: {len(mapping)} mapped solar resources", flush=True)
        # Preserve raw numeric unit per plant. Never sum different source units.
        generation_sql = """SELECT scope_id,observed_at AS target_start,
            (values->>'generation_raw')::double precision AS generation_raw
            FROM public.observations WHERE kind='generation' AND NOT is_demo
            AND observed_at >= %s AND observed_at < %s AND scope_id = ANY(%s)
            AND values->>'generation_raw' IS NOT NULL"""
        # COPY keeps millions of JSON source records out of Python memory.
        from psycopg import sql as psql
        generation_query = psql.SQL(generation_sql).as_string(conn)
        raw_gen = directory / "generation.csv"
        with raw_gen.open("wb") as output, conn.cursor() as cur:
            with cur.copy("COPY (" + generation_query + ") TO STDOUT WITH (FORMAT CSV, HEADER)",
                          (START, END, scopes)) as copy:
                for block in copy:
                    output.write(block)
        gen = pd.read_csv(raw_gen)
        print(f"Snapshot: {len(gen):,} generation rows", flush=True)
        if gen.duplicated(["scope_id", "target_start"]).any():
            raise ValueError("Duplicate generation labels; resolve source revisions before training")
        gen.target_start = pd.to_datetime(gen.target_start, utc=True)
        invalid = ~np.isfinite(gen.generation_raw) | (gen.generation_raw < 0)
        excluded = int(invalid.sum())
        gen = gen.loc[~invalid].merge(mapping, on="scope_id", validate="many_to_one")
        # Radiation/precipitation are averages/accumulations for the preceding hour.
        # Match generation [t,t+1h) to forecast time t+1h, never t.
        gen["target_end"] = gen.target_start + pd.Timedelta(hours=1)
        gen = gen.sort_values(["target_start", "scope_id"]).reset_index(drop=True)
        weather = []
        for lead in (1, 2):
            # Earliest archived snapshot gives deterministic immutable revision choice.
            value_sql = ",".join(f"(variables->>'{v}')::real AS jma{lead}_{v}" for v in WEATHER)
            sql = """SELECT DISTINCT ON (location_id,target_at)
                location_id,target_at AS target_end,reference_at,request_id,""" + value_sql + """
                FROM public.open_meteo_hourly WHERE model='jma_gsm'
                AND mode='historical_fixed_lead' AND lead_days=%s
                AND target_at > %s::timestamptz AND target_at <= %s::timestamptz
                AND location_id=ANY(%s)
                ORDER BY location_id,target_at,received_at,request_id"""
            raw_weather = directory / f"weather_lead{lead}.csv"
            with raw_weather.open("wb") as output, conn.cursor() as cur:
                with cur.copy("COPY (" + sql + ") TO STDOUT WITH (FORMAT CSV, HEADER)",
                              (lead, START, END, mapping.location_id.unique().tolist())) as copy:
                    for block in copy:
                        output.write(block)
            frame = pd.read_csv(raw_weather)
            if frame.empty:
                raise ValueError(f"JMA lead {lead} has no rows")
            frame.target_end = pd.to_datetime(frame.target_end, utc=True)
            ref = pd.to_datetime(frame.reference_at, utc=True)
            if not ((frame.target_end - ref) == pd.Timedelta(days=lead)).all():
                raise ValueError("Invalid fixed-lead forecast reference")
            value_columns = [f"jma{lead}_{v}" for v in WEATHER]
            units = conn.execute("SELECT units FROM open_meteo_hourly WHERE model='jma_gsm' "
                                 "AND mode='historical_fixed_lead' AND lead_days=%s LIMIT 1", (lead,)).fetchone()[0]
            weather.append(dict(lead=lead, rows=len(frame),
                                units=units,
                                request_ids=sorted(frame.request_id.unique().tolist()),
                                non_null=frame[value_columns].notna().sum().to_dict()))
            frame = frame.drop(columns=["reference_at", "request_id"])
            frame[value_columns] = frame[value_columns].astype("float32")
            gen = gen.merge(frame, on=["location_id", "target_end"], how="left", validate="many_to_one")
            print(f"Snapshot: lead {lead}: {len(frame):,} forecast rows", flush=True)
        missing_weather = gen[["jma1_temperature_2m", "jma1_cloud_cover"]].isna().all(axis=1)
        no_weather = int(missing_weather.sum())
        gen = gen.loc[~missing_weather].reset_index(drop=True)
    path = directory / "dataset.parquet"
    gen.to_parquet(path, index=False)
    digest = hashlib.file_digest(path.open("rb"), "sha256").hexdigest()
    manifest = dict(start=START, end_exclusive=END, created_at=stamp[0], transaction_snapshot=stamp[1],
                    rows=len(gen), plants=gen.scope_id.nunique(), excluded_invalid_labels=excluded,
                    excluded_no_primary_weather=no_weather, sha256=digest, mapping=members,
                    weather=weather, target_unit="provider raw per plant; not certified kWh",
                    time_contract="hour-start generation joins forecast at hour-end",
                    evaluation="retrospective fixed 24h/48h lead; not one common day-ahead issuance",
                    limitation="historical reference_at is target minus lead, not verified issuance/availability")
    save_json(directory / "snapshot.json", manifest)
    return gen, manifest


def features(frame):
    """Target-free engineering, suitable for historical fixed-lead inference."""
    import pvlib

    out = frame[["latitude", "longitude"] + [f"jma{d}_{v}" for d in (1, 2) for v in WEATHER]].copy().astype("float32")
    midpoint = frame.target_start + pd.Timedelta(minutes=30)
    local = midpoint.dt.tz_convert("Asia/Seoul")
    hour = local.dt.hour + .5
    doy = local.dt.dayofyear
    for name, value, period in [("hour", hour, 24), ("year_day", doy, 365.2425)]:
        out[name + "_sin"] = np.sin(2 * np.pi * value / period)
        out[name + "_cos"] = np.cos(2 * np.pi * value / period)
    out["year"] = local.dt.year
    out["solar_elevation"] = np.nan
    out["solar_azimuth_sin"] = np.nan
    out["solar_azimuth_cos"] = np.nan
    out["clear_ghi"] = np.nan
    for _, indices in frame.groupby("location_id", sort=False).groups.items():
        row = frame.loc[indices[0]]
        times = pd.DatetimeIndex(midpoint.loc[indices])
        site = pvlib.location.Location(row.latitude, row.longitude)
        position = site.get_solarposition(times)
        # Haurwitz is a target-free clear sky proxy; no measured radiation is used.
        clear = pvlib.clearsky.haurwitz(position.apparent_zenith)
        out.loc[indices, "solar_elevation"] = position.elevation.to_numpy()
        az = np.radians(position.azimuth.to_numpy())
        out.loc[indices, "solar_azimuth_sin"] = np.sin(az)
        out.loc[indices, "solar_azimuth_cos"] = np.cos(az)
        out.loc[indices, "clear_ghi"] = clear.ghi.to_numpy()
    for d in (1, 2):
        p = f"jma{d}_"
        out[p + "cloud_clear_proxy"] = out.clear_ghi * (1 - .75 * (out[p + "cloud_cover"] / 100) ** 3.4)
        out[p + "cloud_temperature"] = out[p + "cloud_cover"] * out[p + "temperature_2m"] / 100
        out[p + "dew_spread"] = out[p + "temperature_2m"] - out[p + "dew_point_2m"]
        direction = np.radians(out[p + "wind_direction_10m"])
        out[p + "wind_u"] = out[p + "wind_speed_10m"] * np.sin(direction)
        out[p + "wind_v"] = out[p + "wind_speed_10m"] * np.cos(direction)
        out[p + "radiation_clear_ratio"] = out[p + "shortwave_radiation"] / out.clear_ghi.clip(lower=20)
        out[p + "pv_temperature_proxy"] = out[p + "temperature_2m"] + .03 * out[p + "cloud_clear_proxy"]
    for v in WEATHER:
        out["revision_" + v] = out["jma1_" + v] - out["jma2_" + v]
    # A numeric plant id alone implies arbitrary ordering; one-hot is shared by models.
    out = pd.concat([out, pd.get_dummies(frame.scope_id, prefix="plant", dtype=np.float32)], axis=1)
    numeric = out.select_dtypes(include="number").columns
    out[numeric] = out[numeric].astype("float32")
    return out.replace([np.inf, -np.inf], np.nan)
