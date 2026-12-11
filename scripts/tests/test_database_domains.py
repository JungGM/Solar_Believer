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
    command.upgrade(cfg, "head")
    with psycopg.connect(dbname=name, **params) as conn:
        after = relations(conn)
        for oid, (schema, table, kind, file) in before.items():
            expected = (LEGACY_SCHEMA_RENAMES.get(schema, schema),
                        TABLE_RENAMES.get(table, table) if schema == "public" else table, kind, file)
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
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0008"
        assert conn.execute("SELECT count(*) FROM api_observations").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM forecast_auto_runs").fetchone()[0] == 0
