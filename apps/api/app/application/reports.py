from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.application.auth import TenantContext
from app.application.research import ResearchService
from app.domain.report_document import ReportDocumentEdit
from app.domain.report_schemas import EvidenceResponse, ReportEdit, ReportList, ReportResponse
from app.infrastructure.report_document_repository import ReportDocumentRepository
from app.infrastructure.report_edit_repository import ReportEditRepository
from app.infrastructure.report_pdf import render_report_pdf
from app.infrastructure.report_repository import ReportRepository


class ReportService:
    def __init__(self, db: AsyncSession, context: TenantContext):
        self.repository = ReportRepository(db, context)
        self.research = ResearchService(db, context)
        self.editor = ReportEditRepository(db, context)
        self.document_editor = ReportDocumentRepository(db, context)

    async def list(self, project_id: UUID) -> ReportList:
        await self.research.project(project_id)
        return await self.repository.list(project_id)

    async def get(self, report_id: UUID, version: int | None = None) -> ReportResponse:
        return await self.repository.report(report_id, version)

    async def edit(self, report_id: UUID, payload: ReportEdit, key: str) -> ReportResponse:
        await self.editor.save(report_id, payload, key)
        return await self.repository.report(report_id)

    async def evidence(self, evidence_id: UUID) -> EvidenceResponse:
        return await self.repository.evidence(evidence_id)

    async def edit_document(
        self, report_id: UUID, payload: ReportDocumentEdit, key: str
    ) -> ReportResponse:
        await self.document_editor.save(report_id, payload, key)
        return await self.repository.report(report_id)

    async def export(self, report_id: UUID, version: int | None) -> tuple[bytes, str]:
        report = (await self.get(report_id, version)).data
        ids = [ref.evidence_id for ref in report.references]
        sources = [(await self.repository.evidence(ref)).data for ref in ids]
        pdf = await run_in_threadpool(render_report_pdf, report, sources)
        return pdf, f"{report.content.title}-v{report.viewed_version}.pdf"
