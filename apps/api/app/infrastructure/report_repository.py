from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.runtime.contracts import ReportDraft, ReviewResult
from app.application.auth import TenantContext
from app.domain.errors import DomainError
from app.domain.report_document import ReportDocument
from app.domain.report_presentation import build_comparisons, reference_ids
from app.domain.report_schemas import (
    ArtifactView,
    AuditView,
    EvidenceRead,
    EvidenceResponse,
    ReportList,
    ReportRead,
    ReportReference,
    ReportResponse,
    ReportSummary,
)
from app.domain.search import SearchResultMetadata, SearchSourceView
from app.infrastructure.database.knowledge import (
    AnalysisArtifact,
    Evidence,
    QualityReview,
    Report,
    ReportVersion,
    ResearchPlanRecord,
    RuntimeCall,
    Source,
)
from app.infrastructure.database.research import Run


class ReportRepository:
    def __init__(self, db: AsyncSession, context: TenantContext):
        self.db, self.tenant_id = db, context.tenant_id

    async def list(self, project_id: UUID) -> ReportList:
        rows = await self.db.scalars(
            select(Report)
            .where(Report.tenant_id == self.tenant_id, Report.project_id == project_id)
            .order_by(Report.created_at.desc())
            .limit(100)
        )
        return ReportList(data=[ReportSummary.model_validate(r) for r in rows])

    async def report(self, report_id: UUID, selected_version: int | None = None) -> ReportResponse:
        row = await self.db.scalar(
            select(Report).where(Report.id == report_id, Report.tenant_id == self.tenant_id)
        )
        if row is None:
            raise DomainError(404, "not_found", "报告不存在或无权访问")
        run = await self.db.scalar(
            select(Run).where(
                Run.id == row.run_id,
                Run.tenant_id == self.tenant_id,
            )
        )
        if run is None:
            raise DomainError(404, "not_found", "运行不存在或无权访问")
        version = await self.db.scalar(
            select(ReportVersion).where(
                ReportVersion.report_id == row.id,
                ReportVersion.version == (selected_version or row.current_version),
                ReportVersion.tenant_id == self.tenant_id,
            )
        )
        if version is None:
            raise DomainError(404, "report_version_missing", "报告版本不存在")
        versions = list(
            await self.db.scalars(
                select(ReportVersion.version)
                .where(
                    ReportVersion.report_id == row.id,
                    ReportVersion.tenant_id == self.tenant_id,
                )
                .order_by(ReportVersion.version.desc())
            )
        )
        reviews = await self.db.scalars(
            select(QualityReview)
            .where(QualityReview.run_id == row.run_id, QualityReview.tenant_id == self.tenant_id)
            .order_by(QualityReview.created_at)
        )
        artifacts = await self.db.scalars(
            select(AnalysisArtifact)
            .where(
                AnalysisArtifact.run_id == row.run_id, AnalysisArtifact.tenant_id == self.tenant_id
            )
            .order_by(AnalysisArtifact.skill_id, AnalysisArtifact.revision)
        )
        calls = await self.db.scalars(
            select(RuntimeCall)
            .where(RuntimeCall.run_id == row.run_id, RuntimeCall.tenant_id == self.tenant_id)
            .order_by(RuntimeCall.started_at)
        )
        content = ReportDraft.model_validate(version.content_json)
        document = (
            ReportDocument.model_validate(version.document_json)
            if version.document_json is not None
            else None
        )
        plan = await self.db.scalar(
            select(ResearchPlanRecord).where(
                ResearchPlanRecord.run_id == row.run_id,
                ResearchPlanRecord.tenant_id == self.tenant_id,
            )
        )
        competitors = plan.payload["competitor_names"] if plan else []
        comparisons = build_comparisons(content, competitors)
        ids = reference_ids(content, comparisons, document)
        sources = {
            evidence.id: source
            for evidence, source in await self.db.execute(
                select(Evidence, Source)
                .join(Source, Source.id == Evidence.source_id)
                .where(
                    Evidence.id.in_(ids),
                    Evidence.run_id == row.run_id,
                    Evidence.tenant_id == self.tenant_id,
                    Source.tenant_id == self.tenant_id,
                )
            )
        }
        references = [
            ReportReference(
                number=number,
                evidence_id=ref,
                title=sources[ref].title,
                url=sources[ref].canonical_url,
            )
            for number, ref in enumerate((ref for ref in ids if ref in sources), 1)
        ]
        return ReportResponse(
            data=ReportRead(
                **ReportSummary.model_validate(row).model_dump(),
                viewed_version=version.version,
                versions=versions,
                run_status=run.status,
                content=content,
                document=document,
                comparisons=comparisons,
                references=references,
                review_history=[ReviewResult.model_validate(r.payload) for r in reviews],
                artifact_history=[ArtifactView.model_validate(a) for a in artifacts],
                calls=[AuditView.model_validate(c) for c in calls],
                search_sources=[
                    SearchSourceView(
                        evidence_id=str(e.id),
                        validity_status=e.validity_status,
                        domain=e.locator_json.get("source_domain"),
                        rejection_reason=e.locator_json.get("rejection_reason"),
                        result=SearchResultMetadata.model_validate(e.locator_json["search_result"]),
                    )
                    for e in await self.db.scalars(
                        select(Evidence)
                        .where(Evidence.run_id == row.run_id, Evidence.tenant_id == self.tenant_id)
                        .order_by(Evidence.created_at, Evidence.id)
                    )
                    if e.locator_json.get("search_result") is not None
                ],
            )
        )

    async def evidence(self, evidence_id: UUID) -> EvidenceResponse:
        row = await self.db.scalar(
            select(Evidence).where(Evidence.id == evidence_id, Evidence.tenant_id == self.tenant_id)
        )
        if row is None:
            raise DomainError(404, "not_found", "证据不存在或无权访问")
        source = await self.db.scalar(
            select(Source).where(Source.id == row.source_id, Source.tenant_id == self.tenant_id)
        )
        if source is None:
            raise DomainError(404, "not_found", "来源不存在或无权访问")
        return EvidenceResponse(
            data=EvidenceRead(
                id=row.id,
                source_id=source.id,
                excerpt=row.excerpt,
                locator=row.locator_json,
                collected_at=row.created_at,
                validity_status=row.validity_status,
                url=source.canonical_url,
                title=source.title,
                origin=source.origin_type,
                permission_note=source.permission_note,
                search_result=SearchResultMetadata.model_validate(row.locator_json["search_result"])
                if row.locator_json.get("search_result") is not None
                else None,
            )
        )
