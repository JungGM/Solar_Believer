"""Seven physical application domains. Collector partitions also live in api."""

TABLE_SCHEMAS = {
    "api_dataset_rows": "api",
    "api_location_audits": "api",
    "api_location_points": "api",
    "api_location_sources": "api",
    "api_location_training": "api",
    "api_observations": "api",
    "api_plants": "api",
    "api_resources": "api",
    "api_weather_calls": "api",
    "api_weather_hourly": "api",
    "api_weather_locations": "api",
    "api_weather_requests": "api",
    "api_weather_state": "api",
    "api_weather_tasks": "api",
    "assets": "api",
    "demo_observations": "system",
    "forecast_auto_inputs": "prediction",
    "forecast_auto_outputs": "prediction",
    "forecast_auto_runs": "prediction",
    "forecast_auto_workers": "prediction",
    "forecast_lab_models": "model",
    "forecast_lab_runs": "model",
    "forecast_lab_workers": "model",
    "measurements": "api",
    "model_analysis_catalog": "model",
    "model_analysis_variants": "model",
    "model_artifact_blobs": "model",
    "model_training_runs": "model",
    "model_versions": "model",
    "ops_collector_state": "system",
    "ops_database_catalog": "system",
    "ops_ingestion_history": "system",
    "ops_job_runs": "system",
    "predictions": "prediction",
    "prices": "api",
    "providers": "api",
    "service_forecasts": "api",
    "settlements": "settlement",
    "vpp_memberships": "settlement",
    "vpp_portfolios": "settlement",
    "vpp_settlements": "settlement",
    "weather_members": "api",
    "web_assets": "web",
}
DOMAIN_SCHEMAS = ("api", "model", "prediction", "ess", "settlement", "system", "web")
SEARCH_PATH = "public,api,model,prediction,ess,settlement,system,web"
FACT_TABLES = {
    "generation": ("api", "measurements"),
    "market": ("api", "prices"),
    "weather_forecast": ("api", "service_forecasts"),
}


def fact_table(kind, is_demo=False):
    if is_demo:
        return "system", "demo_observations"
    if kind not in FACT_TABLES:
        raise ValueError("Unsupported observation kind")
    return FACT_TABLES[kind]


TABLE_SCHEMAS.update(
    {
        "optimization_runs": "ess",
        "dispatch_steps": "ess",
        "distributions": "prediction",
        "actual_comparisons": "prediction",
    }
)
