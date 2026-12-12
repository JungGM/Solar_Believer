"""Project received source records into the existing PostgreSQL service tables."""

import csv
import hashlib
import json
import math
import os
import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from psycopg.types.json import Jsonb
from backend.app.storage_layout import DOMAIN_SCHEMAS, fact_table

ROOT = Path(__file__).resolve().parents[1]
KST = timezone(timedelta(hours=9))
SERVICE_SOURCES = {
    "ewp": "ewp_solar",
    "koen": "koen_solar",
    "kospo": "kospo_solar",
    "komipo": "komipo_solar",
    "iwest": "iwest_generation",
    "smp": "kpx_smp",
}


def execute(conn, statement, params=()):
    namespace = os.environ.get("COLLECTOR_SERVICE_SCHEMA", "public")
    if not re.fullmatch(r"[a-z0-9_]+", namespace):
        raise ValueError("Invalid service schema")
    if namespace != "public":
        for schema in ("public", *DOMAIN_SCHEMAS):
            statement = statement.replace(schema + ".", f'"{namespace}".')
    return conn.execute(statement, params)


def observation_table(kind):
    if os.environ.get("COLLECTOR_SERVICE_SCHEMA", "public") != "public":
        return "public.api_observations"
    return ".".join(fact_table(kind))


def ensure_service_tables(conn):
    namespace = os.environ.get("COLLECTOR_SERVICE_SCHEMA", "public")
    if namespace == "public":
        required = ("api_location.api_resources", "api_generation.measurements", "api_market.prices")
        if not all(conn.execute("SELECT to_regclass(%s)", (name,)).fetchone()[0] for name in required):
            raise RuntimeError("Run Alembic upgrade head before starting collectors")
        return
    if namespace != "public":
        from scripts.postgres_store import TEST_SCHEMAS

        prefix = os.environ.get("COLLECTOR_TEST_PREFIX")
        if not prefix or not namespace.startswith(prefix + "_"):
            raise ValueError("Test service schema must be isolated")
        conn.execute('CREATE SCHEMA IF NOT EXISTS "' + namespace + '"')
        TEST_SCHEMAS.add(namespace)
        execute(
            conn,
            """CREATE TABLE IF NOT EXISTS api_data.api_observations(
            id BIGSERIAL PRIMARY KEY,source TEXT,record_key TEXT,kind TEXT,scope_id TEXT,
            observed_at TIMESTAMPTZ,issued_at TIMESTAMPTZ,available_at TIMESTAMPTZ,
            "values" JSON,is_demo BOOLEAN,collected_at TIMESTAMPTZ,UNIQUE(source,record_key))""",
        )
    execute(
        conn,
        """CREATE TABLE IF NOT EXISTS api_location.api_resources(
        source TEXT NOT NULL,resource TEXT NOT NULL,scope_id TEXT NOT NULL,name TEXT,
        first_delivery_date TEXT,last_delivery_date TEXT,metadata JSONB NOT NULL,
        PRIMARY KEY(source,resource))""",
    )
    execute(
        conn,
        """CREATE TABLE IF NOT EXISTS ops.ops_ingestion_history(
        namespace TEXT NOT NULL,object_name TEXT NOT NULL,row_count BIGINT NOT NULL,
        migrated_at TIMESTAMPTZ DEFAULT now(),PRIMARY KEY(namespace,object_name))""",
    )

@lru_cache
def koen_metadata():
    path = ROOT / "data/raw/koen_plants_meta.csv"
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return {(r["ippt"], str(int(r["hogi"]))): r for r in csv.DictReader(stream)}


def identity(source, resource, row):
    known = None
    if source == "koen":
        known = koen_metadata().get((str(row["ippt"]), str(int(row["hogi"]))))
    scope = known["plant_id"] if known else f"{source}:{hashlib.sha256(resource.encode()).hexdigest()[:24]}"
    name = next((str(row[k]) for k in ("발전기명", "ipptNam", "ipptnm", "ncodR", "genNm") if row.get(k)), resource)
    return scope, name, known


def numeric(value):
    try:
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
    except (TypeError, ValueError):
        return None


