from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.application.auth import TenantContext
from app.domain.workspace_schemas import (
    CompetitorInput,
    CompetitorList,
    CompetitorResponse,
    IntelligenceList,
    TraceList,
    TraceResponse,
    WorkspaceReportList,
    WorkspaceSummary,
)
from app.infrastructure.competitor_repository import CompetitorRepository
from app.infrastructure.desensitize import desensitize_data
from app.infrastructure.workspace_analytics import WorkspaceAnalytics
from app.infrastructure.workspace_repository import WorkspaceRepository


class WorkspaceService:
    def __init__(self, db: AsyncSession, context: TenantContext):
        self.repository = WorkspaceRepository(db, context)
        self.directory = CompetitorRepository(db, context)
        self.analytics = WorkspaceAnalytics(db, context)

    async def competitors(
        self, q: str, limit: int, offset: int, followed: bool | None = None, category: str = ""
    ) -> CompetitorList:
        return await self.directory.list(q, limit, offset, followed, category)

    async def competitor(self, competitor_id: UUID) -> CompetitorResponse:
        return await self.directory.get(competitor_id)

    async def save_competitor(
        self, payload: CompetitorInput, key: str, competitor_id: UUID | None = None
    ) -> CompetitorResponse:
        return await self.directory.save(payload, key, competitor_id)

    async def summary(self, days: int) -> WorkspaceSummary:
        return await self.analytics.summary(days)

    async def intelligence(
        self,
        q: str,
        category: str,
        project_id: UUID | None,
        run_id: UUID | None,
        limit: int,
        offset: int,
        days: int = 0,
        competitor_id: UUID | None = None,
    ) -> IntelligenceList:
        return await self.repository.intelligence(
            q, category, project_id, run_id, limit, offset, days, competitor_id
        )

    async def reports(
        self, q: str, limit: int, offset: int, status: str = "", days: int = 0, sort: str = "newest"
    ) -> WorkspaceReportList:
        return await self.repository.reports(q, limit, offset, status, days, sort)

    async def traces(
        self, q: str, status: str, limit: int, offset: int, days: int = 0, mode: str = ""
    ) -> TraceList:
        return await self.repository.traces(q, status, limit, offset, days, mode)

    async def trace(self, run_id: UUID) -> TraceResponse:
        trace = await self.repository.trace(run_id)
        return TraceResponse.model_validate(desensitize_data(trace.model_dump()))
