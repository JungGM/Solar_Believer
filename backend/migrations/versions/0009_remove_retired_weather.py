"""Remove retired KMA storage and continuation markers.

Revision: 0009
Revises: 0008
"""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

RETIRED_SCHEMAS = ("api_weather_kma_history", "api_weather_kma_live", "api_weather_kma_hub")


def upgrade():
    conn = op.get_bind()
    conn.exec_driver_sql("SET LOCAL lock_timeout='8s'")
    for schema in RETIRED_SCHEMAS:
        # No unrelated table may be removed through an unexpected dependency.
        external = conn.execute(sa.text("""SELECT conname FROM pg_constraint
            WHERE contype='f' AND confrelid IN
                (SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=:schema)
            AND conrelid NOT IN
                (SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=:schema)
            """), {"schema": schema}).all()
        if external:
            raise RuntimeError(f"Unexpected external references to retired schema {schema}")
        conn.exec_driver_sql(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
    op.execute("DROP TABLE IF EXISTS public.api_weather_kma_grids")
    inspector = sa.inspect(conn)
    if inspector.has_table("api_observations", schema="public"):
        op.execute("DELETE FROM public.api_observations WHERE source LIKE 'kma_%' OR source='forecast'")
    if inspector.has_table("api_dataset_rows", schema="public"):
        op.execute("DELETE FROM public.api_dataset_rows WHERE lower(dataset) LIKE '%kma%' OR lower(dataset) LIKE '%asos%' OR dataset LIKE '%기상청%'")
    if inspector.has_table("ops_collector_state", schema="public"):
        op.execute("DELETE FROM public.ops_collector_state WHERE name LIKE 'kma_hub/%' OR name LIKE 'continuous_collection/forecast_%'")
    if inspector.has_table("ops_ingestion_history", schema="public"):
        op.execute("DELETE FROM public.ops_ingestion_history WHERE namespace IN ('api_weather_kma_history','api_weather_kma_live','api_weather_kma_hub','collector_0608af7ee96d11834a6c','collector_5335406269cf3a3964d1','collector_f4866e64c967937a22ed') OR lower(object_name) LIKE '%kma%'")
    if inspector.has_table("calls", schema="api_usage"):
        op.execute("DELETE FROM api_usage.calls WHERE source IN ('forecast','kma','kma_hub')")
    if inspector.has_table("blocks", schema="api_usage"):
        op.execute("DELETE FROM api_usage.blocks WHERE source IN ('forecast','kma','kma_hub')")


def downgrade():
    raise RuntimeError("Retired weather data is not recreated. Restore an explicit pre-removal backup if required.")
