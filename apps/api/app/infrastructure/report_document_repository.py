"""Save an editor document as an immutable report version without rewriting evidence."""

from uuid import UUID, uuid5

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.runtime.contracts import ReportDraft
from app.application.auth import TenantContext
from app.domain.errors import DomainError
from app.domain.report_document import ReportDocumentEdit
from app.infrastructure.database.knowledge import Report, ReportVersion
from app.infrastructure.database.research import Run


class ReportDocumentRepository:
    def __init__(self, db: AsyncSession, context: TenantContext):
        self.db, self.context = db, context

    async def save(self, report_id: UUID, payload: ReportDocumentEdit, key: str) -> None:
        report = await self.db.scalar(
            select(Report)
            .where(Report.id == report_id, Report.tenant_id == self.context.tenant_id)
            .with_for_update()
        )
        if report is None:
            raise DomainError(404, "not_found", "报告不存在或无权访问")
        version_id = uuid5(report_id, f"document:{self.context.user_id}:{key}")
        document = payload.document.model_dump(mode="json", exclude_none=True)
        previous = await self.db.scalar(
            select(ReportVersion).where(
                ReportVersion.id == version_id,
                ReportVersion.tenant_id == self.context.tenant_id,
                ReportVersion.report_id == report_id,
            )
        )
        if previous is not None:
            if (
                previous.version != payload.expected_version + 1
                or previous.document_json != document
                or previous.content_json["title"] != payload.title
            ):
                raise DomainError(409, "idempotency_conflict", "此保存请求已用于其他文档")
            await self.db.commit()
            return
        status = await self.db.scalar(
            select(Run.status).where(
                Run.id == report.run_id, Run.tenant_id == self.context.tenant_id
            )
        )
        if status in {"pending", "running", "cancel_requested", "waiting_approval"}:
            raise DomainError(409, "run_active", "请等待研究结束后再编辑报告")
        if report.current_version != payload.expected_version:
            raise DomainError(409, "version_conflict", "报告已有新版本，请保留草稿并刷新后重试")
        current = await self.db.scalar(
            select(ReportVersion).where(
                ReportVersion.report_id == report_id,
                ReportVersion.tenant_id == self.context.tenant_id,
                ReportVersion.version == report.current_version,
            )
        )
        if current is None:
            raise DomainError(409, "report_version_missing", "报告当前版本不可读取")
        draft = ReportDraft.model_validate(current.content_json)
        draft.title, draft.status = payload.title, "needs_review"
        self.db.add(
            ReportVersion(
                id=version_id,
                tenant_id=self.context.tenant_id,
                run_id=report.run_id,
                report_id=report_id,
                version=report.current_version + 1,
                content_json=draft.model_dump(mode="json"),
                document_json=document,
            )
        )
        report.current_version += 1
        report.title = payload.title
        await self.db.commit()
