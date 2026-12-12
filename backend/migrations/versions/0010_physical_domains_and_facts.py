"""Split measured facts, introduce asset identities and move physical domain storage.

Revision: 0010
Revises: 0009
"""
from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

TABLE_SCHEMAS = {'api_observations': 'api_data',
 'api_dataset_rows': 'api_data',
 'api_plants': 'api_location',
 'api_resources': 'api_location',
 'api_location_points': 'api_location',
 'api_location_audits': 'api_location',
 'api_location_sources': 'api_location',
 'api_location_training': 'api_location',
 'api_weather_locations': 'api_weather',
 'api_weather_tasks': 'api_weather',
 'api_weather_calls': 'api_weather',
 'api_weather_requests': 'api_weather',
 'api_weather_hourly': 'api_weather',
 'api_weather_state': 'api_weather',
 'model_training_runs': 'models',
 'model_versions': 'models',
 'model_artifact_blobs': 'models',
 'model_analysis_catalog': 'models',
 'model_analysis_variants': 'models',
 'forecast_auto_inputs': 'forecast',
 'forecast_auto_runs': 'forecast',
 'forecast_auto_outputs': 'forecast',
 'forecast_auto_workers': 'forecast',
 'forecast_lab_runs': 'forecast',
 'forecast_lab_models': 'forecast',
 'forecast_lab_workers': 'forecast',
 'predictions': 'forecast',
 'ops_job_runs': 'ops',
 'ops_collector_state': 'ops',
 'ops_ingestion_history': 'ops',
 'ops_database_catalog': 'ops',
 'settlements': 'settlement',
 'vpp_portfolios': 'settlement',
 'vpp_memberships': 'settlement',
 'vpp_settlements': 'settlement',
 'web_assets': 'web'}
