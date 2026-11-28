"""Workspace statistics computed from tenant-owned persisted records."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.auth import TenantContext
from app.domain.schemas import ProjectView
from app.domain.workspace_schemas import CollectionDay, WorkspaceSummary
from app.infrastructure.database.events import RunEvent, ToolCall
from app.infrastructure.database.knowledge import Evidence, Report, ReportVersion, RuntimeCall
from app.infrastructure.database.research import Project, Run
from app.infrastructure.database.workspace import CompetitorRecord


class WorkspaceAnalytics:
    def __init__(self, db: AsyncSession, context: TenantContext):
        self.db, self.tenant_id = db, context.tenant_id

    async def summary(self, days: int = 30) -> WorkspaceSummary:
        recent = datetime.now(UTC) - timedelta(days=7)
        cutoff = datetime.now(UTC) - timedelta(days=days) if days else None
        project_counts = {
            key: count
            for key, count in (
                await self.db.execute(
                    select(Project.status, func.count())
                    .where(Project.tenant_id == self.tenant_id)
                    .group_by(Project.status)
                )
            ).all()
        }
        run_counts = {
            key: count
            for key, count in (
                await self.db.execute(
                    select(Run.status, func.count())
                    .where(Run.tenant_id == self.tenant_id)
                    .group_by(Run.status)
                )
            ).all()
        }
        scenarios = {
            key: count
            for key, count in (
                await self.db.execute(
                    select(Project.scenario_skill_id, func.count())
                    .where(Project.tenant_id == self.tenant_id)
                    .group_by(Project.scenario_skill_id)
                )
            ).all()
        }
        report_status = ReportVersion.content_json["status"].astext
        report_counts = {
            key: count
            for key, count in (
                await self.db.execute(
                    select(report_status, func.count())
                    .join(
                        Report,
                        (ReportVersion.report_id == Report.id)
                        & (ReportVersion.version == Report.current_version),
                    )
                    .where(
                        Report.tenant_id == self.tenant_id,
                        ReportVersion.tenant_id == self.tenant_id,
                    )
                    .group_by(report_status)
                )
            ).all()
        }
        evidence_filters = [
            Evidence.tenant_id == self.tenant_id,
            Evidence.validity_status == "valid",
        ]
        if cutoff:
            evidence_filters.append(Evidence.created_at >= cutoff)
        categories = {
            key: count
            for key, count in (
                await self.db.execute(
                    select(Evidence.category, func.count())
                    .where(*evidence_filters)
                    .group_by(Evidence.category)
                )
            ).all()
        }
        trend = (
            await self.db.execute(
                select(func.date(Evidence.created_at), func.count())
                .where(*evidence_filters)
                .group_by(func.date(Evidence.created_at))
                .order_by(func.date(Evidence.created_at))
            )
        ).all()
        tokens = (
            (
                await self.db.execute(
                    select(Run.usage_json["total_tokens"].as_integer()).where(
                        Run.tenant_id == self.tenant_id,
                        Run.usage_json["total_tokens"].as_integer().is_not(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        average = await self.db.scalar(
            select(func.avg(func.extract("epoch", Run.finished_at - Run.started_at))).where(
                Run.tenant_id == self.tenant_id,
                Run.started_at.is_not(None),
                Run.finished_at.is_not(None),
            )
        )
        model_filter = [RuntimeCall.tenant_id == self.tenant_id, RuntimeCall.kind == "model"]
        response = await self.db.scalar(
            select(
                func.avg(func.extract("epoch", RuntimeCall.ended_at - RuntimeCall.started_at))
            ).where(*model_filter)
        )
        return WorkspaceSummary(
            project_counts=project_counts,
            recent_project_count=await self.db.scalar(
                select(func.count())
                .select_from(Project)
                .where(Project.tenant_id == self.tenant_id, Project.created_at >= recent)
            )
            or 0,
            recent_projects=[
                ProjectView.model_validate(row)
                for row in await self.db.scalars(
                    select(Project)
                    .where(Project.tenant_id == self.tenant_id)
                    .order_by(Project.updated_at.desc(), Project.id)
                    .limit(6)
                )
            ],
            scenario_counts=scenarios,
            report_counts=report_counts,
            recent_report_count=await self.db.scalar(
                select(func.count())
                .select_from(Report)
                .where(Report.tenant_id == self.tenant_id, Report.created_at >= recent)
            )
            or 0,
            followed_count=await self.db.scalar(
                select(func.count())
                .select_from(CompetitorRecord)
                .where(
                    CompetitorRecord.tenant_id == self.tenant_id,
                    CompetitorRecord.followed.is_(True),
                )
            )
            or 0,
            competitor_count=await self.db.scalar(
                select(func.count())
                .select_from(CompetitorRecord)
                .where(CompetitorRecord.tenant_id == self.tenant_id)
            )
            or 0,
            intelligence_count=sum(categories.values()),
            source_count=await self.db.scalar(
                select(func.count(func.distinct(Evidence.source_id))).where(*evidence_filters)
            )
            or 0,
            category_counts=categories,
            collection_trend=[CollectionDay(date=day, count=count) for day, count in trend],
            run_counts=run_counts,
            run_average_seconds=float(average) if average is not None else None,
            total_tokens=sum(tokens) if tokens else None,
            known_token_runs=len(tokens),
            tool_call_count=await self.db.scalar(
                select(func.count())
                .select_from(ToolCall)
                .where(ToolCall.tenant_id == self.tenant_id)
            )
            or 0,
            model_call_count=await self.db.scalar(
                select(func.count()).select_from(RuntimeCall).where(*model_filter)
            )
            or 0,
            repair_count=await self.db.scalar(
                select(func.count())
                .select_from(RunEvent)
                .where(RunEvent.tenant_id == self.tenant_id, RunEvent.type == "review.failed")
            )
            or 0,
            average_response_seconds=float(response) if response is not None else None,
        )
