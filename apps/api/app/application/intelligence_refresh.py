"""Explicit intelligence updates reuse the same durable research execution path."""

from uuid import uuid5

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.runtime.executor import LocalRunExecutor
from app.agent.skills.registry import SkillRegistry
from app.application.auth import TenantContext
from app.application.research import ResearchService
from app.application.run_preparation import RunRequest
from app.application.runs import RunService
from app.core.config import Settings
from app.domain.errors import DomainError
from app.domain.run_schemas import RunCreated
from app.domain.schemas import ProjectInput, ThreadInput
from app.domain.workspace_schemas import IntelligenceRefresh
from app.infrastructure.competitor_repository import CompetitorRepository
from app.infrastructure.database.research import Run


class IntelligenceRefreshService:
    def __init__(self, db: AsyncSession, context: TenantContext, executor: LocalRunExecutor):
        self.db, self.context, self.executor = db, context, executor

    async def refresh(
        self, payload: IntelligenceRefresh, key: str, registry: SkillRegistry, settings: Settings
    ) -> RunCreated:
        directory = CompetitorRepository(self.db, self.context)
        items = [
            (await directory.get(competitor_id)).data for competitor_id in payload.competitor_ids
        ]
        # Stable keys cover retries at every committed boundary, including process restarts.
        request_key = uuid5(
            self.context.tenant_id, f"{self.context.user_id}:intelligence:{key}"
        ).hex
        previous = await self.db.scalar(
            select(Run.id)
            .where(
                Run.tenant_id == self.context.tenant_id,
                Run.user_id == self.context.user_id,
                Run.idempotency_key == request_key + ":run",
            )
            .limit(1)
        )
        if previous is None and not (
            settings.model_configured and settings.deepseek3_api_key.get_secret_value()
        ):
            raise DomainError(
                503, "research_unconfigured", "模型或 DeepSeek 搜索未配置，无法更新情报"
            )
        names = "、".join(item.name for item in items)
        research = ResearchService(self.db, self.context)
        project = await research.create_project(
            ProjectInput(title=("竞品动态更新 · " + names)[:200], mode="quick"),
            request_key + ":project",
        )
        thread = await research.create_thread(
            ThreadInput(project_id=project.data.id, title="主动情报更新"), request_key + ":thread"
        )
        message = (
            f"更新这些竞品的最新公开情报：{names}。重点核验近期产品发布、定价调整、用户反馈和市场变化。"
            "保留发布时间、来源和引用；缺失数据简洁说明，不得把采集时间当成发布时间。"
            "这次是用户手动触发的更新，不代表已开启定时监测。\n"
            + "\n".join(
                f"{item.name}：{item.website[:300] if item.website else '未提供官网'}"
                for item in items
            )
        )
        return await RunService(self.db, self.context, self.executor).create(
            thread.data.id,
            RunRequest(user_message=message, mode="quick"),
            request_key + ":run",
            registry,
            settings,
        )
