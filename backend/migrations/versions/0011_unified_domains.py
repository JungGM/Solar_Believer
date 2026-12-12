"""Group all external data, models, predictions and ESS under seven domains.

Revision: 0011
Revises: 0010
"""

import hashlib
from alembic import op
import sqlalchemy as sa

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

MOVES = [
    ("api_data", "api_observations", "api"),
    ("api_data", "api_dataset_rows", "api"),
    ("api_location", "api_plants", "api"),
    ("api_location", "api_resources", "api"),
    ("api_location", "api_location_points", "api"),
    ("api_location", "api_location_audits", "api"),
    ("api_location", "api_location_sources", "api"),
    ("api_location", "api_location_training", "api"),
    ("api_weather", "api_weather_locations", "api"),
    ("api_weather", "api_weather_tasks", "api"),
    ("api_weather", "api_weather_calls", "api"),
    ("api_weather", "api_weather_requests", "api"),
    ("api_weather", "api_weather_hourly", "api"),
    ("api_weather", "api_weather_state", "api"),
    ("models", "model_training_runs", "model"),
    ("models", "model_versions", "model"),
    ("models", "model_artifact_blobs", "model"),
    ("models", "model_analysis_catalog", "model"),
    ("models", "model_analysis_variants", "model"),
    ("forecast", "forecast_auto_inputs", "prediction"),
    ("forecast", "forecast_auto_runs", "prediction"),
    ("forecast", "forecast_auto_outputs", "prediction"),
    ("forecast", "forecast_auto_workers", "prediction"),
    ("forecast", "forecast_lab_runs", "model"),
    ("forecast", "forecast_lab_models", "model"),
    ("forecast", "forecast_lab_workers", "model"),
    ("forecast", "predictions", "prediction"),
    ("ops", "ops_job_runs", "system"),
    ("ops", "ops_collector_state", "system"),
    ("ops", "ops_ingestion_history", "system"),
    ("ops", "ops_database_catalog", "system"),
    ("settlement", "settlements", "settlement"),
    ("settlement", "vpp_portfolios", "settlement"),
    ("settlement", "vpp_memberships", "settlement"),
    ("settlement", "vpp_settlements", "settlement"),
    ("web", "web_assets", "web"),
    ("api_generation", "measurements", "api"),
    ("api_market", "prices", "api"),
    ("api_weather", "service_forecasts", "api"),
    ("ops", "demo_observations", "system"),
    ("api_location", "assets", "api"),
    ("api_location", "providers", "api"),
    ("api_location", "weather_members", "api"),
]
STREAMS = [
    ("api_generation_koen_history", "koen", "history", "api_history_20220101_20261031/koen", "public"),
    ("api_generation_koen_live", "koen", "live", "continuous_collection/live/koen", "public"),
    ("api_generation_kospo_history", "kospo", "history", "api_history_20220101_20261031/kospo", "public"),
    ("api_generation_kospo_live", "kospo", "live", "continuous_collection/live/kospo", "public"),
    ("api_generation_komipo_history", "komipo", "history", "api_history_20220101_20261031/komipo", "public"),
    ("api_generation_komipo_live", "komipo", "live", "continuous_collection/live/komipo", "public"),
    ("api_generation_iwest_history", "iwest", "history", "api_history_20220101_20261031/iwest", "public"),
    ("api_generation_iwest_live", "iwest", "live", "continuous_collection/live/iwest", "public"),
    ("api_market_smp_history", "smp", "history", "api_history_20220101_20261031/smp", "public"),
    ("api_market_smp_live", "smp", "live", "continuous_collection/live/smp", "public"),
    ("api_generation_ewp_live", "ewp", "live", "continuous_collection/live/ewp", "public"),
    (
        "api_generation_iwest_recovery",
        "iwest",
        "recovery",
        "continuous_collection/recovery/iwest/raw/iwest",
        "public",
    ),
    (
        "api_generation_komipo_recovery",
        "komipo",
        "recovery",
        "continuous_collection/recovery/komipo/raw/komipo",
        "public",
    ),
    (
        "api_generation_koen_repair_20261127",
        "koen",
        "repair_20261127",
        "generation_gap_repair_20261127/raw/koen",
        "public",
    ),
    (
        "api_generation_kospo_repair_20261127",
        "kospo",
        "repair_20261127",
        "generation_gap_repair_20261127/raw/kospo",
        "public",
    ),
    (
        "api_generation_komipo_repair_20261127",
        "komipo",
        "repair_20261127",
        "generation_gap_repair_20261127/raw/komipo",
        "public",
    ),
    (
        "api_generation_iwest_repair_20261127",
        "iwest",
        "repair_20261127",
        "generation_gap_repair_20261127/raw/iwest",
        "public",
    ),
    ("api_usage", "usage", "usage", "public_api_usage", "usage"),
]

