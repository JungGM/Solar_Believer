"""Persist frozen forecast experiments and per-model results."""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("forecast_experiments",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("scope_id", sa.String(100), nullable=False),
        sa.Column("plant", sa.JSON(), nullable=False), sa.Column("target_date", sa.Date(), nullable=False),
        sa.Column("input_mode", sa.String(30), nullable=False), sa.Column("status", sa.String(30), nullable=False),
        sa.Column("configuration", sa.JSON(), nullable=False), sa.Column("input_snapshot", sa.JSON()),
        sa.Column("input_sha256", sa.String(64)), sa.Column("cutoff_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)), sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("error", sa.String(1000)))
    op.create_index("ix_forecast_experiments_scope_id", "forecast_experiments", ["scope_id"])
    op.create_table("forecast_experiment_models", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("experiment_id", sa.String(36), sa.ForeignKey("forecast_experiments.id"), nullable=False),
        sa.Column("model_id", sa.String(100), nullable=False), sa.Column("definition", sa.JSON(), nullable=False),
        sa.Column("artifact_sha256", sa.String(64)), sa.Column("status", sa.String(30), nullable=False),
        sa.Column("predictions", sa.JSON()), sa.Column("error", sa.String(1000)),
        sa.UniqueConstraint("experiment_id", "model_id"))
    op.create_index("ix_forecast_experiment_models_experiment_id", "forecast_experiment_models", ["experiment_id"])
    op.create_table("prediction_lab_workers", sa.Column("id", sa.String(100), primary_key=True),
                    sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=False), sa.Column("job_id", sa.String(36)))


def downgrade():
    op.drop_table("prediction_lab_workers")
    op.drop_table("forecast_experiment_models")
    op.drop_table("forecast_experiments")