def ingest_daily_records(conn, source, records):
    if source not in SERVICE_SOURCES:
        raise ValueError("Unsupported collection source")
    if not records:
        return 0
    ensure_service_tables(conn)
    conn.execute("""CREATE TEMP TABLE IF NOT EXISTS collector_obs_stage(
        source TEXT,record_key TEXT,kind TEXT,scope_id TEXT,observed_at TIMESTAMPTZ,
        issued_at TIMESTAMPTZ,available_at TIMESTAMPTZ,"values" JSONB,is_demo BOOLEAN,
        collected_at TIMESTAMPTZ) ON COMMIT DELETE ROWS""")
    conn.execute("TRUNCATE pg_temp.collector_obs_stage")
    registry = {}
    count = 0
    with conn.cursor().copy("COPY pg_temp.collector_obs_stage FROM STDIN") as copy:
        for day, resource, payload, fetched, request_id in records:
            row = json.loads(payload) if isinstance(payload, str) else payload
            received = datetime.fromisoformat(fetched)
            if received.utcoffset() is None:
                raise ValueError("Received timestamp must include its timezone")
            base = datetime.fromisoformat(day).replace(tzinfo=KST)
            if source == "smp":
                scope = "market:jeju" if "제주" in row["areaName"] else "market:land"
                hours = [int(row["hour"])]
            else:
                scope, name, known = identity(source, resource, row)
                previous = registry.get(resource)
                registry[resource] = (
                    scope,
                    name,
                    min(day, previous[2]) if previous else day,
                    max(day, previous[3]) if previous else day,
                    {
                        "provider_resource_key": resource,
                        "capacity_raw": row.get("설비용량(MW)") if source == "ewp" else row.get("qcap"),
                        "unit_status": "not_independently_verified",
                        "provider_metadata": known,
                        "is_solar_by_name": "태양광" in name,
                    },
                )
                hours = range(1, 25)
            for hour in hours:
                if not 1 <= hour <= 24:
                    raise ValueError("Provider hour outside 1..24")
                left = base + timedelta(hours=hour - 1)
                values = {
                    "source_resource": resource,
                    "delivery_date": day,
                    "provider_hour": hour,
                    "interval_start_kst": left.isoformat(),
                    "interval_end_kst": (left + timedelta(hours=1)).isoformat(),
                    "received_source": SERVICE_SOURCES[source],
                }
                if source == "smp":
                    values.update(smp_krw_kwh=numeric(row.get("smp")), unit="KRW/kWh")
                else:
                    prefix = {"koen": "qhorGen", "kospo": "qhorgen", "komipo": "q", "iwest": "q", "ewp": ""}[source]
                    field = f"{hour:02d}시" if source == "ewp" else f"{prefix}{hour:02d}"
                    values.update(
                        generation_raw=numeric(row.get(field)),
                        unit_status="not_independently_verified",
                    )
                    if source == "ewp":
                        values.update(
                            source_dataset="15099650",
                            source_field=field,
                            provider_documented_unit="Wh",
                            interval_status="provider_hour_end_convention_not_independently_verified",
                        )
                key = f"{day}:{hashlib.sha256(resource.encode()).hexdigest()[:32]}:{hour:02d}"
                copy.write_row(
                    (
                        SERVICE_SOURCES[source],
                        key,
                        "market" if source == "smp" else "generation",
                        scope,
                        left,
                        None,
                        received,
                        json.dumps(values, ensure_ascii=False),
                        False,
                        received,
                    )
                )
                count += 1
    execute(
        conn,
        f"""INSERT INTO {observation_table('market' if source == 'smp' else 'generation')} AS current_observation(source,record_key,kind,scope_id,observed_at,
        issued_at,available_at,"values",is_demo,collected_at)
        SELECT source,record_key,kind,scope_id,observed_at,issued_at,available_at,"values"::json,
        is_demo,collected_at FROM pg_temp.collector_obs_stage
        ON CONFLICT(source,record_key) DO UPDATE SET
        available_at=excluded.available_at,"values"=excluded."values",collected_at=excluded.collected_at
        WHERE current_observation."values"::jsonb IS DISTINCT FROM excluded."values"::jsonb""",
    )
    for resource, (scope, name, first, last, metadata) in registry.items():
        execute(
            conn,
            """INSERT INTO api_location.api_resources VALUES(%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(source,resource) DO UPDATE SET name=excluded.name,
            first_delivery_date=least(api_resources.first_delivery_date,excluded.first_delivery_date),
            last_delivery_date=greatest(api_resources.last_delivery_date,excluded.last_delivery_date),
            metadata=excluded.metadata""",
            (source, resource, scope, name, first, last, Jsonb(metadata)),
        )
    return count