DOMAINS = ('api_data', 'api_location', 'api_generation', 'api_market', 'api_weather', 'models', 'forecast', 'ops', 'settlement', 'web')
SEARCH_PATH = 'public,api_data,api_location,api_generation,api_market,api_weather,models,forecast,ops,settlement,web'
BOOTSTRAP = "\nCREATE TABLE IF NOT EXISTS public.api_weather_locations(\n location_id TEXT PRIMARY KEY,latitude DOUBLE PRECISION NOT NULL,longitude DOUBLE PRECISION NOT NULL,\n members JSONB NOT NULL,updated_at TIMESTAMPTZ NOT NULL DEFAULT now());\nCREATE TABLE IF NOT EXISTS public.api_weather_tasks(\n task_id TEXT PRIMARY KEY,location_id TEXT NOT NULL,model TEXT NOT NULL,lead_days INTEGER NOT NULL,\n start_date DATE NOT NULL,end_date DATE NOT NULL,state TEXT NOT NULL DEFAULT 'pending',\n attempts INTEGER NOT NULL DEFAULT 0,due_at TIMESTAMPTZ NOT NULL DEFAULT now(),\n request_id TEXT,error TEXT,coverage JSONB);\nCREATE INDEX IF NOT EXISTS open_meteo_tasks_due ON public.api_weather_tasks(state,due_at,start_date);\nCREATE TABLE IF NOT EXISTS public.api_weather_calls(\n id BIGSERIAL PRIMARY KEY,at TIMESTAMPTZ NOT NULL,cost DOUBLE PRECISION NOT NULL,\n mode TEXT NOT NULL,status TEXT NOT NULL);\nCREATE INDEX IF NOT EXISTS open_meteo_calls_at ON public.api_weather_calls(at);\nCREATE TABLE IF NOT EXISTS public.api_weather_requests(\n request_id TEXT PRIMARY KEY,task_id TEXT,location_id TEXT NOT NULL,model TEXT NOT NULL,\n mode TEXT NOT NULL,lead_days INTEGER,requested_at TIMESTAMPTZ NOT NULL,received_at TIMESTAMPTZ NOT NULL,\n model_initialised_at TIMESTAMPTZ,provider_available_at TIMESTAMPTZ,\n params JSONB NOT NULL,metadata JSONB NOT NULL,body_gzip BYTEA NOT NULL,sha256 TEXT NOT NULL,\n coverage JSONB NOT NULL);\nCREATE INDEX IF NOT EXISTS open_meteo_requests_live ON public.api_weather_requests(mode,model,received_at);\nCREATE TABLE IF NOT EXISTS public.api_weather_hourly(\n request_id TEXT NOT NULL REFERENCES public.api_weather_requests(request_id),\n location_id TEXT NOT NULL,model TEXT NOT NULL,mode TEXT NOT NULL,lead_days INTEGER,\n target_at TIMESTAMPTZ NOT NULL,reference_at TIMESTAMPTZ,\n received_at TIMESTAMPTZ NOT NULL,variables JSONB NOT NULL,units JSONB NOT NULL,\n missing_variables JSONB NOT NULL,PRIMARY KEY(request_id,target_at));\nCREATE INDEX IF NOT EXISTS open_meteo_hourly_target ON public.api_weather_hourly(location_id,model,target_at);\nCREATE TABLE IF NOT EXISTS public.api_weather_state(\n key TEXT PRIMARY KEY,document JSONB NOT NULL,updated_at TIMESTAMPTZ NOT NULL DEFAULT now());\n\nCREATE TABLE IF NOT EXISTS public.api_location_points(\n    source TEXT NOT NULL,resource TEXT NOT NULL,scope_id TEXT NOT NULL,\n    latitude DOUBLE PRECISION NOT NULL CHECK(latitude BETWEEN -90 AND 90),\n    longitude DOUBLE PRECISION NOT NULL CHECK(longitude BETWEEN -180 AND 180),\n    status TEXT NOT NULL,provenance JSONB NOT NULL,updated_at TIMESTAMPTZ DEFAULT now(),\n    PRIMARY KEY(source,resource));\n\nCREATE TABLE IF NOT EXISTS public.api_resources(source TEXT NOT NULL,resource TEXT NOT NULL,scope_id TEXT NOT NULL,name TEXT,first_delivery_date TEXT,last_delivery_date TEXT,metadata JSONB NOT NULL,PRIMARY KEY(source,resource));\nCREATE TABLE IF NOT EXISTS public.ops_ingestion_history(namespace TEXT NOT NULL,object_name TEXT NOT NULL,row_count BIGINT NOT NULL,migrated_at TIMESTAMPTZ DEFAULT now(),PRIMARY KEY(namespace,object_name));\nCREATE TABLE IF NOT EXISTS public.ops_collector_state(name TEXT PRIMARY KEY,document JSONB NOT NULL,updated_at TIMESTAMPTZ DEFAULT now());\nCREATE TABLE IF NOT EXISTS public.api_dataset_rows(dataset TEXT NOT NULL,row_number BIGINT NOT NULL,payload JSONB NOT NULL,PRIMARY KEY(dataset,row_number));\nCREATE TABLE IF NOT EXISTS public.api_location_audits(source TEXT NOT NULL,resource TEXT NOT NULL,document JSONB NOT NULL,updated_at TIMESTAMPTZ DEFAULT now(),PRIMARY KEY(source,resource));\nCREATE TABLE IF NOT EXISTS public.api_location_sources(sha256 TEXT PRIMARY KEY,name TEXT NOT NULL,body_gzip BYTEA NOT NULL,received_at TIMESTAMPTZ DEFAULT now());\n"
CORE_COLUMNS = 'id,source,record_key,kind,scope_id,observed_at,issued_at,available_at,"values",is_demo,collected_at'
FACTS = (("api_generation", "measurements", "kind='generation' AND NOT is_demo"),
         ("api_market", "prices", "kind='market' AND NOT is_demo"),
         ("api_weather", "service_forecasts", "kind='weather_forecast' AND NOT is_demo"),
         ("ops", "demo_observations", "is_demo"))


