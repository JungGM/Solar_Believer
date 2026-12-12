"""Add covering indexes to an existing collected PostgreSQL database online."""
from sqlalchemy import inspect, text

from backend.app.db import get_engine


INDEXES = (
    (
        "api_observations",
        "ix_observations_web_history",
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_observations_web_history "
        "ON api_data.api_observations (scope_id, source) "
        "INCLUDE (observed_at, collected_at, available_at) "
        "WHERE NOT is_demo AND kind = 'generation'",
    ),
    (
        "api_weather_hourly",
        "ix_open_meteo_web_summary",
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_open_meteo_web_summary "
        "ON api_weather.api_weather_hourly (model, mode) INCLUDE (target_at, received_at)",
    ),
)


def main():
    engine = get_engine()
    if engine.dialect.name != "postgresql":
        raise RuntimeError("These online indexes require PostgreSQL.")
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.execute(text("SET lock_timeout = '5s'"))
        for table, name, statement in INDEXES:
            if not inspect(connection).has_table(table, schema="public"):
                print(f"Skipped {name}: source table is not installed.", flush=True)
                continue
            print(f"Preparing {name} (existing data is preserved)...", flush=True)
            connection.execute(text(statement))
            valid = connection.execute(text(
                "SELECT i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid "
                "JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname='public' AND c.relname=:name"
            ), {"name": name}).scalar_one()
            if not valid:
                raise RuntimeError(f"Index {name} is invalid; inspect the interrupted build before retrying.")
            # Imported tables need visibility maps before PostgreSQL can use
            # index-only scans. Plain VACUUM is online and preserves the rows.
            print(f"Updating visibility map: {table}", flush=True)
            connection.execute(text(f"VACUUM (ANALYZE) public.{table}"))
            print(f"Ready: {name}", flush=True)


if __name__ == "__main__":
    main()
