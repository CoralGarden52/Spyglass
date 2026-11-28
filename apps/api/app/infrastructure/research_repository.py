from typing import Any, cast
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.auth import TenantContext
from app.domain.errors import DomainError
from app.domain.schemas import ProjectCard, ProjectInput, ThreadInput
from app.infrastructure.database.knowledge import Claim, CompetitorProfile, Report, Source
from app.infrastructure.database.research import Message, Project, Run, Thread
from app.infrastructure.run_repository import ACTIVE_STATUSES


class ResearchRepository:
    def __init__(self, database: AsyncSession, context: TenantContext) -> None:
        self.database = database
        self.context = context

    async def project(self, project_id: UUID) -> Project | None:
        return cast(
            Project | None,
            await self.database.scalar(
                select(Project).where(
                    Project.id == project_id, Project.tenant_id == self.context.tenant_id
                )
            ),
        )

    async def list_projects(
        self,
        query: str,
        limit: int,
        offset: int,
        status: str = "",
        sort: str = "updated",
        scenario: str = "",
    ) -> tuple[list[ProjectCard], int]:
        filters = [Project.tenant_id == self.context.tenant_id]
        if status:
            filters.append(Project.status == status)
        if scenario:
            filters.append(Project.scenario_skill_id == scenario)
        if query:
            filters.append(Project.title.icontains(query, autoescape=True))
        total = await self.database.scalar(
            select(func.count()).select_from(Project).where(*filters)
        )
        ordering: Any = {
            "updated": Project.updated_at.desc(),
            "created": Project.created_at.desc(),
            "title": Project.title.asc(),
        }[sort]
        rows = list(
            await self.database.scalars(
                select(Project)
                .where(*filters)
                .order_by(ordering, Project.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        ids = [row.id for row in rows]
        counts: dict[str, dict[UUID, int]] = {}
        for label, entity in [
            ("source_count", Source),
            ("claim_count", Claim),
            ("competitor_count", CompetitorProfile),
        ]:
            results = await self.database.execute(
                select(Run.project_id, func.count(entity.id))
                .join(entity, entity.run_id == Run.id)
                .where(
                    Run.tenant_id == self.context.tenant_id,
                    entity.tenant_id == self.context.tenant_id,
                    Run.project_id.in_(ids),
                )
                .group_by(Run.project_id)
            )
            counts[label] = {key: count for key, count in results.all()}
        reports = (
            (
                await self.database.execute(
                    select(Report)
                    .where(Report.tenant_id == self.context.tenant_id, Report.project_id.in_(ids))
                    .order_by(Report.created_at)
                )
            )
            .scalars()
            .all()
        )
        threads = (
            (
                await self.database.execute(
                    select(Thread)
                    .where(Thread.tenant_id == self.context.tenant_id, Thread.project_id.in_(ids))
                    .order_by(Thread.created_at)
                )
            )
            .scalars()
            .all()
        )
        report_ids = {r.project_id: r.id for r in reports}
        thread_ids = {t.project_id: t.id for t in threads}
        return [
            ProjectCard(
                **{
                    field: getattr(row, field)
                    for field in (
                        "id",
                        "tenant_id",
                        "title",
                        "mode",
                        "scenario_skill_id",
                        "status",
                        "created_at",
                        "updated_at",
                    )
                },
                source_count=counts["source_count"].get(row.id, 0),
                claim_count=counts["claim_count"].get(row.id, 0),
                competitor_count=counts["competitor_count"].get(row.id, 0),
                report_id=report_ids.get(row.id),
                thread_id=thread_ids.get(row.id),
            )
            for row in rows
        ], int(total or 0)

    async def archive(self, project_id: UUID) -> Project:
        row = await self.database.scalar(
            select(Project)
            .where(Project.id == project_id, Project.tenant_id == self.context.tenant_id)
            .with_for_update()
        )
        if row is None:
            raise DomainError(404, "not_found", "调研不存在或无权访问")
        active = await self.database.scalar(
            select(Run.id)
            .where(
                Run.project_id == project_id,
                Run.tenant_id == self.context.tenant_id,
                Run.status.in_(ACTIVE_STATUSES),
            )
            .limit(1)
        )
        if active:
            raise DomainError(409, "active_run_conflict", "请先结束项目中的运行，再归档")
        if row.status != "archived":
            row.status = "archived"
            await self.database.flush()
            await self.database.refresh(row)
        return row

    async def create_project(self, payload: ProjectInput, key: str, fingerprint: str) -> Project:
        values = payload.model_dump() | {
            "tenant_id": self.context.tenant_id,
            "created_by": self.context.user_id,
            "idempotency_key": key,
            "request_hash": fingerprint,
        }
        await self.database.execute(
            insert(Project).values(**values).on_conflict_do_nothing(constraint="uq_project_request")
        )
        row = await self.database.scalar(
            select(Project).where(
                Project.tenant_id == self.context.tenant_id,
                Project.created_by == self.context.user_id,
                Project.idempotency_key == key,
            )
        )
        assert row is not None
        return row

    async def thread(self, thread_id: UUID) -> Thread | None:
        return cast(
            Thread | None,
            await self.database.scalar(
                select(Thread).where(
                    Thread.id == thread_id, Thread.tenant_id == self.context.tenant_id
                )
            ),
        )

    async def threads(self, project_id: UUID) -> list[Thread]:
        return list(
            await self.database.scalars(
                select(Thread)
                .where(Thread.project_id == project_id, Thread.tenant_id == self.context.tenant_id)
                .order_by(Thread.created_at.desc(), Thread.id)
                .limit(100)
            )
        )

    async def create_thread(self, payload: ThreadInput, key: str, fingerprint: str) -> Thread:
        values = payload.model_dump() | {
            "tenant_id": self.context.tenant_id,
            "created_by": self.context.user_id,
            "idempotency_key": key,
            "request_hash": fingerprint,
        }
        await self.database.execute(
            insert(Thread).values(**values).on_conflict_do_nothing(constraint="uq_thread_request")
        )
        row = await self.database.scalar(
            select(Thread).where(
                Thread.tenant_id == self.context.tenant_id,
                Thread.created_by == self.context.user_id,
                Thread.idempotency_key == key,
            )
        )
        assert row is not None
        return row

    async def messages(self, thread_id: UUID) -> list[Message]:
        rows = await self.database.scalars(
            select(Message)
            .where(Message.tenant_id == self.context.tenant_id, Message.thread_id == thread_id)
            .order_by(Message.sequence)
        )
        return list(rows)
