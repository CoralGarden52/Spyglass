"""Editable competitor directory and project update ordering.

Revision ID: 0007_workspace_management
Revises: 0006_run_events
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0007_workspace_management"
down_revision = "0006_run_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("runtime_calls", sa.Column("step_id", sa.Uuid()))
    op.add_column("runtime_calls", sa.Column("input_summary_json", postgresql.JSONB()))
    op.create_foreign_key(
        "fk_runtime_calls_step",
        "runtime_calls",
        "run_steps",
        ["tenant_id", "run_id", "step_id"],
        ["tenant_id", "run_id", "id"],
    )
    op.create_table(
        "workspace_commands",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("result_json", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_workspace_commands_tenant_id", "workspace_commands", ["tenant_id"])
    op.add_column(
        "research_projects",
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.execute("UPDATE research_projects SET updated_at = created_at")
    op.create_table(
        "competitor_directory",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("normalized_name", sa.String(200), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("website", sa.String(2048)),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("company", sa.String(200), nullable=False, server_default=""),
        sa.Column("category", sa.String(80), nullable=False, server_default=""),
        sa.Column("country", sa.String(100), nullable=False, server_default=""),
        sa.Column("founded_year", sa.Integer()),
        sa.Column("followed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("tenant_id", "normalized_name", name="uq_directory_tenant_name"),
    )
    op.execute("""
        INSERT INTO competitor_directory
            (id, tenant_id, normalized_name, name, website, created_at, updated_at)
        SELECT DISTINCT ON (tenant_id, lower(trim(canonical_name)))
            id, tenant_id, lower(trim(canonical_name)), canonical_name,
            profile_json->>'website', created_at, created_at
        FROM competitors
        ORDER BY tenant_id, lower(trim(canonical_name)), created_at DESC, id
    """)


def downgrade() -> None:
    op.drop_constraint("fk_runtime_calls_step", "runtime_calls", type_="foreignkey")
    op.drop_column("runtime_calls", "input_summary_json")
    op.drop_column("runtime_calls", "step_id")
    op.drop_table("workspace_commands")
    op.drop_table("competitor_directory")
    op.drop_column("research_projects", "updated_at")
