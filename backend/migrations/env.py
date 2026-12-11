from alembic import context
from sqlalchemy import create_engine

from backend.app.config import get_settings
from backend.app.db import Base
from backend.app import models  # noqa: F401 -- register tables
from backend.app import model_analysis  # noqa: F401 -- register model variants
from backend.app import web_assets  # noqa: F401 -- register web storage
from backend.app import prediction_lab  # noqa: F401 -- frozen model comparison runs
from backend.app import model_artifacts  # noqa: F401 -- register trained model bytes
from backend.app import auto_forecast  # noqa: F401 -- automatic fleet forecasts


def run():
    engine = create_engine(get_settings().database_url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


run()
