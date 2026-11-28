from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.runtime.executor import LocalRunExecutor
from app.agent.skills.registry import SkillRegistry
from app.application.auth import TenantContext
from app.application.run_preparation import RunPreparation, RunRequest
from app.core.config import Settings
from app.domain.errors import DomainError
from app.domain.run_schemas import EmptyCommand, ResumeStatus, RunCreated, RunList, RunResponse
from app.infrastructure.database.research import Project
from app.infrastructure.event_store import EventStore
from app.infrastructure.run_read_repository import RunReadRepository
from app.infrastructure.run_repository import RunRepository
from app.infrastructure.workspace_commands import CommandReceipt


class RunService:
    def __init__(self, db: AsyncSession, context: TenantContext, executor: LocalRunExecutor):
        self.db, self.context, self.executor = db, context, executor
        self.reads = RunReadRepository(db, context)

    async def get(self, run_id: UUID) -> RunResponse:
        return await self.reads.get(run_id)

    async def list(self, thread_id: UUID) -> RunList:
        return await self.reads.list(thread_id)

    async def create(
        self,
        thread_id: UUID,
        request: RunRequest,
        key: str,
        registry: SkillRegistry,
        settings: Settings,
    ) -> RunCreated:
        # Reserve capacity across transaction and scheduling.
        async with self.executor.submission_lock:
            repository = RunRepository(self.db, self.context)
            if await repository.lock_thread(thread_id) is None:
                raise DomainError(404, "not_found", "会话不存在或无权访问")
            previous = await repository.previous(thread_id, key)
            if previous is None:
                if not (
                    settings.model_configured and settings.deepseek3_api_key.get_secret_value()
                ):
                    raise DomainError(
                        503, "research_unconfigured", "模型或 DeepSeek 搜索未配置，无法开始真实研究"
                    )
                if len(self.executor.tasks) >= self.executor.capacity:
                    raise DomainError(503, "executor_busy", "本地运行容量已满，请稍后重试")
            prepared = await RunPreparation(self.db, self.context, registry).prepare(
                thread_id, request, key
            )
            if previous is None:
                await self.reads.mark_project_running(prepared.run_id)
                await self.db.commit()
                try:
                    await self.executor.submit(self.context, prepared.run_id)
                except Exception:
                    await EventStore(
                        self.executor.runner.resources.sessions, self.context, prepared.run_id
                    ).finish("failed", "executor_submit_failed", None)
                    raise
        return RunCreated(
            data=(await self.get(prepared.run_id)).data,
            events_url=f"/api/v1/runs/{prepared.run_id}/events",
        )

    async def cancel(self, run_id: UUID) -> RunResponse:
        # Release this API session's read transaction before the executor's short transactions.
        await self.reads.row(run_id)
        await self.db.rollback()
        sessions = self.executor.runner.resources.sessions
        store = EventStore(sessions, self.context, run_id)
        await store.request_cancel()
        await self.executor.request_cancel(self.context, run_id)
        return await self.get(run_id)

    async def resume_status(self, run_id: UUID) -> ResumeStatus:
        run = await self.reads.row(run_id)
        result = ResumeStatus(run_id=run.id, available=False)
        if run.status not in {"failed", "cancelled", "needs_review"} or not run.error_code:
            return result
        snapshot = await self.executor.runner.resume_snapshot(self.context, run_id)
        if snapshot is not None:
            result.available = bool(snapshot.next) or snapshot.values.get("status") in {
                "completed",
                "needs_review",
            }
            result.pending_nodes = [task.name for task in snapshot.tasks if task.result is None]
            result.checkpoint_at = (
                datetime.fromisoformat(snapshot.created_at) if snapshot.created_at else None
            )
        return result

    async def resume(self, run_id: UUID, key: str, settings: Settings) -> RunResponse:
        async with self.executor.submission_lock:
            run = await self.reads.row(run_id)
            repository = RunRepository(self.db, self.context)
            await repository.lock_thread(run.thread_id)
            receipt = CommandReceipt(self.db, self.context, f"run:resume:{run_id}", key)
            if await receipt.previous(EmptyCommand()) is not None:
                return await self.get(run_id)
            run = await self.reads.row(run_id)
            if (await repository.active(run.thread_id)) is not None:
                raise DomainError(409, "run_conflict", "会话中已有运行，请等待其结束后续跑")
            project = await self.db.scalar(
                select(Project)
                .where(Project.id == run.project_id, Project.tenant_id == self.context.tenant_id)
                .with_for_update()
            )
            if project is None or project.status == "archived":
                raise DomainError(409, "project_archived", "项目已归档，无法继续研究")
            if len(self.executor.tasks) >= self.executor.capacity or (
                run_id in self.executor.tasks and not self.executor.tasks[run_id].done()
            ):
                raise DomainError(503, "executor_busy", "本地运行容量已满，请稍后重试")
            if not settings.model_configured or not settings.deepseek3_api_key.get_secret_value():
                raise DomainError(503, "research_unconfigured", "模型或搜索未配置，无法继续研究")
            info = await self.resume_status(run_id)
            if not info.available:
                raise DomainError(409, "run_not_resumable", "此运行没有可继续的研究断点")
            events = EventStore(self.executor.runner.resources.sessions, self.context, run_id)
            locked = await events.lock(self.db)
            locked.status, locked.error_code, locked.finished_at = "pending", None, None
            project.status = "running"
            await events.append(
                self.db,
                locked,
                "run.resumed",
                {
                    "status": "pending",
                    "pending_nodes": info.pending_nodes,
                    "checkpoint_at": info.checkpoint_at.isoformat() if info.checkpoint_at else None,
                },
            )
            await receipt.save(await self.get(run_id))
            try:
                await self.executor.submit(self.context, run_id)
            except Exception:
                await events.finish("failed", "executor_submit_failed", None)
                raise
        return await self.get(run_id)
