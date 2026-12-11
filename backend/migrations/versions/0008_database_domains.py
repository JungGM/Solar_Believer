"""Organize API, model, forecast and operational storage without copying rows.

Revision: 0008
Revises: 0007
"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

# Frozen constants: old migrations must not change when collector code evolves.
TABLE_RENAMES = {'observations': 'api_observations',
 'plants': 'api_plants',
 'collector_resource_registry': 'api_resources',
 'collector_resource_locations': 'api_location_points',
 'collector_resource_location_audits': 'api_location_audits',
 'collector_location_sources': 'api_location_sources',
 'collector_training_locations': 'api_location_training',
 'collector_runtime_state': 'ops_collector_state',
 'collector_migrations': 'ops_ingestion_history',
 'source_dataset_rows': 'api_dataset_rows',
 'weather_forecast_grids': 'api_weather_kma_grids',
 'open_meteo_hourly': 'api_weather_hourly',
 'open_meteo_locations': 'api_weather_locations',
 'open_meteo_requests': 'api_weather_requests',
 'open_meteo_tasks': 'api_weather_tasks',
 'open_meteo_calls': 'api_weather_calls',
 'open_meteo_state': 'api_weather_state',
 'training_runs': 'model_training_runs',
 'job_runs': 'ops_job_runs',
 'auto_forecast_inputs': 'forecast_auto_inputs',
 'auto_forecast_runs': 'forecast_auto_runs',
 'auto_forecast_outputs': 'forecast_auto_outputs',
 'auto_forecast_workers': 'forecast_auto_workers',
 'forecast_experiments': 'forecast_lab_runs',
 'forecast_experiment_models': 'forecast_lab_models',
 'prediction_lab_workers': 'forecast_lab_workers'}

SCHEMA_RENAMES = {'collector_dda31b4676408df87828': 'api_generation_koen_history',
 'collector_fd26c812fa42f9062b85': 'api_generation_koen_live',
 'collector_78f68a7c174d4c3024a9': 'api_generation_kospo_history',
 'collector_a816e31de3878372bd19': 'api_generation_kospo_live',
 'collector_a5071eac0b210936e0d1': 'api_generation_komipo_history',
 'collector_c5cf40e1cb825a71101d': 'api_generation_komipo_live',
 'collector_ef65b7002b17f3f40fab': 'api_generation_iwest_history',
 'collector_1fa5ade7e050aa5f97d2': 'api_generation_iwest_live',
 'collector_1594a67251fd9813f9de': 'api_market_smp_history',
 'collector_94265ecb81fe2ae0754d': 'api_market_smp_live',
 'collector_0608af7ee96d11834a6c': 'api_weather_kma_history',
 'collector_5335406269cf3a3964d1': 'api_weather_kma_live',
 'collector_7c22670c007270acdbe1': 'api_generation_ewp_live',
 'collector_175a84630353eff8e8a7': 'api_generation_iwest_recovery',
 'collector_6c0d95519e1c85c1b672': 'api_generation_komipo_recovery',
 'collector_2f911a0c315566f5ec78': 'api_generation_koen_repair_20261127',
 'collector_388fc859035b79f1b386': 'api_generation_kospo_repair_20261127',
 'collector_b1ed7a4606ab60d0eef2': 'api_generation_komipo_repair_20261127',
 'collector_fe44e34a2b484db5ff1e': 'api_generation_iwest_repair_20261127',
 'collector_ae283100f9caac1589e5': 'api_usage',
 'collector_f4866e64c967937a22ed': 'api_weather_kma_hub'}


def _rename(tables, schemas):
    conn = op.get_bind()
    conn.execute(sa.text("SET LOCAL lock_timeout = '8s'"))
    # Validate every collision before mutating anything. Alembic runs this atomically.
    for old, new in schemas.items():
        exists = conn.execute(sa.text("SELECT nspname FROM pg_namespace WHERE nspname IN (:a,:b)"),
                              {"a": old, "b": new}).scalars().all()
        if old in exists and new in exists:
            raise RuntimeError(f"Both schemas exist: {old}, {new}; resolve before migrating")
    for old, new in tables.items():
        names = conn.execute(sa.text("SELECT relname FROM pg_class WHERE relnamespace='public'::regnamespace "
                                     "AND relname IN (:a,:b)"), {"a": old, "b": new}).scalars().all()
        if old in names and new in names:
            raise RuntimeError(f"Both relations exist: {old}, {new}; resolve before migrating")
    for old, new in schemas.items():
        if sa.inspect(conn).has_schema(old):
            conn.exec_driver_sql(f'ALTER SCHEMA "{old}" RENAME TO "{new}"')
    for old, new in tables.items():
        kind = conn.execute(sa.text("SELECT relkind FROM pg_class WHERE relnamespace='public'::regnamespace "
                                    "AND relname=:name"), {"name": old}).scalar()
        if kind:
            relation = "VIEW" if kind == "v" else "TABLE"
            conn.exec_driver_sql(f'ALTER {relation} public."{old}" RENAME TO "{new}"')
    # Continuation markers contain schema names as values. Keep them aligned to
    # avoid replaying an already completed ingestion after the physical rename.
    history = "ops_ingestion_history" if "collector_migrations" in tables else "collector_migrations"
    if sa.inspect(conn).has_table(history, schema="public"):
        for old, new in schemas.items():
            conn.execute(sa.text(f'UPDATE public."{history}" SET namespace=:new WHERE namespace=:old'),
                         {"old": old, "new": new})


def upgrade():
    _rename(TABLE_RENAMES, SCHEMA_RENAMES)
    op.execute("""CREATE VIEW public.ops_database_catalog AS
        SELECT n.nspname AS schema_name, c.relname AS relation_name,
            CASE WHEN n.nspname LIKE 'api_generation_%' THEN 'api_generation'
                 WHEN n.nspname LIKE 'api_weather_%' THEN 'api_weather'
                 WHEN n.nspname LIKE 'api_market_%' THEN 'api_market'
                 WHEN n.nspname LIKE 'api_%' THEN 'api_collection'
                 WHEN c.relname LIKE 'api_weather_%' THEN 'api_weather'
                 WHEN c.relname LIKE 'api_location_%' OR c.relname IN ('api_plants','api_resources') THEN 'api_location'
                 WHEN c.relname LIKE 'api_%' THEN 'api_data'
                 WHEN c.relname LIKE 'model_%' THEN 'model'
                 WHEN c.relname LIKE 'forecast_%' OR c.relname='predictions' THEN 'forecast'
                 WHEN c.relname LIKE 'vpp_%' OR c.relname='settlements' THEN 'settlement_vpp'
                 WHEN c.relname LIKE 'web_%' THEN 'web'
                 ELSE 'ops' END AS domain,
            CASE c.relkind WHEN 'v' THEN 'view' ELSE 'table' END AS relation_type,
            c.reltuples::bigint AS estimated_rows,
            CASE WHEN c.relkind='v' THEN 0::bigint ELSE pg_total_relation_size(c.oid) END AS total_bytes,
            obj_description(c.oid,'pg_class') AS description
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE c.relkind IN ('r','p','v') AND
            (n.nspname='public' OR n.nspname LIKE 'api_%')
    """)
    op.execute("COMMENT ON VIEW public.ops_database_catalog IS 'Domain inventory. Row estimates are statistics, not exact counts.'")


def downgrade():
    op.execute("DROP VIEW IF EXISTS public.ops_database_catalog")
    _rename({v:k for k,v in TABLE_RENAMES.items()}, {v:k for k,v in SCHEMA_RENAMES.items()})
