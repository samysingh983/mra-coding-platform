"""persist upload warnings on the batch

Revision ID: 0002_upload_warnings
Revises: 7520342bed5d
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002_upload_warnings"
down_revision = "7520342bed5d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "upload_batches",
        sa.Column("warnings", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("upload_batches", "warnings")
