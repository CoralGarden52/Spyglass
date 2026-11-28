"""Scope recommendations and confirmed execution on an isolated database."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.agent.runtime.contracts import ModelInput, ModelReply
from app.agent.runtime.executor import ResearchRunner
from app.application.auth import AuthService
from app.application.run_preparation import RunPreparation, RunRequest
from app.domain.research_brief import ResearchBrief
from app.infrastructure.database.knowledge import ResearchPlanRecord
from app.infrastructure.providers.chat import ProviderError
from app.infrastructure.research_store import ResearchStore
from tests.integration.test_skill_snapshots import thread
from tests.integration.test_skills import headers, register
from tests.runtime_fixtures import ControlledModel, ControlledTools

pytestmark = pytest.mark.integration


def test_intake_is_private_idempotent_and_does_not_start_collection(api_client: TestClient):
    payload = {"user_message": "分析 Trae 产品的竞品"}
    assert api_client.post("/api/v1/research/intake", json=payload).status_code == 401
    register(api_client)

    class NarrowedIntakeModel(ControlledModel):
        async def generate(self, call: ModelInput) -> ModelReply:
            result = await super().generate(call)
            result.data.update(
                perspective="产品经理",
                market="中国大陆",
                target_user="开发者",
                freshness="优先最新（近一月）",
                extra="模型自动生成的研究说明，不应预填给用户",
            )
            return result

    model, tools = NarrowedIntakeModel(), ControlledTools()
    api_client.app.state.executor.runner.model = model
    api_client.app.state.executor.runner.tools = tools
    key = str(uuid4())
    result = api_client.post(
        "/api/v1/research/intake", json=payload, headers=headers(api_client, key)
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["data"]["competitor_names"] == [
        "Trae",
        "Cursor",
        "Windsurf",
        "Claude Code",
        "GitHub Copilot",
        "Zed",
    ]
    assert body["data"]["domain"] == "AI 代码编辑器"
    assert body["data"]["scope_type"] == "product"
    assert body["data"]["perspective"] == "通用／综合"
    assert body["data"]["market"] == body["data"]["target_user"] == "不限"
    assert body["data"]["freshness"] == "不限时间"
    assert len(body["options"]["dimensions"]) == 10
    assert body["data"]["dimensions"] == body["options"]["dimensions"]
    assert body["data"]["extra"] == ""
    assert len(body["options"]["perspectives"]) == 6
    assert api_client.get("/api/v1/research").json()["data"] == []
    retry = api_client.post(
        "/api/v1/research/intake", json=payload, headers=headers(api_client, key)
    )
    assert retry.json() == body
    assert model.calls == {"planner": 1} and tools.search_count == 0
    assert (
        api_client.post(
            "/api/v1/research/intake",
            json={"user_message": "其他需求"},
            headers=headers(api_client, key),
        ).status_code
        == 409
    )
    api_client.post("/api/v1/auth/logout", headers=headers(api_client))
    register(api_client, "other-intake@example.com")
    assert (
        api_client.post(
            "/api/v1/research/intake",
            json=payload,
            headers=headers(api_client, key),
        ).status_code
        == 200
    )
    assert model.calls == {"planner": 2}


@pytest.mark.parametrize("failure", ["provider", "invalid_scope"])
def test_intake_errors_are_explicit_and_create_no_run(api_client: TestClient, failure: str):
    register(api_client)

    class InvalidModel:
        async def generate(self, call: ModelInput) -> ModelReply:
            if failure == "provider":
                raise ProviderError("model_timeout")
            return ModelReply(data={"competitor_names": ["Trae"]}, model="controlled")

    api_client.app.state.executor.runner.model = InvalidModel()
    result = api_client.post(
        "/api/v1/research/intake",
        json={"user_message": "分析 Trae 的竞品"},
        headers=headers(api_client),
    )
    assert result.status_code == (503 if failure == "provider" else 502)
    assert api_client.get("/api/v1/research").json()["data"] == []


@pytest.mark.parametrize("scope_type", ["product", "domain"])
def test_confirmed_edits_drive_every_product_search_and_downstream_role(
    api_client: TestClient, scope_type: str
):
    register(api_client)
    thread_id = thread(api_client)
    token = api_client.cookies["sg_session"]
    selected = ResearchBrief(
        scope_type=scope_type,
        subject="Alpha" if scope_type == "product" else "手机硬件",
        domain="开发者工具",
        scope_accuracy="不准确，已纠正",
        competitor_names=["Alpha", "Beta"],
        dimensions=["技术架构", "定价策略"],
        perspective="销售",
        market="北美",
        target_user="开发者",
        freshness="优先最新（近一月）",
        extra="关注中小开发团队的迁移与销售话术",
    )

    class RecordingModel(ControlledModel):
        def __init__(self):
            super().__init__()
            self.observed: list[ModelInput] = []

        async def generate(self, call: ModelInput) -> ModelReply:
            self.observed.append(call)
            return await super().generate(call)

    async def exercise():
        async with api_client.app.state.resources.sessions() as db:
            context = await AuthService(db, api_client.app.state.settings).resolve(token)
            prepared = await RunPreparation(db, context, api_client.app.state.skills).prepare(
                thread_id,
                RunRequest(user_message="分析 Alpha 的竞品", research_brief=selected),
                str(uuid4()),
            )
        model, tools = RecordingModel(), ControlledTools()
        runner = ResearchRunner(
            api_client.app.state.resources, api_client.app.state.settings, model, tools
        )
        state = await runner.execute(context, prepared.run_id)
        assert state["status"] == "completed"
        assert not any(call.role == "planner" for call in model.observed)
        for call in model.observed:
            assert call.context["research_brief"] == selected.model_dump(mode="json")
        store = ResearchStore(api_client.app.state.resources.sessions, context, prepared.run_id)
        plan = (await store.rows(ResearchPlanRecord))[0].payload
        assert plan["competitor_names"] == ["Alpha", "Beta"]
        if scope_type == "domain":
            assert selected.subject not in plan["competitor_names"]
            assert plan["scope"].startswith("研究主题：")
        history = await store.events.history(0)
        queries = [
            event.payload["arguments"]["query"]
            for event in history
            if event.type == "tool.started" and event.payload["name"] == "deepseek_search"
        ]
        assert len(queries) == 6
        assert all("北美" in query and "开发者" in query for query in queries)
        assert sum("Beta" in query for query in queries) == 3
        assert not any('"手机硬件"' in query for query in queries)
        return prepared.run_id

    run_id = api_client.portal.call(exercise)
    assert api_client.get(f"/api/v1/runs/{run_id}").json()["data"][
        "research_brief"
    ] == selected.model_dump(mode="json")


def test_domain_intake_recommends_products_without_creating_a_focal_product(api_client: TestClient):
    register(api_client)
    model, tools = ControlledModel(), ControlledTools()
    api_client.app.state.executor.runner.model = model
    api_client.app.state.executor.runner.tools = tools
    response = api_client.post(
        "/api/v1/research/intake",
        json={"user_message": "给出手机硬件领域的产品分析"},
        headers=headers(api_client),
    )
    assert response.status_code == 200, response.text
    draft = response.json()["data"]
    assert draft["scope_type"] == "domain"
    assert draft["subject"] == "手机硬件领域的产品分析"
    assert len(draft["competitor_names"]) == 6
    assert draft["subject"] not in draft["competitor_names"]
    assert "手机硬件" not in draft["competitor_names"]
    assert tools.search_count == 0
    assert api_client.get("/api/v1/research").json()["data"] == []
