"""Versioned rich report documents, separate from immutable research evidence."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0008_report_documents"
down_revision = "0007_workspace_management"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("report_versions", sa.Column("document_json", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("report_versions", "document_json")
