"""Durable fleet input snapshots, model runs and hourly outputs."""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("auto_forecast_inputs",
        sa.Column("sha256",sa.String(64),primary_key=True),
        sa.Column("target_date",sa.Date(),nullable=False),
        sa.Column("cutoff_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("payload",sa.JSON(),nullable=False))
    op.create_index("ix_auto_forecast_inputs_target_date","auto_forecast_inputs",["target_date"])
    op.create_table("auto_forecast_runs",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("input_sha256",sa.String(64),sa.ForeignKey("auto_forecast_inputs.sha256"),nullable=False),
        sa.Column("model_id",sa.String(100),nullable=False),
        sa.Column("model_sha256",sa.String(64),nullable=False),
        sa.Column("target_date",sa.Date(),nullable=False),
        sa.Column("status",sa.String(30),nullable=False),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("finished_at",sa.DateTime(timezone=True)),
        sa.Column("error",sa.String(1000)),
        sa.Column("coverage",sa.JSON(),nullable=False),
        sa.UniqueConstraint("input_sha256","model_sha256","model_id"))
    op.create_index("ix_auto_forecast_runs_target_date","auto_forecast_runs",["target_date"])
    op.create_table("auto_forecast_outputs",
        sa.Column("id",sa.Integer(),primary_key=True),
        sa.Column("run_id",sa.String(36),sa.ForeignKey("auto_forecast_runs.id"),nullable=False),
        sa.Column("scope_id",sa.String(100),nullable=False),
        sa.Column("source",sa.String(100),nullable=False),
        sa.Column("predictions",sa.JSON(),nullable=False),
        sa.UniqueConstraint("run_id","scope_id"))
    op.create_index("ix_auto_forecast_outputs_run_id","auto_forecast_outputs",["run_id"])
    op.create_index("ix_auto_forecast_outputs_scope_id","auto_forecast_outputs",["scope_id"])
    op.create_table("auto_forecast_workers",
        sa.Column("id",sa.String(30),primary_key=True),
        sa.Column("heartbeat_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("state",sa.JSON(),nullable=False))


def downgrade():
    for name in ("auto_forecast_workers","auto_forecast_outputs","auto_forecast_runs","auto_forecast_inputs"):
        op.drop_table(name)
