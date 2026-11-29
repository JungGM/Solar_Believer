"""Persist model analysis variants and their editable weights."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("model_analysis_catalog", sa.Column("id", sa.String(100), primary_key=True),
                    sa.Column("definition", sa.JSON(), nullable=False), sa.Column("next_variants", sa.JSON(), nullable=False))
    op.create_table("model_analysis_variants", sa.Column("id", sa.String(100), primary_key=True),
                    sa.Column("family", sa.String(100), nullable=False), sa.Column("definition", sa.JSON(), nullable=False),
                    sa.Column("revision", sa.Integer(), nullable=False))
    op.create_index("ix_model_analysis_variants_family", "model_analysis_variants", ["family"])


def downgrade():
    op.drop_table("model_analysis_variants")
    op.drop_table("model_analysis_catalog")
