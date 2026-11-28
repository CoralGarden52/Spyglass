import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from tests.integration.test_skill_snapshots import thread
from tests.integration.test_skills import headers, register
from tests.runtime_fixtures import ControlledModel, ControlledTools

pytestmark = pytest.mark.integration


def test_greeting_reply_is_persisted_idempotent_and_skips_research(api_client: TestClient):
    register(api_client)
    thread_id = thread(api_client)
    executor = api_client.app.state.executor
    model, tools = ControlledModel(), ControlledTools()
    executor.runner.model, executor.runner.tools = model, tools
    settings = api_client.app.state.settings
    settings.llm_provider = "deepseek"
    settings.deepseek_api_key = SecretStr("isolated-controlled-model")
    settings.deepseek3_api_key = SecretStr("isolated-controlled-search")

    def create(message: str, key: str):
        response = api_client.post(
            f"/api/v1/threads/{thread_id}/runs",
            json={"user_message": message},
            headers=headers(api_client, key),
        )
        assert response.status_code == 201, response.text
        run_id = response.json()["data"]["id"]
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            run = api_client.get(f"/api/v1/runs/{run_id}").json()["data"]
            if run["status"] not in {"pending", "running"}:
                assert run["status"] == "completed", run
                return run
            time.sleep(0.02)
        pytest.fail("Controlled run did not finish")

    for message in ["你好", "Hello!", "你能做什么"]:
        key = str(uuid4())
        run = create(message, key)
        assert run["report_id"] is None
        events = api_client.get(f"/api/v1/runs/{run['id']}/events/history").json()["data"]
        assert events[-1]["type"] == "run.completed"
        assert events[-1]["payload"]["intent"] == "greeting"
        assert [e["payload"]["node"] for e in events if e["type"] == "agent.started"] == ["planner"]
        assert not any(
            e["type"] in {"tool.started", "report.updated", "plan.updated"} for e in events
        )
        messages = api_client.get(f"/api/v1/threads/{thread_id}/messages").json()["data"]
        reply = messages[-1]
        assert reply["role"] == "assistant"
        assert reply["content_json"]["run_id"] == run["id"]
        assert "我是竞品分析师 Spyglass" in reply["content_json"]["text"]
        assert reply["content_json"]["report_id"] is None
        assert create(message, key)["id"] == run["id"]
        assert api_client.get(f"/api/v1/threads/{thread_id}/messages").json()["data"] == messages
    assert model.calls == {"planner": 3}
    assert tools.search_count == 0

    # A greeting prefix does not stop a research request or inherit the previous reply.
    research = create("你好，请分析 Alpha 的产品能力和定价", str(uuid4()))
    assert research["report_id"] is not None
    assert tools.search_count == 3
    messages = api_client.get(f"/api/v1/threads/{thread_id}/messages").json()["data"]
    assert messages[-1]["content_json"]["text"] == "研究已完成，可查看报告及证据。"
    assert len(messages) == 8

    # Conversely, a new greeting must not reuse a report from the preceding checkpoint.
    greeting = create("你好", str(uuid4()))
    assert greeting["report_id"] is None
    assert tools.search_count == 3
    api_client.post("/api/v1/auth/logout", headers=headers(api_client))
    register(api_client, "other-greeting@example.com")
    assert api_client.get(f"/api/v1/runs/{greeting['id']}").status_code == 404
    assert api_client.get(f"/api/v1/threads/{thread_id}/messages").status_code == 404
