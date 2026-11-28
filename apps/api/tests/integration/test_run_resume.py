"""Resume real LangGraph checkpoints in a disposable PostgreSQL database."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.agent.runtime.checkpoint import postgres_checkpoint, run_checkpoint_config
from app.agent.runtime.contracts import ModelInput, ModelReply
from app.agent.runtime.executor import LocalRunExecutor, ResearchRunner
from app.infrastructure.database.knowledge import ReportVersion
from app.infrastructure.database.research import Run
from app.infrastructure.event_store import fail_orphaned_runs
from tests.integration.test_run_api import (
    create_run,
    history,
    read_sse,
    sse_events,
    wait_planner,
    wait_terminal,
)
from tests.integration.test_skill_snapshots import thread
from tests.integration.test_skills import headers, register
from tests.runtime_fixtures import ControlledModel, ControlledTools

pytestmark = pytest.mark.integration
pytest_plugins = ["tests.integration.test_run_api"]


class InterruptedModel(ControlledModel):
    def __init__(self, stage: str):
        super().__init__()
        self.stage, self.interrupted = stage, False

    async def generate(self, call: ModelInput) -> ModelReply:
        if call.context.get("skill_id", call.role) == self.stage and not self.interrupted:
            self.interrupted = True
            # Let parallel siblings commit their successful pending writes first.
            await asyncio.sleep(0.3)
            raise RuntimeError("controlled interruption")
        return await super().generate(call)


def resume(client: TestClient, run_id: str, key: str | None = None):
    return client.post(
        f"/api/v1/runs/{run_id}/resume",
        json={},
        headers={**headers(client), "Idempotency-Key": key or str(uuid4())},
    )


@pytest.mark.parametrize(
    "stage", ["writer", "pricing_analysis", "swot_analysis", "reviewer", "market_landscape"]
)
@pytest.mark.parametrize("legacy", [False, True])
def test_resume_skips_completed_work_and_preserves_history(
    api_client: TestClient,
    controlled_run: tuple[ControlledModel, ControlledTools],
    stage: str,
    legacy: bool,
) -> None:
    _, tools = controlled_run
    model = InterruptedModel(stage)
    executor = api_client.app.state.executor
    executor.runner.model = model
    register(api_client)
    thread_id = thread(api_client)
    if stage == "market_landscape":
        response = api_client.post(
            f"/api/v1/threads/{thread_id}/runs",
            json={
                "user_message": "CONTROLLED SYNTHETIC FIXTURE: Alpha",
                "advanced_skill_ids": [
                    "business_model",
                    "strategic_recommendation",
                ],
            },
            headers=headers(api_client),
        )
        assert response.status_code == 201, response.text
        first_id = response.json()["data"]["id"]
    else:
        first_id = create_run(api_client, thread_id)["id"]
    first = wait_terminal(api_client, first_id)
    assert first["error_code"] == "runtime_error_RuntimeError" or (
        stage in {"swot_analysis", "market_landscape"}
        and first["error_code"] == "runtime_error_ExceptionGroup"
    ), first
    run_id = UUID(first["id"])
    old_events = history(api_client, first["id"])
    saved_calls, saved_searches = model.calls.copy(), tools.search_count

    async def versions() -> list[dict[str, Any]]:
        async with api_client.app.state.resources.sessions() as db:
            rows = await db.scalars(
                select(ReportVersion)
                .where(ReportVersion.run_id == run_id)
                .order_by(ReportVersion.version)
            )
            return [{"version": row.version, "content": row.content_json} for row in rows]

    before = api_client.portal.call(versions)
    assert before and before[-1]["content"]["status"] == "needs_review"

    async def restart() -> None:
        pending = executor.tasks.get(run_id)
        if pending is not None:
            await pending
        async with api_client.app.state.resources.sessions() as db:
            run = await db.get(Run, run_id)
            if legacy:
                async with postgres_checkpoint(executor.runner.settings) as saver:
                    saved = await saver.aget_tuple(run_checkpoint_config(run))
                    assert saved is not None
                    config = await saver.aput(
                        {"configurable": {"thread_id": str(thread_id), "checkpoint_ns": ""}},
                        saved.checkpoint,
                        saved.metadata,
                        saved.checkpoint["channel_versions"],
                    )
                    writes = saved.pending_writes or []
                    for task in dict.fromkeys(task for task, _, _ in writes):
                        await saver.aput_writes(
                            config,
                            [(channel, value) for owner, channel, value in writes if owner == task],
                            task,
                        )
                    await saver.adelete_thread(str(run_id))
            # Startup orphan handling is followed by a new executor with no in-memory tasks.
            run.status = "running"
            await db.commit()
        await fail_orphaned_runs(api_client.app.state.resources.sessions)
        runner = ResearchRunner(executor.runner.resources, executor.runner.settings, model, tools)
        api_client.app.state.executor = LocalRunExecutor(runner, executor.capacity)

    api_client.portal.call(restart)
    info = api_client.get(f"/api/v1/runs/{run_id}/resume")
    assert info.status_code == 200, info.text
    assert info.json()["available"] is True
    assert info.json()["pending_nodes"]
    expected = {
        "writer": "writer",
        "reviewer": "reviewer",
        "pricing_analysis": "pricing",
        "swot_analysis": "synthesis",
        "market_landscape": "market",
    }
    assert info.json()["pending_nodes"] == [expected[stage]]
    assert info.json()["checkpoint_at"]
    # A successor on the same business Thread must not replace the earlier Run's checkpoint.
    successor = wait_terminal(api_client, create_run(api_client, thread_id)["id"])
    assert successor["status"] == "completed", successor
    saved_calls, saved_searches = model.calls.copy(), tools.search_count
    key = str(uuid4())
    response = resume(api_client, str(run_id), key)
    assert response.status_code == 200, response.text
    final = wait_terminal(api_client, str(run_id))
    assert final["id"] == first["id"]
    assert final["status"] == "completed", final
    assert final["error_code"] is None
    assert final["started_at"] == first["started_at"]
    assert final["selection"] == first["selection"]
    assert final["report_id"] == first["report_id"]
    assert tools.search_count == saved_searches
    for role in ("planner", "collector", "normalizer", "product_capability", "user_sentiment"):
        assert model.calls[role] == saved_calls[role], (role, model.calls, saved_calls)
    if stage != "pricing_analysis":
        assert model.calls["pricing_analysis"] == saved_calls["pricing_analysis"]
    if stage in {"writer", "reviewer"}:
        assert model.calls["swot_analysis"] == saved_calls["swot_analysis"]
    if stage == "market_landscape":
        assert model.calls["swot_analysis"] == saved_calls["swot_analysis"] + 1
        assert model.calls["business_model"] == saved_calls["business_model"] + 1
    after = api_client.portal.call(versions)
    assert after[: len(before)] == before
    assert len(after) > len(before)
    assert after[-1]["content"]["status"] == "complete"
    assert not after[-1]["content"]["limitations"]
    assert all(a["status"] != "insufficient_evidence" for a in after[-1]["content"]["sections"])
    messages = api_client.get(f"/api/v1/threads/{thread_id}/messages").json()["data"]
    assert (
        len(
            [
                m
                for m in messages
                if m["role"] == "assistant" and m["content_json"]["run_id"] == str(run_id)
            ]
        )
        == 1
    )
    assert resume(api_client, str(run_id), key).status_code == 200
    assert resume(api_client, str(run_id)).status_code == 409
    events = history(api_client, str(run_id))
    assert events[: len(old_events)] == old_events
    assert len([e for e in events if e["type"] == "run.resumed"]) == 1
    assert events[-1]["type"] == "run.completed"
    assert len({e["event_id"] for e in events}) == len(events)
    status, _, body = read_sse(api_client, str(run_id))
    assert status == 200 and sse_events(body) == events
    assert api_client.get(f"/api/v1/runs/{successor['id']}").json()["data"]["status"] == "completed"
    assert api_client.get(f"/api/v1/runs/{run_id}/resume").json()["available"] is False


def test_resume_auth_tenant_and_missing_checkpoint(api_client: TestClient, controlled_run) -> None:
    absent = str(uuid4())
    assert api_client.get(f"/api/v1/runs/{absent}/resume").status_code == 401
    register(api_client)
    model = InterruptedModel("planner")
    api_client.app.state.executor.runner.model = model
    own_thread = thread(api_client)
    run = wait_terminal(api_client, create_run(api_client, own_thread)["id"])
    run_id = run["id"]
    assert api_client.get(f"/api/v1/runs/{run_id}/resume").json()["available"] is True
    assert api_client.post(f"/api/v1/runs/{run_id}/resume", json={}).status_code == 403
    assert (
        api_client.post(
            f"/api/v1/runs/{run_id}/resume",
            json={},
            headers={"X-CSRF-Token": api_client.cookies["sg_csrf"]},
        ).status_code
        == 422
    )
    api_client.post("/api/v1/auth/logout", headers=headers(api_client)).raise_for_status()
    register(api_client, "other-resume@example.com")
    assert api_client.get(f"/api/v1/runs/{run_id}/resume").status_code == 404
    assert resume(api_client, run_id).status_code == 404
    assert resume(api_client, absent).status_code == 404


def test_resume_is_idempotent_blocks_concurrent_runs_and_can_be_cancelled_again(
    api_client: TestClient,
    gated_run,
) -> None:
    register(api_client)
    thread_id = thread(api_client)
    run_id = create_run(api_client, thread_id)["id"]
    wait_planner(api_client, gated_run)

    def cancel() -> None:
        response = api_client.post(
            f"/api/v1/runs/{run_id}/cancel", json={}, headers=headers(api_client)
        )
        assert response.status_code == 200, response.text
        assert wait_terminal(api_client, run_id)["status"] == "cancelled"

    cancel()
    key = str(uuid4())

    async def clear() -> None:
        gated_run.entered.clear()

    api_client.portal.call(clear)
    with ThreadPoolExecutor(max_workers=2) as requests:
        replies = list(requests.map(lambda _: resume(api_client, run_id, key), range(2)))
    assert [response.status_code for response in replies] == [200, 200]
    wait_planner(api_client, gated_run)
    assert resume(api_client, run_id, key).status_code == 200
    assert resume(api_client, run_id).status_code == 409
    conflict = api_client.post(
        f"/api/v1/threads/{thread_id}/runs",
        json={"user_message": "CONTROLLED SYNTHETIC FIXTURE successor"},
        headers=headers(api_client),
    )
    assert conflict.status_code == 409
    cancel()

    async def release() -> None:
        gated_run.release.set()

    api_client.portal.call(release)
    assert resume(api_client, run_id).status_code == 200
    assert wait_terminal(api_client, run_id)["status"] == "completed"
    events = history(api_client, run_id)
    for kind in ("run.resumed", "run.cancel_requested", "run.cancelled"):
        assert sum(e["type"] == kind for e in events) == 2
    messages = api_client.get(f"/api/v1/threads/{thread_id}/messages").json()["data"]
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[-1]["content_json"]["status"] == "completed"


@pytest.mark.parametrize("reason", ["missing_checkpoint", "archived"])
def test_resume_rejects_unavailable_checkpoint_or_archived_project(
    api_client: TestClient,
    controlled_run,
    reason: str,
) -> None:
    register(api_client)
    api_client.app.state.executor.runner.model = InterruptedModel("planner")
    run = wait_terminal(api_client, create_run(api_client, thread(api_client))["id"])
    if reason == "archived":
        response = api_client.delete(
            f"/api/v1/research/{run['project_id']}", headers=headers(api_client)
        )
        assert response.status_code == 200, response.text
    else:

        async def delete_checkpoint() -> None:
            async with postgres_checkpoint(api_client.app.state.executor.runner.settings) as saver:
                await saver.adelete_thread(run["id"])

        api_client.portal.call(delete_checkpoint)
        assert api_client.get(f"/api/v1/runs/{run['id']}/resume").json()["available"] is False
    response = resume(api_client, run["id"])
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == (
        "project_archived" if reason == "archived" else "run_not_resumable"
    )


def test_graph_complete_checkpoint_can_finish_orphaned_business_state(
    api_client: TestClient,
    controlled_run,
) -> None:
    register(api_client)
    model, tools = controlled_run
    original = wait_terminal(api_client, create_run(api_client, thread(api_client))["id"])
    assert original["status"] == "completed"
    calls, searches = model.calls.copy(), tools.search_count

    async def orphan() -> None:
        async with api_client.app.state.resources.sessions() as db:
            run = await db.get(Run, UUID(original["id"]))
            run.status, run.finished_at = "running", None
            await db.commit()
        await fail_orphaned_runs(api_client.app.state.resources.sessions)

    api_client.portal.call(orphan)
    info = api_client.get(f"/api/v1/runs/{original['id']}/resume").json()
    assert info["available"] is True and info["pending_nodes"] == []
    assert resume(api_client, original["id"]).status_code == 200
    assert wait_terminal(api_client, original["id"])["status"] == "completed"
    assert model.calls == calls and tools.search_count == searches