TYPED_DDL = {'measurements': 'ALTER TABLE api_generation.measurements\n'
                 '        ADD raw_value DOUBLE PRECISION GENERATED ALWAYS AS\n'
                 '            (CASE WHEN jsonb_typeof("values"::jsonb->\'generation_kwh\')=\'number\' THEN '
                 '("values"->>\'generation_kwh\')::double precision\n'
                 '                  WHEN jsonb_typeof("values"::jsonb->\'generation_raw\')=\'number\' THEN '
                 '("values"->>\'generation_raw\')::double precision\n'
                 '                  WHEN jsonb_typeof("values"::jsonb->\'generation_w\')=\'number\' THEN '
                 '("values"->>\'generation_w\')::double precision END) STORED,\n'
                 '        ADD value_unit TEXT GENERATED ALWAYS AS\n'
                 '            (CASE WHEN jsonb_typeof("values"::jsonb->\'generation_kwh\')=\'number\' THEN '
                 "'kWh'\n"
                 '                  WHEN source=\'ewp_solar\' AND "values"->>\'source_dataset\'=\'15099650\' '
                 "THEN 'Wh' ELSE 'unverified' END) STORED",
 'prices': 'ALTER TABLE api_market.prices ADD price_krw_kwh DOUBLE PRECISION GENERATED ALWAYS AS\n'
           '            (CASE WHEN jsonb_typeof("values"::jsonb->\'smp_krw_kwh\')=\'number\' THEN '
           '("values"->>\'smp_krw_kwh\')::double precision END) STORED',
 'service_forecasts': 'ALTER TABLE api_weather.service_forecasts ADD request_id TEXT GENERATED ALWAYS AS '
                      '("values"->>\'request_id\') STORED'}

def _schema_path(value):
    conn = op.get_bind()
    database = conn.execute(sa.text("SELECT current_database()")).scalar_one()
    quoted = conn.dialect.identifier_preparer.quote(database)
    conn.exec_driver_sql(f"ALTER DATABASE {quoted} SET search_path TO {value}")


def _fk(table, name, definition):
    op.execute(f'ALTER TABLE {table} ADD CONSTRAINT {name} {definition} DEFERRABLE INITIALLY DEFERRED NOT VALID')
    op.execute(f'ALTER TABLE {table} VALIDATE CONSTRAINT {name}')


