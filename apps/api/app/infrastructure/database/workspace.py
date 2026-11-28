"""Editable workspace metadata, separate from immutable research snapshots."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class CompetitorRecord(Base):
    __tablename__ = "competitor_directory"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    normalized_name: Mapped[str] = mapped_column(String(200))
    name: Mapped[str] = mapped_column(String(200))
    website: Mapped[str | None] = mapped_column(String(2048))
    description: Mapped[str] = mapped_column(Text, server_default="")
    company: Mapped[str] = mapped_column(String(200), server_default="")
    category: Mapped[str] = mapped_column(String(80), server_default="")
    country: Mapped[str] = mapped_column(String(100), server_default="")
    founded_year: Mapped[int | None] = mapped_column()
    overview_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    followed: Mapped[bool] = mapped_column(server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    __table_args__ = (
        UniqueConstraint("tenant_id", "normalized_name", name="uq_directory_tenant_name"),
    )


class WorkspaceCommand(Base):
    __tablename__ = "workspace_commands"
    id: Mapped[UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), index=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    result_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
