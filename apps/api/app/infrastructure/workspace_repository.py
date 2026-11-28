"""Read existing research records without introducing a second source of truth."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import Select, false, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.auth import TenantContext
from app.domain.errors import DomainError
from app.domain.report_schemas import ArtifactView, AuditView
from app.domain.schemas import PageMeta
from app.domain.search import SearchResultMetadata
from app.domain.workspace_schemas import (
    IntelligenceList,
    IntelligenceView,
    TraceList,
    TraceRead,
    TraceResponse,
    TraceStepView,
    TraceToolView,
    TraceView,
    WorkspaceReportList,
    WorkspaceReportView,
)
from app.infrastructure.database.events import RunEvent, RunStep, ToolCall
from app.infrastructure.database.knowledge import (
    AnalysisArtifact,
    Evidence,
    Report,
    ReportVersion,
    RuntimeCall,
    Source,
)
from app.infrastructure.database.research import Project, Run
from app.infrastructure.database.workspace import CompetitorRecord


class WorkspaceRepository:
    def __init__(self, db: AsyncSession, context: TenantContext):
        self.db, self.tenant_id = db, context.tenant_id

    async def page(self, statement: Select[Any], limit: int, offset: int) -> tuple[Any, PageMeta]:
        total = await self.db.scalar(select(func.count()).select_from(statement.subquery()))
        rows = (await self.db.execute(statement.limit(limit).offset(offset))).all()
        return rows, PageMeta(total=total or 0, limit=limit, offset=offset)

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
        statement = (
            select(Evidence, Source, Run, Project)
            .join(Source, Source.id == Evidence.source_id)
            .join(Run, Run.id == Evidence.run_id)
            .join(Project, Project.id == Run.project_id)
            .where(
                Evidence.tenant_id == self.tenant_id,
                Source.tenant_id == self.tenant_id,
                Run.tenant_id == self.tenant_id,
                Project.tenant_id == self.tenant_id,
                Source.title.icontains(q, autoescape=True)
                | Evidence.excerpt.icontains(q, autoescape=True),
            )
        )
        if category:
            statement = statement.where(Evidence.category == category)
        if project_id:
            statement = statement.where(Run.project_id == project_id)
        if run_id:
            statement = statement.where(Run.id == run_id)
        if days:
            statement = statement.where(
                Evidence.created_at >= datetime.now(UTC) - timedelta(days=days)
            )
        if competitor_id:
            name = await self.db.scalar(
                select(CompetitorRecord.normalized_name).where(
                    CompetitorRecord.id == competitor_id,
                    CompetitorRecord.tenant_id == self.tenant_id,
                )
            )
            statement = (
                statement.where(
                    func.lower(func.trim(Evidence.locator_json["competitor_name"].astext))
                    == (name or "")
                )
                if name
                else statement.where(false())
            )
        rows, meta = await self.page(
            statement.order_by(Evidence.created_at.desc(), Evidence.id),
            limit,
            offset,
        )
        items = []
        for evidence, source, run, project in rows:
            native = evidence.locator_json.get("search_result")
            metadata = SearchResultMetadata.model_validate(native) if native else None
            items.append(
                IntelligenceView(
                    id=evidence.id,
                    title=source.title,
                    url=source.canonical_url,
                    excerpt=evidence.excerpt,
                    category=evidence.category,
                    validity_status=evidence.validity_status,
                    origin=source.origin_type,
                    collected_at=evidence.created_at,
                    published_at=metadata.date if metadata else None,
                    site_name=metadata.site_name if metadata else None,
                    project_id=project.id,
                    project_title=project.title,
                    run_id=run.id,
                    thread_id=run.thread_id,
                    competitor_name=evidence.locator_json.get("competitor_name"),
                )
            )
        return IntelligenceList(data=items, meta=meta)

    async def reports(
        self, q: str, limit: int, offset: int, status: str = "", days: int = 0, sort: str = "newest"
    ) -> WorkspaceReportList:
        statement = (
            select(Report, ReportVersion, Run, Project)
            .join(
                ReportVersion,
                (ReportVersion.report_id == Report.id)
                & (ReportVersion.version == Report.current_version),
            )
            .join(Run, Run.id == Report.run_id)
            .join(Project, Project.id == Report.project_id)
            .where(
                Report.tenant_id == self.tenant_id,
                ReportVersion.tenant_id == self.tenant_id,
                Run.tenant_id == self.tenant_id,
                Project.tenant_id == self.tenant_id,
                Report.title.icontains(q, autoescape=True)
                | Project.title.icontains(q, autoescape=True),
            )
        )
        if status:
            statement = statement.where(ReportVersion.content_json["status"].astext == status)
        if days:
            statement = statement.where(
                Report.created_at >= datetime.now(UTC) - timedelta(days=days)
            )
        ordering: Any = {
            "newest": Report.created_at.desc(),
            "oldest": Report.created_at.asc(),
            "title": Report.title.asc(),
        }[sort]
        statement = statement.order_by(ordering, Report.id)
        rows, meta = await self.page(statement, limit, offset)
        return WorkspaceReportList(
            data=[
                WorkspaceReportView(
                    id=report.id,
                    title=report.title,
                    project_id=project.id,
                    project_title=project.title,
                    run_id=run.id,
                    thread_id=run.thread_id,
                    current_version=report.current_version,
                    created_at=report.created_at,
                    status=version.content_json.get("status", "partial"),
                    **self.report_metrics(version.content_json),
                )
                for report, version, run, project in rows
            ],
            meta=meta,
        )

    @staticmethod
    def report_metrics(content: dict[str, Any]) -> dict[str, Any]:
        sections = content.get("sections", [])
        claims = [claim for section in sections for claim in section.get("claims", [])]
        refs = {ref for claim in claims for ref in claim.get("evidence_ids", [])}
        summary = content.get("executive_summary")
        for item in [
            *([summary] if summary else []),
            *content.get("key_findings", []),
            *content.get("actions", []),
            *(p for section in sections for p in section.get("narrative", [])),
            *(p for section in sections for p in section.get("pricing_comparison", [])),
        ]:
            refs.update(item.get("evidence_ids", []))
        supported = sum(
            claim.get("status") == "supported" and bool(claim.get("evidence_ids"))
            for claim in claims
        )
        return {
            "summary": summary["statement"] if summary else "",
            "claim_count": len(claims),
            "evidence_count": len(refs),
            "coverage": supported / len(claims) if claims else None,
            "section_count": len(sections),
        }

    def traces_query(self) -> Select[Any]:
        return (
            select(
                Run,
                Project,
                Report.id,
                select(func.count())
                .select_from(ToolCall)
                .where(ToolCall.run_id == Run.id, ToolCall.tenant_id == self.tenant_id)
                .correlate(Run)
                .scalar_subquery(),
                select(func.count())
                .select_from(RuntimeCall)
                .where(
                    RuntimeCall.run_id == Run.id,
                    RuntimeCall.tenant_id == self.tenant_id,
                    RuntimeCall.kind == "model",
                )
                .correlate(Run)
                .scalar_subquery(),
                select(func.count())
                .select_from(RunEvent)
                .where(
                    RunEvent.run_id == Run.id,
                    RunEvent.tenant_id == self.tenant_id,
                    RunEvent.type == "review.failed",
                )
                .correlate(Run)
                .scalar_subquery(),
            )
            .join(Project, Project.id == Run.project_id)
            .outerjoin(Report, (Report.run_id == Run.id) & (Report.tenant_id == self.tenant_id))
            .where(Run.tenant_id == self.tenant_id, Project.tenant_id == self.tenant_id)
        )

    @staticmethod
    def trace_view(
        run: Run,
        project: Project,
        report_id: UUID | None,
        tool_count: int,
        model_count: int,
        repair_count: int,
    ) -> TraceView:
        return TraceView(
            id=run.id,
            project_id=project.id,
            project_title=project.title,
            thread_id=run.thread_id,
            mode=(run.request_json or {}).get("mode", project.mode),
            status=run.status,
            error_code=run.error_code,
            requested_at=run.requested_at,
            started_at=run.started_at,
            finished_at=run.finished_at,
            usage_json=run.usage_json,
            report_id=report_id,
            tool_call_count=tool_count,
            model_call_count=model_count,
            repair_count=repair_count,
        )

    async def traces(
        self, q: str, status: str, limit: int, offset: int, days: int = 0, mode: str = ""
    ) -> TraceList:
        statement = self.traces_query().where(Project.title.icontains(q, autoescape=True))
        if status:
            statement = statement.where(Run.status == status)
        if days:
            statement = statement.where(
                Run.requested_at >= datetime.now(UTC) - timedelta(days=days)
            )
        if mode:
            statement = statement.where(
                func.coalesce(Run.request_json["mode"].astext, Project.mode) == mode
            )
        rows, meta = await self.page(
            statement.order_by(Run.requested_at.desc(), Run.id),
            limit,
            offset,
        )
        return TraceList(data=[self.trace_view(*row) for row in rows], meta=meta)

    async def trace(self, run_id: UUID) -> TraceResponse:
        row = (await self.db.execute(self.traces_query().where(Run.id == run_id))).first()
        if row is None:
            raise DomainError(404, "not_found", "运行不存在或无权访问")
        run, project, report_id, tool_count, model_count, repair_count = row
        steps = await self.db.scalars(
            select(RunStep)
            .where(
                RunStep.tenant_id == self.tenant_id,
                RunStep.run_id == run_id,
            )
            .order_by(RunStep.started_at, RunStep.id)
        )
        tools = await self.db.scalars(
            select(ToolCall)
            .where(
                ToolCall.tenant_id == self.tenant_id,
                ToolCall.run_id == run_id,
            )
            .order_by(ToolCall.started_at, ToolCall.id)
        )
        calls = await self.db.scalars(
            select(RuntimeCall)
            .where(
                RuntimeCall.tenant_id == self.tenant_id,
                RuntimeCall.run_id == run_id,
            )
            .order_by(RuntimeCall.started_at, RuntimeCall.id)
        )
        return TraceResponse(
            data=TraceRead(
                **self.trace_view(
                    run, project, report_id, tool_count, model_count, repair_count
                ).model_dump(),
                steps=[TraceStepView.model_validate(step) for step in steps],
                tools=[TraceToolView.model_validate(tool) for tool in tools],
                calls=[AuditView.model_validate(call) for call in calls],
                skills_snapshot=run.skills_snapshot_json,
                artifacts=[
                    ArtifactView.model_validate(artifact)
                    for artifact in await self.db.scalars(
                        select(AnalysisArtifact)
                        .where(
                            AnalysisArtifact.tenant_id == self.tenant_id,
                            AnalysisArtifact.run_id == run_id,
                        )
                        .order_by(AnalysisArtifact.created_at, AnalysisArtifact.id)
                    )
                ],
            )
        )
