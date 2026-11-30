"""Keep identical summary and full-text sources distinct."""

from collections.abc import Sequence

from alembic import op

revision: str = "0011_source_origin_dedup"
down_revision: str | None = "0010_knowledge_chunks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("uq_source_run_content", "sources", type_="unique")
    op.create_unique_constraint(
        "uq_source_run_content", "sources", ["tenant_id", "run_id", "origin_type", "content_hash"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_source_run_content", "sources", type_="unique")
    op.create_unique_constraint(
        "uq_source_run_content", "sources", ["tenant_id", "run_id", "content_hash"]
    )
