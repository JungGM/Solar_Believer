"""Store actual trained model bytes and their reproducibility manifests."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("model_artifact_blobs",
        sa.Column("sha256",sa.String(64),primary_key=True),
        sa.Column("content",sa.LargeBinary(),nullable=False),
        sa.Column("size_bytes",sa.BigInteger(),nullable=False),
        sa.Column("artifact_format",sa.String(40),nullable=False),
        sa.Column("manifest",sa.JSON(),nullable=False),
        sa.Column("created_at",sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.CheckConstraint("length(sha256) = 64"),
        sa.CheckConstraint("size_bytes > 0 AND length(content) = size_bytes"))


def downgrade():
    op.drop_table("model_artifact_blobs")
