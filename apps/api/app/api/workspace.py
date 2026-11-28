from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request

from app.application.competitor_overview import CompetitorOverviewService
from app.application.intelligence_refresh import IntelligenceRefreshService
from app.application.workspace import WorkspaceService
from app.core.dependencies import Context, Database, IdempotencyKey, WriteContext
from app.domain.competitor_overview import OverviewRequest
from app.domain.run_schemas import RunCreated
from app.domain.workspace_schemas import (
    CompetitorInput,
    CompetitorList,
    CompetitorResponse,
    CompetitorUpdate,
    IntelligenceList,
    IntelligenceRefresh,
    TraceList,
    TraceResponse,
    WorkspaceReportList,
    WorkspaceSummary,
)

router = APIRouter(prefix="/api/v1", tags=["workspace"])
Search = Annotated[str, Query(max_length=100)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=10000)]


@router.get("/workspace/summary", response_model=WorkspaceSummary)
async def workspace_summary(
    db: Database, context: Context, days: Annotated[int, Query(ge=0, le=365)] = 30
) -> WorkspaceSummary:
    return await WorkspaceService(db, context).summary(days)


@router.post("/competitors", status_code=201, response_model=CompetitorResponse)
async def create_competitor(
    payload: CompetitorInput, db: Database, context: WriteContext, key: IdempotencyKey
) -> CompetitorResponse:
    return await WorkspaceService(db, context).save_competitor(payload, key)


@router.patch("/competitors/{competitor_id}", response_model=CompetitorResponse)
async def update_competitor(
    competitor_id: UUID,
    payload: CompetitorUpdate,
    db: Database,
    context: WriteContext,
    key: IdempotencyKey,
) -> CompetitorResponse:
    return await WorkspaceService(db, context).save_competitor(payload, key, competitor_id)


@router.post("/intelligence/refresh", status_code=201, response_model=RunCreated)
async def refresh_intelligence(
    payload: IntelligenceRefresh,
    request: Request,
    db: Database,
    context: WriteContext,
    key: IdempotencyKey,
) -> RunCreated:
    return await IntelligenceRefreshService(db, context, request.app.state.executor).refresh(
        payload, key, request.app.state.skills, request.app.state.settings
    )


@router.post("/competitors/{competitor_id}/enrich", response_model=CompetitorResponse)
async def enrich_competitor(
    competitor_id: UUID,
    payload: OverviewRequest,
    request: Request,
    db: Database,
    context: WriteContext,
    key: IdempotencyKey,
) -> CompetitorResponse:
    runner = request.app.state.executor.runner
    return await CompetitorOverviewService(db, context, runner.model, runner.tools).perform(
        competitor_id, payload, key, "enrich"
    )


@router.post("/competitors/{competitor_id}/summarize", response_model=CompetitorResponse)
async def summarize_competitor(
    competitor_id: UUID,
    payload: OverviewRequest,
    request: Request,
    db: Database,
    context: WriteContext,
    key: IdempotencyKey,
) -> CompetitorResponse:
    runner = request.app.state.executor.runner
    return await CompetitorOverviewService(db, context, runner.model, runner.tools).perform(
        competitor_id, payload, key, "summarize"
    )


@router.get("/competitors", response_model=CompetitorList)
async def competitors(
    db: Database,
    context: Context,
    q: Search = "",
    limit: Limit = 20,
    offset: Offset = 0,
    followed: bool | None = None,
    category: Annotated[str, Query(max_length=80)] = "",
) -> CompetitorList:
    return await WorkspaceService(db, context).competitors(
        q.strip(), limit, offset, followed, category
    )


@router.get("/competitors/{competitor_id}", response_model=CompetitorResponse)
async def competitor(competitor_id: UUID, db: Database, context: Context) -> CompetitorResponse:
    return await WorkspaceService(db, context).competitor(competitor_id)


@router.get("/intelligence", response_model=IntelligenceList)
async def intelligence(
    db: Database,
    context: Context,
    q: Search = "",
    category: Literal["", "product", "pricing", "review", "market"] = "",
    project_id: UUID | None = None,
    run_id: UUID | None = None,
    limit: Limit = 20,
    offset: Offset = 0,
    days: Annotated[int, Query(ge=0, le=365)] = 0,
    competitor_id: UUID | None = None,
) -> IntelligenceList:
    return await WorkspaceService(db, context).intelligence(
        q.strip(),
        category,
        project_id,
        run_id,
        limit,
        offset,
        days,
        competitor_id,
    )


@router.get("/reports", response_model=WorkspaceReportList)
async def reports(
    db: Database,
    context: Context,
    q: Search = "",
    limit: Limit = 20,
    offset: Offset = 0,
    status: Literal["", "complete", "partial", "needs_review"] = "",
    days: Annotated[int, Query(ge=0, le=365)] = 0,
    sort: Literal["newest", "oldest", "title"] = "newest",
) -> WorkspaceReportList:
    return await WorkspaceService(db, context).reports(q.strip(), limit, offset, status, days, sort)


@router.get("/runs", response_model=TraceList)
async def traces(
    db: Database,
    context: Context,
    q: Search = "",
    status: Literal[
        "",
        "pending",
        "running",
        "waiting_approval",
        "cancel_requested",
        "completed",
        "failed",
        "cancelled",
        "needs_review",
    ] = "",
    limit: Limit = 20,
    offset: Offset = 0,
    days: Annotated[int, Query(ge=0, le=365)] = 0,
    mode: Literal["", "quick", "standard", "deep"] = "",
) -> TraceList:
    return await WorkspaceService(db, context).traces(q.strip(), status, limit, offset, days, mode)


@router.get("/runs/{run_id}/trace", response_model=TraceResponse)
async def trace(run_id: UUID, db: Database, context: Context) -> TraceResponse:
    return await WorkspaceService(db, context).trace(run_id)
