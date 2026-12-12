"""Exercise the production migration in disposable databases, including rollback."""
import os
import subprocess
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import sql

from backend.app import config
from scripts.db_layout import TABLE_RENAMES, LEGACY_SCHEMA_RENAMES, COLLECTOR_PATH_SCHEMAS
from scripts.postgres_store import schema_name


def test_collector_names_are_portable_and_tests_stay_isolated(monkeypatch):
    root = Path(__file__).resolve().parents[2] / "data"
    monkeypatch.delenv("COLLECTOR_TEST_PREFIX", raising=False)
    for path, expected in COLLECTOR_PATH_SCHEMAS.items():
        assert schema_name(root / path) == expected
    monkeypatch.setenv("COLLECTOR_TEST_PREFIX", "tcol_layout")
    assert schema_name(root / "continuous_collection/live/koen").startswith("tcol_layout_")
    assert len(set(LEGACY_SCHEMA_RENAMES.values())) == len(LEGACY_SCHEMA_RENAMES)
    assert len(set(TABLE_RENAMES.values())) == len(TABLE_RENAMES)


@pytest.fixture
def migration_db(monkeypatch):
    if os.environ.get("RUN_POSTGRES_TESTS") != "1":
        pytest.skip("Requires PostgreSQL; creates and removes only a random test_layout_* database")
    settings = config.get_settings()
    name = "test_layout_" + uuid4().hex
    params = dict(host=settings.postgres_host, port=settings.postgres_port, user=settings.postgres_user,
                  password=settings.postgres_password)
    admin = psycopg.connect(dbname=settings.postgres_db, autocommit=True, **params)
    admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    monkeypatch.setattr(config, "get_settings", lambda: settings.model_copy(update={"postgres_db": name}))
    try:
        yield name, params, settings.postgres_user
    finally:
        # The literal prefix and generated name guard the only destructive operation.
        assert name.startswith("test_layout_") and len(name) == len("test_layout_") + 32
        admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
        admin.close()


def relations(conn):
    return {oid: (schema, name, kind, file) for oid, schema, name, kind, file in conn.execute("""
        SELECT c.oid,n.nspname,c.relname,c.relkind,c.relfilenode
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE (n.nspname='public' OR n.nspname LIKE 'collector_%' OR n.nspname LIKE 'api_%')
    """)}


def test_existing_schema_upgrade_downgrade_keeps_storage_and_rows(migration_db):
    name, params, user = migration_db
    root = Path(__file__).resolve().parents[2]
    snapshot = root / "docs/db/schema_20261211.sql"
    result = subprocess.run(["docker", "exec", "-i", "solar-db-postgres", "psql", "-X", "-U", user,
                             "-d", name, "-v", "ON_ERROR_STOP=1"],
                            input=snapshot.read_bytes(), capture_output=True)
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    cfg = Config(str(root / "backend/alembic.ini"))
    with psycopg.connect(dbname=name, **params) as conn:
        conn.execute("INSERT INTO alembic_version VALUES ('0007')")
        conn.execute("INSERT INTO collector_fd26c812fa42f9062b85.records VALUES ('20261211','plant','{}','now','req')")
        conn.execute("INSERT INTO collector_migrations(namespace,object_name,row_count) VALUES "
                     "('collector_fd26c812fa42f9062b85','records',1)")
        before = relations(conn)
    import importlib.util
    spec = importlib.util.spec_from_file_location("frozen_domains", root / "backend/migrations/versions/0008_database_domains.py")
    frozen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(frozen)
    command.upgrade(cfg, "0008")
    with psycopg.connect(dbname=name, **params) as conn:
        after = relations(conn)
        for oid, (schema, table, kind, file) in before.items():
            expected = (frozen.SCHEMA_RENAMES.get(schema, schema),
                        frozen.TABLE_RENAMES.get(table, table) if schema == "public" else table, kind, file)
            assert after[oid] == expected
        assert conn.execute("SELECT count(*) FROM api_generation_koen_live.records").fetchone()[0] == 1
        assert conn.execute("SELECT namespace FROM ops_ingestion_history").fetchone()[0] == "api_generation_koen_live"
        assert conn.execute("SELECT count(*) FROM ops_database_catalog WHERE domain='api_weather'").fetchone()[0] > 0
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0008"
    command.downgrade(cfg, "0007")
    with psycopg.connect(dbname=name, **params) as conn:
        assert relations(conn) == before
        assert conn.execute("SELECT namespace FROM collector_migrations").fetchone()[0] == "collector_fd26c812fa42f9062b85"
        assert conn.execute("SELECT count(*) FROM collector_fd26c812fa42f9062b85.records").fetchone()[0] == 1


def test_empty_database_can_upgrade_to_head(migration_db):
    name, params, _ = migration_db
    command.upgrade(Config("backend/alembic.ini"), "head")
    with psycopg.connect(dbname=name, **params) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0010"
        assert conn.execute("SELECT count(*) FROM api_observations").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM forecast_auto_runs").fetchone()[0] == 0