DOMAINS = ("api", "model", "prediction", "ess", "settlement", "system", "web")
RAW_COLUMNS = {
    "requests": "id TEXT PRIMARY KEY,status TEXT,path TEXT,metadata TEXT",
    "calls": "id BIGINT,at TEXT,day TEXT",
    "records": "day TEXT,resource TEXT,payload TEXT,fetched TEXT,request_id TEXT",
    "revisions": "day TEXT,resource TEXT,payload TEXT,fetched TEXT,request_id TEXT",
    "raw_responses": "path TEXT,body_gzip BYTEA NOT NULL,metadata JSONB NOT NULL",
}


def _path(value):
    conn = op.get_bind()
    db = conn.dialect.identifier_preparer.quote(
        conn.execute(sa.text("SELECT current_database()")).scalar_one()
    )
    conn.exec_driver_sql(f"ALTER DATABASE {db} SET search_path TO {value}")


def partition_name(stream, table):
    name = (
        "raw_"
        + stream.removeprefix("api_generation_").removeprefix("api_market_").removeprefix("api_")
        + "_"
        + table
    )
    return name if len(name) <= 52 else name[:31] + "_" + hashlib.sha256(name.encode()).hexdigest()[:20]


def _move_raw(conn, stream, table):
    target = partition_name(stream, table)
    # Local indexes/owned identity sequences used identical names in the old schemas.
    # Give them unique names before moving, preserving their OIDs and data files.
    indexes = (
        conn.execute(
            sa.text("SELECT indexrelid::regclass::text FROM pg_index WHERE indrelid=to_regclass(:table)"),
            {"table": stream + "." + table},
        )
        .scalars()
        .all()
    )
    for i, index in enumerate(indexes):
        op.execute(f'ALTER INDEX {index} RENAME TO "{target}_idx{i}"')
    sequence = (
        conn.execute(
            sa.text("SELECT pg_get_serial_sequence(:table,'id')"), {"table": stream + "." + table}
        ).scalar_one()
        if table == "calls" and stream != "api_usage"
        else None
    )
    if sequence:
        identity = conn.execute(
            sa.text(
                "SELECT attidentity FROM pg_attribute WHERE attrelid=to_regclass(:table) AND attname='id'"
            ),
            {"table": stream + "." + table},
        ).scalar_one()
        if identity:
            maximum = conn.execute(sa.text(f"SELECT coalesce(max(id),0) FROM {stream}.{table}")).scalar_one()
            last = conn.execute(sa.text(f"SELECT last_value FROM {sequence}")).scalar_one()
            op.execute(f"ALTER TABLE {stream}.{table} ALTER COLUMN id DROP IDENTITY")
            op.execute(f'CREATE SEQUENCE {stream}."{target}_seq" START WITH {max(maximum, last) + 1}')
            op.execute(
                f"ALTER TABLE {stream}.{table} ALTER COLUMN id SET DEFAULT nextval('{stream}.{target}_seq')"
            )
            op.execute(f'ALTER SEQUENCE {stream}."{target}_seq" OWNED BY {stream}.{table}.id')
        else:
            op.execute(f'ALTER SEQUENCE {sequence} RENAME TO "{target}_seq"')
    op.execute(f"ALTER TABLE {stream}.{table} ADD COLUMN stream_id TEXT NOT NULL DEFAULT '{stream}'")
    op.execute(
        f"ALTER TABLE {stream}.{table} ADD CONSTRAINT \"{target}_stream_ck\" CHECK(stream_id='{stream}')"
    )
    op.execute(f'ALTER TABLE {stream}.{table} RENAME TO "{target}"')
    op.execute(f'ALTER TABLE {stream}."{target}" SET SCHEMA api')
    if stream == "api_usage":
        op.execute(
            f'ALTER TABLE api."{target}" ADD FOREIGN KEY(stream_id) REFERENCES api.collection_streams(stream_id)'
        )
        return  # Usage quota tables have a different row shape; they remain dedicated api tables.
    op.execute(f"ALTER TABLE api.raw_{table} ATTACH PARTITION api.\"{target}\" FOR VALUES IN ('{stream}')")


