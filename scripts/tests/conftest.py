"""Collector storage tests use isolated PostgreSQL schemas, never SQLite."""

from uuid import uuid4

import pytest
from psycopg import sql

from scripts.postgres_store import TEST_SCHEMAS, TEST_STORES, connect_postgres


@pytest.fixture(autouse=True)
def isolated_collector_database(monkeypatch):
    from scripts.open_meteo_store import Store

    weather_stores = []
    original_init = Store.__init__

    def tracked_init(self):
        original_init(self)
        weather_stores.append(self)

    monkeypatch.setattr(Store, "__init__", tracked_init)
    prefix = "tcol_" + uuid4().hex[:12]
    monkeypatch.setenv("COLLECTOR_TEST_PREFIX", prefix)
    monkeypatch.setenv("COLLECTOR_SERVICE_SCHEMA", prefix + "_service")
    yield
    # A read opens a transaction too. Close weather readers before dropping
    # their schema, otherwise teardown can wait forever on its own connections.
    for store in weather_stores:
        store.close()
    for store in list(TEST_STORES):
        if store.schema.startswith(prefix + "_"):
            store.close()
            TEST_STORES.remove(store)
    owned_schemas=[schema for schema in TEST_SCHEMAS if schema.startswith(prefix + "_")]
    if not owned_schemas:
        return  # Pure model/unit tests created no database resources to clean.
    with connect_postgres() as conn:
        conn.execute("SET lock_timeout='5s'")
        for schema in owned_schemas:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
            TEST_SCHEMAS.remove(schema)
