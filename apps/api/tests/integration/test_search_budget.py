"""Run-scoped search attempts use the real database and controlled providers."""

import asyncio
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.agent.agents.queries import gap_search_key, search_direction_key
from app.agent.runtime.context import NodeContext
from app.agent.runtime.contracts import EvidenceGap, SearchTask
from app.application.auth import AuthService
from app.application.run_preparation import RunPreparation, RunRequest
from app.infrastructure.database.events import ToolCall
from app.infrastructure.database.knowledge import RuntimeCall
from app.infrastructure.providers.chat import ProviderError
from app.infrastructure.research_store import ResearchStore
from tests.integration.test_skill_snapshots import thread
from tests.integration.test_skills import register
from tests.runtime_fixtures import ControlledModel, ControlledTools

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("outcome", ["completed", "empty", "failed"])
@pytest.mark.parametrize("search_index", [0, 1, 2, None])
def test_search_is_reserved_before_call_and_survives_new_contexts(
    api_client: TestClient, outcome: str, search_index: int | None
) -> None:
    register(api_client)
    thread_id = thread(api_client)
    other_thread = thread(api_client)
    token = api_client.cookies["sg_session"]

    class CountingTools(ControlledTools):
        async def execute(self, *args, **kwargs):
            self.search_count += 1
            await asyncio.sleep(0.02)
            if outcome == "failed":
                raise ProviderError("search_http_429")
            return [] if outcome == "empty" else [{"excerpt": "controlled pricing summary"}]

    async def exercise():
        async with api_client.app.state.resources.sessions() as db:
            context = await AuthService(db, api_client.app.state.settings).resolve(token)
            preparation = RunPreparation(db, context, api_client.app.state.skills)
            first = await preparation.prepare(
                thread_id, RunRequest(user_message="Controlled fixture Alpha"), str(uuid4())
            )
            second = await preparation.prepare(
                other_thread, RunRequest(user_message="Controlled fixture Alpha"), str(uuid4())
            )
        definitions = {"general_analysis": {"allowed_tools": ["deepseek_search"]}}
        tools = CountingTools()
        store = ResearchStore(api_client.app.state.resources.sessions, context, first.run_id)
        task = SearchTask(
            query="Alpha official pricing",
            category="pricing",
            competitor_name="Alpha",
            search_index=search_index if search_index is not None else 0,
        )
        gap = EvidenceGap(
            competitor_name="Alpha", category="pricing", missing_information="implementation fee"
        )
        key = gap_search_key(gap) if search_index is None else search_direction_key(task)
        assert (
            len(
                {
                    search_direction_key(task.model_copy(update={"search_index": index}))
                    for index in range(3)
                }
            )
            == 3
        )
        same_direction = task.model_copy(
            update={"query": "Alpha enterprise plans and quotas", "competitor_name": " ALPHA "}
        )
        assert search_direction_key(same_direction) == search_direction_key(task)
        assert gap_search_key(
            gap.model_copy(
                update={"competitor_name": " ALPHA ", "missing_information": "Implementation  fee"}
            )
        ) == gap_search_key(gap)

        async def invoke(run_store, query):
            # Recreate the context, as happens on a later graph invocation.
            return await NodeContext(run_store, ControlledModel(), tools, definitions).tool(
                "deepseek_search",
                {"query": query, "count": 5},
                "general_analysis",
                idempotency_key=key,
            )

        results = await asyncio.gather(
            invoke(store, task.query), invoke(store, same_direction.query), return_exceptions=True
        )
        if outcome == "failed":
            assert sum(isinstance(result, ProviderError) for result in results) == 1
        else:
            assert not any(isinstance(result, Exception) for result in results)
        assert await invoke(store, "Alpha prices another wording") == []
        assert tools.search_count == 1
        calls = await store.rows(ToolCall)
        assert len(calls) == 1 and calls[0].idempotency_key == key
        assert calls[0].status == ("failed" if outcome == "failed" else "completed")
        assert len(await store.rows(RuntimeCall)) == 1
        history = await store.events.history(0)
        assert sum(event.type == "tool.started" for event in history) == 1
        assert sum(event.type == "tool.completed" for event in history) == 1

        # A separate Run has its own allowance for the same product/direction.
        other_store = ResearchStore(api_client.app.state.resources.sessions, context, second.run_id)
        if outcome == "failed":
            with pytest.raises(ProviderError, match="search_http_429"):
                await invoke(other_store, task.query)
        else:
            await invoke(other_store, task.query)
        assert tools.search_count == 2
        assert len(await other_store.rows(ToolCall)) == 1

    api_client.portal.call(exercise)