def upgrade():
    conn = op.get_bind()
    for schema in DOMAINS:
        op.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
    for source, table, target in MOVES:
        if source == target:
            continue
        kind = conn.execute(
            sa.text("SELECT relkind FROM pg_class WHERE oid=to_regclass(:name)"),
            {"name": source + "." + table},
        ).scalar_one_or_none()
        if kind is None and table == "api_location_training":
            continue  # Optional derived view in fresh databases.
        if kind is None:
            raise RuntimeError(f"Missing source relation: {source}.{table}")
        op.execute(f'ALTER {"VIEW" if kind == "v" else "TABLE"} {source}.{table} SET SCHEMA "{target}"')
    op.execute("ALTER SEQUENCE api_data.observations_id_seq SET SCHEMA api")
    for name, key, display in [
        ("sync_plant_asset", "id", "name"),
        ("sync_resource_asset", "scope_id", "name"),
    ]:
        op.execute(f"""CREATE OR REPLACE FUNCTION api_location.{name}() RETURNS trigger LANGUAGE plpgsql AS $$
          BEGIN INSERT INTO api.assets VALUES(NEW.{key},coalesce(NEW.{display},NEW.{key}))
          ON CONFLICT(scope_id) DO UPDATE SET name=excluded.name; RETURN NEW; END $$""")
        op.execute(f"ALTER FUNCTION api_location.{name}() SET SCHEMA api")
    op.execute("""CREATE TABLE api.collection_streams(
        stream_id TEXT PRIMARY KEY,source TEXT NOT NULL,collection_mode TEXT NOT NULL,
        directory TEXT NOT NULL UNIQUE,kind TEXT NOT NULL CHECK(kind IN ('public','usage')));
        COMMENT ON TABLE api.collection_streams IS 'Source and collection mode; not separate database schemas.'""")
    for table, columns in RAW_COLUMNS.items():
        # Request IDs and record keys are unique within a stream, not across providers.
        op.execute(
            f"CREATE TABLE api.raw_{table} ({columns.replace(' PRIMARY KEY', '')},stream_id TEXT NOT NULL REFERENCES api.collection_streams(stream_id)) PARTITION BY LIST(stream_id)"
        )
    for stream, source, mode, directory, kind in STREAMS:
        conn.execute(
            sa.text("INSERT INTO api.collection_streams VALUES(:id,:source,:mode,:directory,:kind)"),
            dict(id=stream, source=source, mode=mode, directory=directory, kind=kind),
        )
        tables = (
            conn.execute(
                sa.text("SELECT tablename FROM pg_tables WHERE schemaname=:schema ORDER BY tablename"),
                dict(schema=stream),
            )
            .scalars()
            .all()
        )
        for table in tables:
            if table not in {*RAW_COLUMNS, "blocks"}:
                raise RuntimeError(f"Unexpected collector relation: {stream}.{table}")
            _move_raw(conn, stream, table)
        op.execute(f"DROP SCHEMA IF EXISTS {stream}")
    # Historical ledger IDs remain stable; namespace now records a collection stream.
    op.execute("""CREATE TABLE ess.optimization_runs(
        id VARCHAR(36) PRIMARY KEY,forecast_id INTEGER REFERENCES prediction.forecast_auto_outputs(id),
        status VARCHAR(20) NOT NULL CHECK(status IN ('running','completed','failed')),
        created_at TIMESTAMPTZ NOT NULL,finished_at TIMESTAMPTZ,error TEXT,
        request JSON NOT NULL,forecast_source JSON,price_source JSON,
        algorithm VARCHAR(100),expected_ess_net_krw DOUBLE PRECISION,
        CHECK((status='running' AND finished_at IS NULL) OR (status IN ('completed','failed') AND finished_at IS NOT NULL)));
        CREATE TABLE ess.dispatch_steps(
        run_id VARCHAR(36) NOT NULL REFERENCES ess.optimization_runs(id),
        path VARCHAR(10) NOT NULL CHECK(path IN ('forecast','actual')),hour_index INTEGER NOT NULL,
        generation_kwh DOUBLE PRECISION NOT NULL,price_krw_kwh DOUBLE PRECISION NOT NULL,
        charge_kwh DOUBLE PRECISION NOT NULL CHECK(charge_kwh>=0),
        discharge_kwh DOUBLE PRECISION NOT NULL CHECK(discharge_kwh>=0),soc_pct DOUBLE PRECISION NOT NULL CHECK(soc_pct BETWEEN 0 AND 100),
        detail JSON NOT NULL,PRIMARY KEY(run_id,path,hour_index));
        CREATE TABLE prediction.distributions(
        id VARCHAR(36) PRIMARY KEY,ess_run_id VARCHAR(36) NOT NULL UNIQUE REFERENCES ess.optimization_runs(id),
        forecast_id INTEGER REFERENCES prediction.forecast_auto_outputs(id),created_at TIMESTAMPTZ NOT NULL,document JSON NOT NULL);
        CREATE TABLE prediction.actual_comparisons(
        id VARCHAR(36) PRIMARY KEY,ess_run_id VARCHAR(36) NOT NULL UNIQUE REFERENCES ess.optimization_runs(id),
        forecast_id INTEGER REFERENCES prediction.forecast_auto_outputs(id),evaluated_at TIMESTAMPTZ NOT NULL,document JSON NOT NULL);
        CREATE INDEX ess_runs_created ON ess.optimization_runs(created_at);
        CREATE INDEX prediction_distributions_forecast ON prediction.distributions(forecast_id);
        CREATE INDEX prediction_comparisons_forecast ON prediction.actual_comparisons(forecast_id);
    """)
    op.execute("""CREATE OR REPLACE VIEW system.ops_database_catalog AS
      SELECT n.nspname AS schema_name,c.relname AS relation_name,n.nspname::text COLLATE "default" AS domain,
        CASE c.relkind WHEN 'v' THEN 'view' WHEN 'p' THEN 'partitioned table' ELSE 'table' END AS relation_type,
        c.reltuples::bigint AS estimated_rows,
        CASE WHEN c.relkind IN ('v','p') THEN 0::bigint ELSE pg_total_relation_size(c.oid) END AS total_bytes,
        obj_description(c.oid,'pg_class') AS description
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname IN ('api','model','prediction','ess','settlement','system','web','public') AND c.relkind IN ('r','p','v')""")
    for schema in (
        "api_data",
        "api_location",
        "api_generation",
        "api_market",
        "api_weather",
        "models",
        "forecast",
        "ops",
    ):
        # No CASCADE: a forgotten object blocks the migration instead of being deleted.
        op.execute(f"DROP SCHEMA {schema}")
    _path("public,api,model,prediction,ess,settlement,system,web")


