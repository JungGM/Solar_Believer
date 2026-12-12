from alembic import context
from sqlalchemy import create_engine, MetaData

from backend.app.config import get_settings
from backend.app.db import Base
from backend.app import models  # noqa: F401 -- register tables
from backend.app import model_analysis  # noqa: F401 -- register model variants
from backend.app import web_assets  # noqa: F401 -- register web storage
from backend.app import prediction_lab  # noqa: F401 -- frozen model comparison runs
from backend.app import model_artifacts  # noqa: F401 -- register trained model bytes
from backend.app import auto_forecast  # noqa: F401 -- automatic fleet forecasts
from backend.app import ess_storage  # noqa: F401 -- durable SDP and distribution history
from backend.app.storage_layout import TABLE_SCHEMAS, DOMAIN_SCHEMAS


def domain_metadata():
    """Autogeneration must follow physical domains and never recreate the read view."""
    metadata = MetaData()
    for table in Base.metadata.sorted_tables:
        if table.name == "api_observations":
            continue
        table.to_metadata(metadata, schema=TABLE_SCHEMAS[table.name],
            referred_schema_fn=lambda original, target, constraint, referred:
                TABLE_SCHEMAS[constraint.elements[0].column.table.name])
    return metadata


def include_name(name, type_, parent_names):
    if type_ == "schema":
        return name is None or name in ("public", *DOMAIN_SCHEMAS)
    if type_ == "table":
        return name != "api_observations" and name in Base.metadata.tables
    return True


def include_object(object_, name, type_, reflected, compare_to):
    # Facts, generated columns and additional integrity constraints are managed
    # by reviewed structural migrations, not inferred from API read models.
    return not (reflected and compare_to is None)


def run():
    engine = create_engine(get_settings().database_url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=domain_metadata(), compare_type=True,
                          include_schemas=True, include_name=include_name, include_object=include_object)
        with context.begin_transaction():
            context.run_migrations()


run()
