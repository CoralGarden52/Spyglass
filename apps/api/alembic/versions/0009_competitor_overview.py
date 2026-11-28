"""Persist sourced profile enrichment and independent overview synthesis."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0009_competitor_overview"
down_revision = "0008_report_documents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("competitor_directory", sa.Column("overview_json", postgresql.JSONB()))


def downgrade() -> None:
    op.drop_column("competitor_directory", "overview_json")
