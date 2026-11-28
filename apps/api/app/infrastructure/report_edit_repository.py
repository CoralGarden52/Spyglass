from uuid import UUID, uuid5

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.runtime.contracts import ReportDraft
from app.application.auth import TenantContext
from app.domain.errors import DomainError
from app.domain.report_schemas import ReportEdit
from app.infrastructure.database.knowledge import Report, ReportVersion
from app.infrastructure.database.research import Run


def editable_content(draft: ReportDraft) -> dict[str, object]:
    return {
        "title": draft.title,
        "sections": [
            {
                "skill_id": section.skill_id,
                "heading": section.heading,
                "claims": [
                    {"id": str(claim.id), "statement": claim.statement} for claim in section.claims
                ],
            }
            for section in draft.sections
        ],
    }


class ReportEditRepository:
    def __init__(self, db: AsyncSession, context: TenantContext):
        self.db, self.context = db, context

    async def save(self, report_id: UUID, payload: ReportEdit, key: str) -> None:
        row = await self.db.scalar(
            select(Report)
            .where(
                Report.tenant_id == self.context.tenant_id,
                Report.id == report_id,
            )
            .with_for_update()
        )
        if row is None:
            raise DomainError(404, "not_found", "报告不存在或无权访问")
        # A stable version UUID provides persistent idempotency without a parallel edit store.
        version_id = uuid5(report_id, f"manual:{self.context.user_id}:{key}")
        previous = await self.db.scalar(
            select(ReportVersion).where(
                ReportVersion.id == version_id,
                ReportVersion.tenant_id == self.context.tenant_id,
                ReportVersion.report_id == row.id,
            )
        )
        requested = payload.model_dump(mode="json", exclude={"expected_version"})
        if previous is not None:
            if (
                previous.version != payload.expected_version + 1
                or editable_content(ReportDraft.model_validate(previous.content_json)) != requested
            ):
                raise DomainError(409, "idempotency_conflict", "此保存请求已用于其他内容")
            await self.db.commit()
            return
        run_status = await self.db.scalar(
            select(Run.status).where(
                Run.id == row.run_id,
                Run.tenant_id == self.context.tenant_id,
            )
        )
        if run_status in {"pending", "running", "cancel_requested", "waiting_approval"}:
            raise DomainError(409, "run_active", "请等待研究结束后再编辑报告")
        if payload.expected_version != row.current_version:
            raise DomainError(409, "version_conflict", "报告已有新版本，请刷新后重新编辑")
        current = await self.db.scalar(
            select(ReportVersion).where(
                ReportVersion.report_id == row.id,
                ReportVersion.version == row.current_version,
                ReportVersion.tenant_id == self.context.tenant_id,
            )
        )
        if current is None:
            raise DomainError(409, "report_version_missing", "报告当前版本不可读取")
        draft = ReportDraft.model_validate(current.content_json)
        if [s.skill_id for s in draft.sections] != [s.skill_id for s in payload.sections]:
            raise DomainError(422, "report_structure_changed", "请保留报告章节结构")
        for section, edited in zip(draft.sections, payload.sections, strict=True):
            if [c.id for c in section.claims] != [c.id for c in edited.claims]:
                raise DomainError(422, "report_structure_changed", "请保留结论及来源引用")
            section.heading = edited.heading
            for claim, changed in zip(section.claims, edited.claims, strict=True):
                if claim.statement != changed.statement:
                    claim.statement = changed.statement
                    claim.status = "unsupported"
                    section.status = "needs_review"
        draft.title = payload.title
        draft.status = "needs_review"
        self.db.add(
            ReportVersion(
                id=version_id,
                tenant_id=self.context.tenant_id,
                run_id=row.run_id,
                report_id=row.id,
                version=row.current_version + 1,
                content_json=draft.model_dump(mode="json"),
            )
        )
        row.current_version += 1
        row.title = draft.title
        await self.db.commit()
