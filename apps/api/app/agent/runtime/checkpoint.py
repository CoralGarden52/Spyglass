from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import CheckpointTuple
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from sqlalchemy.engine import make_url

from app.core.config import Settings
from app.infrastructure.database.research import Run


def run_checkpoint_config(run: Run) -> RunnableConfig:
    return {
        "configurable": {"thread_id": str(run.id), "checkpoint_ns": ""},
        "recursion_limit": 100,
    }


async def find_run_checkpoint(saver: AsyncPostgresSaver, run: Run) -> CheckpointTuple | None:
    saved = await saver.aget_tuple(run_checkpoint_config(run))
    if saved is not None:
        values = saved.checkpoint["channel_values"]
        if not checkpoint_belongs_to_run(values, run):
            raise ValueError("checkpoint_identity_mismatch")
        return saved
    # Before Run-scoped checkpoint keys, all Runs shared the business Thread key.
    async for candidate in saver.alist({"configurable": {"thread_id": str(run.thread_id)}}):
        values = candidate.checkpoint["channel_values"]
        if checkpoint_belongs_to_run(values, run):
            return candidate
    return None


def checkpoint_belongs_to_run(values: dict[str, Any], run: Run) -> bool:
    return all(
        values.get(key) == str(value)
        for key, value in {
            "run_id": run.id,
            "tenant_id": run.tenant_id,
            "thread_id": run.thread_id,
            "project_id": run.project_id,
        }.items()
    )


async def import_run_checkpoint(
    saver: AsyncPostgresSaver, run: Run, saved: CheckpointTuple
) -> None:
    if saved.config["configurable"]["thread_id"] == str(run.id):
        return
    config = await saver.aput(
        run_checkpoint_config(run),
        saved.checkpoint,
        saved.metadata,
        saved.checkpoint["channel_versions"],
    )
    writes = saved.pending_writes if saved.pending_writes is not None else []
    for task_id in dict.fromkeys(task_id for task_id, _, _ in writes):
        await saver.aput_writes(
            config,
            [(channel, value) for task, channel, value in writes if task == task_id],
            task_id,
        )


@asynccontextmanager
async def postgres_checkpoint(settings: Settings) -> AsyncIterator[AsyncPostgresSaver]:
    url = make_url(settings.database_url.get_secret_value()).set(drivername="postgresql")
    async with await AsyncConnection.connect(
        url.render_as_string(False),
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
        options="-c search_path=langgraph",
        connect_timeout=5,
    ) as conn:
        saver = AsyncPostgresSaver(conn)
        # SDK migration runs once in Alembic 0005, before traffic. Setup here
        # can deadlock CREATE INDEX CONCURRENTLY across concurrent Runs.
        yield saver