def downgrade():
    conn = op.get_bind()
    # Never discard real optimization history to make an older app boot.
    if conn.execute(sa.text("SELECT count(*) FROM ess.optimization_runs")).scalar_one():
        raise RuntimeError("ESS history exists; export and explicitly archive it before downgrading 0011")
    for table in (
        "prediction.actual_comparisons",
        "prediction.distributions",
        "ess.dispatch_steps",
        "ess.optimization_runs",
    ):
        op.execute(f"DROP TABLE {table}")
    streams = conn.execute(sa.text("SELECT stream_id,kind FROM api.collection_streams")).all()
    for stream, kind in streams:
        if not stream.replace("_", "").isalnum():
            raise RuntimeError("Unexpected stream identifier")
        op.execute(f'CREATE SCHEMA "{stream}"')
        tables = ("calls", "blocks", "raw_responses") if kind == "usage" else tuple(RAW_COLUMNS)
        for table in tables:
            target = partition_name(stream, table)
            if not conn.execute(
                sa.text("SELECT to_regclass(:name)"), dict(name="api." + target)
            ).scalar_one():
                continue
            if kind != "usage":
                op.execute(f'ALTER TABLE api.raw_{table} DETACH PARTITION api."{target}"')
            op.execute(f'ALTER TABLE api."{target}" DROP COLUMN stream_id')
            op.execute(f'ALTER TABLE api."{target}" SET SCHEMA "{stream}"')
            op.execute(f'ALTER TABLE "{stream}"."{target}" RENAME TO "{table}"')
    for table in RAW_COLUMNS:
        op.execute(f"DROP TABLE api.raw_{table}")
    op.execute("DROP TABLE api.collection_streams")
    for source in sorted({source for source, _, _ in MOVES}):
        op.execute(f'CREATE SCHEMA IF NOT EXISTS "{source}"')
    for source, table, target in reversed(MOVES):
        if source == target:
            continue
        kind = conn.execute(
            sa.text("SELECT relkind FROM pg_class WHERE oid=to_regclass(:name)"),
            dict(name=target + "." + table),
        ).scalar_one_or_none()
        if kind is None and table == "api_location_training":
            continue
        op.execute(f'ALTER {"VIEW" if kind == "v" else "TABLE"} "{target}".{table} SET SCHEMA "{source}"')
    op.execute("ALTER SEQUENCE api.observations_id_seq SET SCHEMA api_data")
    for name, key in [("sync_plant_asset", "id"), ("sync_resource_asset", "scope_id")]:
        op.execute(f"""CREATE OR REPLACE FUNCTION api.{name}() RETURNS trigger LANGUAGE plpgsql AS $$
          BEGIN INSERT INTO api_location.assets VALUES(NEW.{key},coalesce(NEW.name,NEW.{key}))
          ON CONFLICT(scope_id) DO UPDATE SET name=excluded.name; RETURN NEW; END $$""")
        op.execute(f"ALTER FUNCTION api.{name}() SET SCHEMA api_location")
    op.execute("""CREATE OR REPLACE VIEW ops.ops_database_catalog AS
      SELECT n.nspname AS schema_name,c.relname AS relation_name,
        CASE WHEN n.nspname LIKE 'api_generation_%' THEN 'api_raw_generation'
             WHEN n.nspname LIKE 'api_market_%' THEN 'api_raw_market'
             WHEN n.nspname='api_usage' THEN 'api_raw_usage' ELSE n.nspname::text END COLLATE "default" AS domain,
        CASE c.relkind WHEN 'v' THEN 'view' ELSE 'table' END AS relation_type,c.reltuples::bigint AS estimated_rows,
        CASE WHEN c.relkind='v' THEN 0::bigint ELSE pg_total_relation_size(c.oid) END AS total_bytes,
        obj_description(c.oid,'pg_class') AS description
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE c.relkind IN ('r','p','v') AND (n.nspname LIKE 'api_%' OR n.nspname IN ('public','models','forecast','ops','settlement','web'))""")
    for schema in ("api", "model", "prediction", "ess", "system"):
        op.execute(f"DROP SCHEMA {schema}")
    _path(
        "public,api_data,api_location,api_generation,api_market,api_weather,models,forecast,ops,settlement,web"
    )