def test_physical_fact_split_removes_retired_weather_and_routes_writes(migration_db, monkeypatch):
    import json
    from datetime import datetime, timezone
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from backend.app.contracts import CollectedRecord
    from backend.app.services import store_records
    from scripts.postgres_ingest import ingest_daily_records

    name, params, _ = migration_db
    cfg = Config("backend/alembic.ini")
    command.upgrade(cfg, "0008")
    at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    with psycopg.connect(dbname=name, **params) as conn:
        conn.execute("""CREATE TABLE public.api_resources(source TEXT,resource TEXT,scope_id TEXT,name TEXT,
            first_delivery_date TEXT,last_delivery_date TEXT,metadata JSONB,PRIMARY KEY(source,resource));
            INSERT INTO public.api_resources VALUES ('koen','r','plant','plant','2026-01-01','2026-12-01','{}');
            CREATE SCHEMA api_weather_kma_hub; CREATE TABLE api_weather_kma_hub.raw_responses(body BYTEA);
            CREATE TABLE public.api_weather_kma_grids(body BYTEA);""")
        for i, (kind, source, scope, values, demo) in enumerate([
            ("generation", "koen_solar", "plant", {"generation_raw":12.5}, False),
            ("market", "kpx_smp", "market:land", {"smp_krw_kwh":25}, False),
            ("weather_forecast", "open_meteo_gfs_global", "weatherloc:x", {"variables":{"temperature_2m":1}}, False),
            ("generation", "demo", "demo", {"generation_kwh":1}, True),
            ("weather_forecast", "kma_vilage_forecast", "grid:1:1", {"value_raw":1}, False),
        ]):
            conn.execute('INSERT INTO public.api_observations(source,record_key,kind,scope_id,observed_at,available_at,"values",is_demo,collected_at) VALUES(%s,%s,%s,%s,%s,%s,%s::json,%s,%s)',
                         (source,str(i),kind,scope,at,at,json.dumps(values),demo,at))
    command.upgrade(cfg, "head")
    monkeypatch.setenv("COLLECTOR_SERVICE_SCHEMA", "public")
    with psycopg.connect(dbname=name, **params) as conn:
        assert conn.execute("SELECT count(*) FROM api_data.api_observations").fetchone()[0] == 4
        assert conn.execute("SELECT raw_value,value_unit FROM api_generation.measurements").fetchone() == (12.5,"unverified")
        assert conn.execute("SELECT price_krw_kwh FROM api_market.prices").fetchone()[0] == 25
        assert conn.execute("SELECT count(*) FROM pg_namespace WHERE nspname LIKE '%kma%'").fetchone()[0] == 0
        assert conn.execute("SELECT to_regclass('public.api_weather_kma_grids')").fetchone()[0] is None
        assert conn.execute("SELECT relkind FROM pg_class WHERE oid='api_data.api_observations'::regclass").fetchone()[0] == 'v'
        with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
            conn.execute("INSERT INTO api_generation.measurements SELECT id+1000,source,record_key||'bad',kind,'missing',observed_at,issued_at,available_at,\"values\",is_demo,collected_at FROM api_generation.measurements")
            conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
        # The production bulk ingestion path must create the asset through its
        # registry transaction and write to the fact table, never the union view.
        ingest_daily_records(conn, "koen", [("2026-12-01", "new-resource",
            {"ippt":"TEST", "hogi":"1", "qhorGen01":"1.5"}, at.isoformat(), "req")])
    engine = create_engine(config.get_settings().database_url)
    try:
        with Session(engine) as session, session.begin():
            assert store_records(session, [CollectedRecord("kpx_smp","new-price","market","market:land",at,at,{"smp_krw_kwh":30})]) == 1
    finally:
        engine.dispose()
    with psycopg.connect(dbname=name, **params) as conn:
        assert conn.execute("SELECT count(*) FROM api_data.api_observations").fetchone()[0] == 29
        assert conn.execute("SELECT count(*) FROM api_generation.measurements WHERE raw_value=1.5").fetchone()[0] == 1
    command.downgrade(cfg, "0009")
    with psycopg.connect(dbname=name, **params) as conn:
        assert conn.execute("SELECT count(*) FROM public.api_observations").fetchone()[0] == 29
        assert conn.execute("SELECT count(*) FROM pg_namespace WHERE nspname LIKE '%kma%'").fetchone()[0] == 0


def test_retired_runtime_files_cannot_repopulate_database_state(monkeypatch):
    from scripts import postgres_store
    def forbidden_connection():
        raise AssertionError("Retired runtime files must never reach the database")
    monkeypatch.setattr(postgres_store, "connect_postgres", forbidden_connection)
    root = Path(__file__).resolve().parents[2] / "data"
    for relative in ["kma_hub/collector_status.json", "continuous_collection/forecast_status.json"]:
        postgres_store.persist_runtime_state(root / relative, {"state":"obsolete"})