def upgrade():
    conn = op.get_bind()
    conn.exec_driver_sql("SET LOCAL lock_timeout='8s'")
    for statement in BOOTSTRAP.split(';'):
        if statement.strip():
            conn.exec_driver_sql(statement)
    for schema in DOMAINS:
        conn.exec_driver_sql(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
    for table, schema in TABLE_SCHEMAS.items():
        if table == 'api_observations':
            continue
        kind = conn.execute(sa.text("SELECT relkind FROM pg_class WHERE relnamespace='public'::regnamespace AND relname=:name"), {"name":table}).scalar()
        if kind:
            noun = 'VIEW' if kind == 'v' else 'TABLE'
            conn.exec_driver_sql(f'ALTER {noun} public."{table}" SET SCHEMA "{schema}"')
    op.execute("LOCK TABLE public.api_observations IN ACCESS EXCLUSIVE MODE")
    unsupported = conn.execute(sa.text("SELECT DISTINCT kind FROM public.api_observations WHERE NOT is_demo AND kind NOT IN ('generation','market','weather_forecast')")).all()
    if unsupported:
        raise RuntimeError(f'Unmapped fact kinds: {unsupported}')
    op.execute("""CREATE TABLE api_location.providers(
        api_source TEXT PRIMARY KEY,service_source TEXT NOT NULL UNIQUE,name TEXT NOT NULL,kind TEXT NOT NULL,UNIQUE(service_source,kind));
        INSERT INTO api_location.providers VALUES
        ('koen','koen_solar','남동발전','generation'),('kospo','kospo_solar','남부발전','generation'),
        ('komipo','komipo_solar','중부발전','generation'),('iwest','iwest_generation','서부발전','generation'),
        ('ewp','ewp_solar','동서발전','generation'),('smp','kpx_smp','전력거래소','market'),
        ('gfs','open_meteo_gfs_global','NOAA GFS','weather_forecast'),('jma','open_meteo_jma_gsm','JMA GSM','weather_forecast');
        CREATE TABLE api_location.assets(scope_id TEXT PRIMARY KEY,name TEXT NOT NULL);
        INSERT INTO api_location.assets SELECT scope_id,max(coalesce(name,scope_id))
            FROM api_location.api_resources GROUP BY scope_id;
        INSERT INTO api_location.assets SELECT id,name FROM api_location.api_plants
            ON CONFLICT(scope_id) DO UPDATE SET name=excluded.name;
        INSERT INTO api_location.assets SELECT scope_id,max(coalesce(plant->>'name',scope_id))
            FROM forecast.forecast_lab_runs GROUP BY scope_id ON CONFLICT DO NOTHING;
        ALTER TABLE api_location.api_resources ADD service_source TEXT GENERATED ALWAYS AS
            (CASE source WHEN 'koen' THEN 'koen_solar' WHEN 'kospo' THEN 'kospo_solar'
             WHEN 'komipo' THEN 'komipo_solar' WHEN 'iwest' THEN 'iwest_generation'
             WHEN 'ewp' THEN 'ewp_solar' END) STORED;
        ALTER TABLE api_location.api_resources ADD CONSTRAINT resource_provider_asset_identity UNIQUE(service_source,scope_id);
        CREATE FUNCTION api_location.sync_resource_asset() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          INSERT INTO api_location.assets VALUES(NEW.scope_id,coalesce(NEW.name,NEW.scope_id))
          ON CONFLICT(scope_id) DO UPDATE SET name=excluded.name;
          RETURN NEW;
        END $$;
        CREATE TRIGGER resource_asset BEFORE INSERT OR UPDATE OF scope_id,name
            ON api_location.api_resources FOR EACH ROW EXECUTE FUNCTION api_location.sync_resource_asset();
        CREATE FUNCTION api_location.sync_plant_asset() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          INSERT INTO api_location.assets VALUES(NEW.id,NEW.name)
          ON CONFLICT(scope_id) DO UPDATE SET name=excluded.name;
          RETURN NEW;
        END $$;
        CREATE TRIGGER plant_asset BEFORE INSERT OR UPDATE OF id,name
            ON api_location.api_plants FOR EACH ROW EXECUTE FUNCTION api_location.sync_plant_asset();
    """)
    # Facts are copied under an exclusive lock. The original JSON is retained
    # losslessly; typed columns expose numerical values without asserting unknown units.
    sequence = conn.execute(sa.text("SELECT pg_get_serial_sequence('public.api_observations','id')")).scalar()
    if sequence:
        conn.exec_driver_sql(f'ALTER SEQUENCE {sequence} OWNED BY NONE')
        conn.exec_driver_sql(f'ALTER SEQUENCE {sequence} SET SCHEMA api_data')
    total = conn.execute(sa.text("SELECT count(*) FROM public.api_observations")).scalar_one()
    copied = 0
    for schema, table, predicate in FACTS:
        name = schema + '.' + table
        op.execute(f'CREATE TABLE {name} (LIKE public.api_observations INCLUDING DEFAULTS INCLUDING CONSTRAINTS)')
        if table in TYPED_DDL:
            op.execute(TYPED_DDL[table])
        op.execute(f'ALTER TABLE {name} ADD CHECK ({predicate})')
        op.execute(f'INSERT INTO {name} ({CORE_COLUMNS}) SELECT {CORE_COLUMNS} FROM public.api_observations WHERE {predicate}')
        copied += conn.execute(sa.text(f'SELECT count(*) FROM {name}')).scalar_one()
        op.execute(f'ALTER TABLE {name} ADD PRIMARY KEY(id), ADD UNIQUE(source,record_key)')
        op.execute(f'CREATE INDEX {table}_scope_time ON {name}(scope_id,source,observed_at) INCLUDE(available_at,collected_at)')
        op.execute(f'CREATE INDEX {table}_source_time ON {name}(source,observed_at)')
    if copied != total:
        raise RuntimeError(f'Fact migration row mismatch: {total} -> {copied}')
    _fk('api_location.api_resources','resources_provider_fk','FOREIGN KEY(source) REFERENCES api_location.providers(api_source)')
    _fk('api_location.api_resources','resources_asset_fk','FOREIGN KEY(scope_id) REFERENCES api_location.assets(scope_id)')
    _fk('api_location.api_plants','plants_asset_fk','FOREIGN KEY(id) REFERENCES api_location.assets(scope_id)')
    _fk('api_location.api_location_points','points_resource_fk','FOREIGN KEY(source,resource) REFERENCES api_location.api_resources(source,resource)')
    _fk('api_generation.measurements','measurements_asset_fk','FOREIGN KEY(source,scope_id) REFERENCES api_location.api_resources(service_source,scope_id)')
    _fk('api_generation.measurements','measurements_provider_fk','FOREIGN KEY(source,kind) REFERENCES api_location.providers(service_source,kind)')
    _fk('api_market.prices','prices_provider_fk','FOREIGN KEY(source,kind) REFERENCES api_location.providers(service_source,kind)')
    _fk('api_weather.service_forecasts','service_forecasts_provider_fk','FOREIGN KEY(source,kind) REFERENCES api_location.providers(service_source,kind)')
    _fk('api_weather.service_forecasts','service_forecasts_request_fk','FOREIGN KEY(request_id) REFERENCES api_weather.api_weather_requests(request_id)')
    _fk('forecast.forecast_auto_outputs','outputs_asset_fk','FOREIGN KEY(source,scope_id) REFERENCES api_location.api_resources(service_source,scope_id)')
    _fk('forecast.forecast_auto_outputs','outputs_provider_fk','FOREIGN KEY(source) REFERENCES api_location.providers(service_source)')
    op.execute('ALTER TABLE models.model_versions ADD CONSTRAINT model_identity UNIQUE(version,sha256)')
    _fk('forecast.forecast_auto_runs','auto_model_identity_fk','FOREIGN KEY(model_id,model_sha256) REFERENCES models.model_versions(version,sha256)')
    op.execute("""INSERT INTO api_location.assets(scope_id,name)
            SELECT m->>'scope_id',max(coalesce(m->>'name',m->>'scope_id'))
            FROM api_weather.api_weather_locations l CROSS JOIN LATERAL jsonb_array_elements(l.members) m
            WHERE m->>'scope_id' IS NOT NULL GROUP BY m->>'scope_id' ON CONFLICT DO NOTHING;
        CREATE VIEW api_location.weather_members AS
            SELECT DISTINCT l.location_id,m->>'scope_id' AS scope_id,coalesce(m->>'source','') AS source,
                coalesce(m->>'resource_id','') AS resource
            FROM api_weather.api_weather_locations l CROSS JOIN LATERAL jsonb_array_elements(l.members) m
            JOIN api_location.assets a ON a.scope_id=m->>'scope_id';
    """)
    # The application query contract survives as a read-only UNION ALL view.
    # Every writer is explicitly routed to a real fact table, never this view.
    union = ' UNION ALL '.join(f'SELECT {CORE_COLUMNS} FROM {s}.{t}' for s,t,_ in FACTS)
    op.execute(f'CREATE VIEW api_data.api_observations AS {union}')
    op.execute('DROP TABLE public.api_observations')
    op.execute("COMMENT ON VIEW api_data.api_observations IS 'Read-only compatibility view over separate typed generation, market, weather and demo facts.'")
    op.execute("""CREATE OR REPLACE VIEW ops.ops_database_catalog AS
        SELECT n.nspname AS schema_name,c.relname AS relation_name,
            CASE WHEN n.nspname LIKE 'api_generation_%' THEN 'api_raw_generation'
                 WHEN n.nspname LIKE 'api_market_%' THEN 'api_raw_market'
                 WHEN n.nspname='api_usage' THEN 'api_raw_usage' ELSE n.nspname::text END COLLATE "default" AS domain,
            CASE c.relkind WHEN 'v' THEN 'view' ELSE 'table' END AS relation_type,
            c.reltuples::bigint AS estimated_rows,
            CASE WHEN c.relkind='v' THEN 0::bigint ELSE pg_total_relation_size(c.oid) END AS total_bytes,
            obj_description(c.oid,'pg_class') AS description
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE c.relkind IN ('r','p','v') AND (n.nspname LIKE 'api_%' OR n.nspname IN
            ('public','models','forecast','ops','settlement','web'))
    """)
    _schema_path(SEARCH_PATH)
    for schema, table, _ in FACTS:
        op.execute(f'ANALYZE {schema}.{table}')


def downgrade():
    conn = op.get_bind()
    conn.exec_driver_sql("SET LOCAL lock_timeout='8s'")
    op.execute('CREATE TABLE public.api_observations AS SELECT * FROM api_data.api_observations WITH NO DATA')
    op.execute(f'INSERT INTO public.api_observations SELECT {CORE_COLUMNS} FROM api_data.api_observations')
    op.execute("ALTER TABLE public.api_observations ALTER id SET DEFAULT nextval('api_data.observations_id_seq'), ADD PRIMARY KEY(id), ADD UNIQUE(source,record_key)")
    for column in CORE_COLUMNS.replace('"','').split(','):
        if column != 'issued_at':
            op.execute(f'ALTER TABLE public.api_observations ALTER COLUMN "{column}" SET NOT NULL')
    for table,name in [
        ('api_location.api_resources','resources_provider_fk'),('api_location.api_resources','resources_asset_fk'),
        ('api_location.api_plants','plants_asset_fk'),('api_location.api_location_points','points_resource_fk'),
        ('forecast.forecast_auto_outputs','outputs_asset_fk'),('forecast.forecast_auto_outputs','outputs_provider_fk'),
        ('forecast.forecast_auto_runs','auto_model_identity_fk')]:
        op.execute(f'ALTER TABLE {table} DROP CONSTRAINT {name}')
    op.execute('ALTER TABLE models.model_versions DROP CONSTRAINT model_identity')
    op.execute('DROP TRIGGER resource_asset ON api_location.api_resources')
    op.execute('DROP TRIGGER plant_asset ON api_location.api_plants')
    op.execute('DROP FUNCTION api_location.sync_resource_asset()')
    op.execute('DROP FUNCTION api_location.sync_plant_asset()')
    op.execute('DROP VIEW api_location.weather_members')
    op.execute('DROP VIEW api_data.api_observations')
    for schema,table,_ in FACTS:
        op.execute(f'DROP TABLE {schema}.{table}')
    op.execute('ALTER TABLE api_location.api_resources DROP COLUMN service_source')
    op.execute('DROP TABLE api_location.assets')
    op.execute('DROP TABLE api_location.providers')
    op.execute('ALTER SEQUENCE api_data.observations_id_seq SET SCHEMA public')
    op.execute('ALTER SEQUENCE public.observations_id_seq OWNED BY public.api_observations.id')
    for table,schema in TABLE_SCHEMAS.items():
        if table == 'api_observations':
            continue
        kind = conn.execute(sa.text("SELECT relkind FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=:schema AND c.relname=:name"),{'schema':schema,'name':table}).scalar()
        if kind:
            noun = 'VIEW' if kind == 'v' else 'TABLE'
            op.execute(f'ALTER {noun} "{schema}"."{table}" SET SCHEMA public')
    for schema in reversed(DOMAINS):
        op.execute(f'DROP SCHEMA "{schema}"')
    _schema_path('public')
