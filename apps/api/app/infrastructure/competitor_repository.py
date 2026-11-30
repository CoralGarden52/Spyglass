"""Stable competitor directory with immutable per-run, tenant-scoped provenance."""

from typing import Any
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.runtime.contracts import ReportDraft
from app.application.auth import TenantContext
from app.domain.attributed_analysis import attributed_analysis
from app.domain.competitor_overview import CompetitorOverview
from app.domain.errors import DomainError
from app.domain.schemas import PageMeta
from app.domain.workspace_schemas import (
    CompetitorInput,
    CompetitorList,
    CompetitorRead,
    CompetitorResponse,
    CompetitorUpdate,
    CompetitorView,
)
from app.infrastructure.database.knowledge import CompetitorProfile, Evidence, Report, ReportVersion
from app.infrastructure.database.research import Project, Run
from app.infrastructure.database.workspace import CompetitorRecord
from app.infrastructure.workspace_commands import CommandReceipt


class CompetitorRepository:
    def __init__(self, db: AsyncSession, context: TenantContext):
        self.db, self.context = db, context
        self.tenant_id = context.tenant_id

    def query(self) -> Select[Any]:
        latest = (
            select(CompetitorProfile.id)
            .where(
                CompetitorProfile.tenant_id == self.tenant_id,
                func.lower(func.trim(CompetitorProfile.canonical_name))
                == CompetitorRecord.normalized_name,
            )
            .order_by(CompetitorProfile.created_at.desc(), CompetitorProfile.id)
            .limit(1)
            .correlate(CompetitorRecord)
            .scalar_subquery()
        )
        return (
            select(CompetitorRecord, CompetitorProfile, Run, Project)
            .outerjoin(CompetitorProfile, CompetitorProfile.id == latest)
            .outerjoin(
                Run, (Run.id == CompetitorProfile.run_id) & (Run.tenant_id == self.tenant_id)
            )
            .outerjoin(
                Project, (Project.id == Run.project_id) & (Project.tenant_id == self.tenant_id)
            )
            .where(CompetitorRecord.tenant_id == self.tenant_id)
        )

    @staticmethod
    def view(
        record: CompetitorRecord,
        profile: CompetitorProfile | None,
        run: Run | None,
        project: Project | None,
    ) -> CompetitorView:
        return CompetitorView(
            id=record.id,
            name=record.name,
            website=record.website or (profile.profile_json.get("website") if profile else None),
            description=record.description,
            company=record.company,
            category=record.category,
            country=record.country,
            founded_year=record.founded_year,
            followed=record.followed,
            updated_at=record.updated_at,
            collected_at=profile.created_at if profile else None,
            run_id=run.id if run else None,
            thread_id=run.thread_id if run else None,
            project_id=project.id if project else None,
            project_title=project.title if project else None,
        )

    async def list(
        self, q: str, limit: int, offset: int, followed: bool | None = None, category: str = ""
    ) -> CompetitorList:
        statement = self.query().where(
            CompetitorRecord.name.icontains(q, autoescape=True)
            | CompetitorRecord.company.icontains(q, autoescape=True)
            | CompetitorRecord.description.icontains(q, autoescape=True)
        )
        if followed is not None:
            statement = statement.where(CompetitorRecord.followed == followed)
        if category:
            statement = statement.where(CompetitorRecord.category == category)
        total = await self.db.scalar(select(func.count()).select_from(statement.subquery()))
        rows = (
            await self.db.execute(
                statement.order_by(CompetitorRecord.updated_at.desc(), CompetitorRecord.id)
                .limit(limit)
                .offset(offset)
            )
        ).all()
        return CompetitorList(
            data=[self.view(*row) for row in rows],
            meta=PageMeta(total=total or 0, limit=limit, offset=offset),
        )

    async def get(self, competitor_id: UUID) -> CompetitorResponse:
        row = (
            await self.db.execute(self.query().where(CompetitorRecord.id == competitor_id))
        ).first()
        if row is None:
            raise DomainError(404, "not_found", "竞品不存在或无权访问")
        record, profile, run, project = row
        sections = []
        refs: list[UUID] = []
        report_id = None
        if profile is not None and run is not None:
            explicit = {str(value) for value in profile.profile_json.get("evidence_ids", [])}
            evidence = await self.db.scalars(
                select(Evidence).where(
                    Evidence.tenant_id == self.tenant_id,
                    Evidence.run_id == run.id,
                    Evidence.validity_status == "valid",
                )
            )
            refs = [
                e.id
                for e in evidence
                if str(e.id) in explicit
                or str(e.locator_json.get("competitor_name", "")).strip().lower()
                == record.normalized_name
            ]
            report = (
                await self.db.execute(
                    select(Report, ReportVersion)
                    .join(
                        ReportVersion,
                        (ReportVersion.report_id == Report.id)
                        & (ReportVersion.version == Report.current_version),
                    )
                    .where(
                        Report.run_id == run.id,
                        Report.tenant_id == self.tenant_id,
                        ReportVersion.tenant_id == self.tenant_id,
                    )
                )
            ).first()
            if report:
                report_id = report[0].id
                for section in ReportDraft.model_validate(report[1].content_json).sections:
                    claims = [c for c in section.claims if set(c.evidence_ids) & set(refs)]
                    analysis = attributed_analysis(
                        section.analysis, {str(ref) for ref in refs}, record.name
                    )
                    if claims or analysis:
                        sections.append(
                            section.model_copy(update={"claims": claims, "analysis": analysis})
                        )
        snapshots = await self.db.scalar(
            select(func.count())
            .select_from(CompetitorProfile)
            .where(
                CompetitorProfile.tenant_id == self.tenant_id,
                func.lower(func.trim(CompetitorProfile.canonical_name)) == record.normalized_name,
            )
        )
        basic = [
            record.website or (profile.profile_json.get("website") if profile else None),
            record.company,
            record.description,
            record.category,
            record.country,
            record.founded_year,
        ]
        sourced = {s.skill_id for s in sections}
        completed = sum(bool(v) for v in basic) + sum(
            s in sourced
            for s in ("product_capability", "pricing_analysis", "user_sentiment", "swot_analysis")
        )
        return CompetitorResponse(
            data=CompetitorRead(
                **self.view(record, profile, run, project).model_dump(),
                overview=CompetitorOverview.model_validate(record.overview_json)
                if record.overview_json is not None
                else CompetitorOverview(sources=[], field_sources={}, findings=[]),
                evidence_ids=refs,
                report_id=report_id,
                snapshot_count=snapshots or 0,
                sections=sections,
                completed_fields=completed,
                total_fields=10,
                completeness=completed * 10,
            )
        )

    async def save(
        self, payload: CompetitorInput, key: str, competitor_id: UUID | None = None
    ) -> CompetitorResponse:
        receipt = CommandReceipt(
            self.db, self.context, f"competitor:{competitor_id or 'create'}", key
        )
        previous = await receipt.previous(payload)
        if previous is not None:
            return CompetitorResponse.model_validate(previous)
        values = payload.model_dump(mode="json", exclude={"expected_updated_at"})
        values["normalized_name"] = payload.name.strip().lower()
        if competitor_id is None:
            result = await self.db.execute(
                insert(CompetitorRecord)
                .values(
                    **values,
                    tenant_id=self.tenant_id,
                )
                .on_conflict_do_nothing(constraint="uq_directory_tenant_name")
                .returning(CompetitorRecord.id)
            )
            competitor_id = result.scalar_one_or_none()
            if competitor_id is None:
                raise DomainError(409, "competitor_exists", "同名竞品已存在，请直接编辑现有档案")
        else:
            record = await self.db.scalar(
                select(CompetitorRecord)
                .where(
                    CompetitorRecord.id == competitor_id,
                    CompetitorRecord.tenant_id == self.tenant_id,
                )
                .with_for_update()
            )
            if record is None:
                raise DomainError(404, "not_found", "竞品不存在或无权访问")
            assert isinstance(payload, CompetitorUpdate)
            if record.updated_at != payload.expected_updated_at:
                raise DomainError(
                    409, "competitor_version_conflict", "档案已更新，请刷新后重新编辑"
                )
            # Identity names anchor immutable evidence snapshots; rename requires a new record.
            if values["normalized_name"] != record.normalized_name:
                raise DomainError(
                    422, "competitor_name_immutable", "产品名称用于关联历史证据，请新建其他竞品"
                )
            for name, value in values.items():
                setattr(record, name, value)
            await self.db.flush()
            await self.db.refresh(record)
        response = await self.get(competitor_id)
        await receipt.save(response)
        return response
