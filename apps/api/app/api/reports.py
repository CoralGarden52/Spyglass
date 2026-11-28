from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Query
from fastapi.responses import Response

from app.application.reports import ReportService
from app.core.dependencies import Context, Database, IdempotencyKey, WriteContext
from app.domain.report_document import ReportDocumentEdit
from app.domain.report_schemas import (
    EvidenceResponse,
    ReportEdit,
    ReportExport,
    ReportList,
    ReportResponse,
)

router = APIRouter(prefix="/api/v1", tags=["research-results"])


@router.get("/research/{project_id}/reports", response_model=ReportList)
async def list_reports(project_id: UUID, db: Database, context: Context) -> ReportList:
    return await ReportService(db, context).list(project_id)


@router.get("/reports/{report_id}", response_model=ReportResponse)
async def report(
    report_id: UUID,
    db: Database,
    context: Context,
    version: Annotated[int | None, Query(ge=1)] = None,
) -> ReportResponse:
    return await ReportService(db, context).get(report_id, version)


@router.patch("/reports/{report_id}", response_model=ReportResponse)
async def edit_report(
    report_id: UUID,
    payload: ReportEdit,
    db: Database,
    context: WriteContext,
    key: IdempotencyKey,
) -> ReportResponse:
    return await ReportService(db, context).edit(report_id, payload, key)


@router.get("/evidence/{evidence_id}", response_model=EvidenceResponse)
async def evidence(evidence_id: UUID, db: Database, context: Context) -> EvidenceResponse:
    return await ReportService(db, context).evidence(evidence_id)


@router.patch("/reports/{report_id}/document", response_model=ReportResponse)
async def edit_report_document(
    report_id: UUID,
    payload: ReportDocumentEdit,
    db: Database,
    context: WriteContext,
    key: IdempotencyKey,
) -> ReportResponse:
    return await ReportService(db, context).edit_document(report_id, payload, key)


@router.post(
    "/reports/{report_id}/export",
    response_class=Response,
    responses={
        200: {"content": {"application/pdf": {}}, "description": "Persisted report version as PDF"}
    },
)
async def export_report(
    report_id: UUID, payload: ReportExport, db: Database, context: WriteContext, key: IdempotencyKey
) -> Response:
    content, filename = await ReportService(db, context).export(report_id, payload.version)
    return Response(
        content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": "attachment; filename=spyglass-report.pdf; filename*=UTF-8''"
            + quote(filename, safe=""),
            "Cache-Control": "no-store",
        },
    )
