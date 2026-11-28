"""Transaction-local, persistent idempotency receipts for workspace mutations."""

from typing import Any
from uuid import uuid5

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.auth import TenantContext
from app.application.research import fingerprint
from app.domain.errors import DomainError
from app.infrastructure.database.workspace import WorkspaceCommand


class CommandReceipt:
    def __init__(self, db: AsyncSession, context: TenantContext, operation: str, key: str):
        self.db, self.context = db, context
        self.id = uuid5(context.tenant_id, f"{context.user_id}:{operation}:{key}")

    async def previous(self, payload: BaseModel) -> dict[str, Any] | None:
        self.checksum = fingerprint(payload)
        # Serialize identical keys across processes, including their first insert.
        await self.db.execute(
            select(
                func.pg_advisory_xact_lock(int.from_bytes(self.id.bytes[:8], "big", signed=True))
            )
        )
        row = await self.db.scalar(
            select(WorkspaceCommand).where(
                WorkspaceCommand.id == self.id,
                WorkspaceCommand.tenant_id == self.context.tenant_id,
            )
        )
        if row is not None and row.request_hash != self.checksum:
            raise DomainError(409, "idempotency_conflict", "该幂等键已用于不同请求")
        return row.result_json if row else None

    async def save(self, response: BaseModel) -> None:
        self.db.add(
            WorkspaceCommand(
                id=self.id,
                tenant_id=self.context.tenant_id,
                request_hash=self.checksum,
                result_json=response.model_dump(mode="json"),
            )
        )
        await self.db.commit()
