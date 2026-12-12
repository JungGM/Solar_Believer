"""Physical domain storage contract; public contains only the migration version."""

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

DOMAIN_SCHEMAS = ('api_data', 'api_location', 'api_generation', 'api_market', 'api_weather', 'models', 'forecast', 'ops', 'settlement', 'web')
SEARCH_PATH = 'public,api_data,api_location,api_generation,api_market,api_weather,models,forecast,ops,settlement,web'

FACT_TABLES = {"generation": ("api_generation", "measurements"), "market": ("api_market", "prices"),
               "weather_forecast": ("api_weather", "service_forecasts")}


def fact_table(kind, is_demo=False):
    if is_demo:
        return "ops", "demo_observations"
    if kind not in FACT_TABLES:
        raise ValueError("Unsupported observation kind")
    return FACT_TABLES[kind]

TABLE_SCHEMAS.update({"measurements":"api_generation", "prices":"api_market", "service_forecasts":"api_weather",
                      "demo_observations":"ops", "assets":"api_location", "providers":"api_location",
                      "weather_members":"api_location"})
