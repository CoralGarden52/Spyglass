"""Synthetic providers prove isolated, one-search-per-product enrichment."""

import asyncio
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.agent.runtime.contracts import ModelInput, ModelReply
from app.application.competitor_autofill import CompetitorAutofill
from app.infrastructure.database.workspace import CompetitorRecord
from app.infrastructure.providers.chat import ProviderError
from tests.integration.test_competitor_autofill import create, read
from tests.integration.test_skills import headers, register
from tests.overview_fixtures import OverviewModel
from tests.runtime_fixtures import ControlledTools

pytestmark = pytest.mark.integration


class InsightsModel(OverviewModel):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.defect = None

    async def generate(self, call: ModelInput) -> ModelReply:
        if not call.prompt_version.startswith("competitor-insights-"):
            return await super().generate(call)
        self.calls.append(call)
        name = call.context["product"]
        if self.defect == "provider":
            raise ProviderError("synthetic_failure")
        if "query" in call.prompt_version:
            data = {"query": f"{name} 产品特色 适用场景 局限 用户反馈"}
            if self.defect == "query":
                data["query"] = "Other product only"
        else:
            ref = call.context["sources"][0]["id"]
            data = {
                "competitor_name": "Other" if self.defect == "product" else name,
                "strengths": [
                    {
                        "statement": f"{name} synthetic strength for its target workflow.",
                        "evidence_ids": [str(uuid4()) if self.defect == "citation" else ref],
                    }
                ],
                "risks": [
                    {
                        "statement": f"{name} synthetic deployment constraint for large teams.",
                        "evidence_ids": [ref],
                    }
                ],
                "gaps": [],
            }
            if self.defect == "missing_risk":
                data["risks"] = []
                data["gaps"] = [f"{name} 缺少可核实的风险资料"]
            if self.defect == "schema":
                data["strengths"] *= 4
        return ModelReply(data=data, model="synthetic-product-insights", usage=None)


class InsightsTools(ControlledTools):
    def __init__(self):
        super().__init__()
        self.queries = []
        self.empty = False

    async def execute(self, name, arguments, allowed, evidence=None, *, tenant_id=None):
        assert name == "deepseek_search" and allowed == ["deepseek_search"]
        assert arguments["count"] == 5 and arguments["need_content"]
        self.search_count += 1
        self.queries.append(arguments["query"])
        if self.empty:
            return []
        product = arguments["query"].split(" 产品")[0]
        return [
            {
                "title": f"Synthetic {product} product documentation",
                "url": f"https://example.com/product/{product}",
                "excerpt": f"Synthetic source: {product} supports workflows; deployment needs IT.",
            }
        ]


def worker(client):
    model, tools = InsightsModel(), InsightsTools()
    return CompetitorAutofill(client.app.state.resources, model, tools), model, tools


def test_each_product_gets_its_own_findings_one_search_and_persistent_sources(api_client):
    register(api_client)
    products = [
        create(api_client, name=name, company="Human company") for name in ["Alpha", "Beta"]
    ]
    autofill, model, tools = worker(api_client)
    for item in products:
        assert api_client.portal.call(autofill.process_insights_one)
        saved = read(api_client, item)
        overview = saved["overview"]
        assert saved["company"] == "Human company"
        assert overview["insights_status"] == "completed"
        assert overview["insights"]["competitor_name"] == item["name"]
        assert item["name"] in overview["insights_query"]
        assert overview["insights_searched_at"]
        valid = {source["id"] for source in overview["sources"]}
        for finding in [*overview["insights"]["strengths"], *overview["insights"]["risks"]]:
            assert item["name"] in finding["statement"]
            assert set(finding["evidence_ids"]) <= valid
        for _ in range(2):
            assert read(api_client, item)["overview"] == overview
    assert not api_client.portal.call(autofill.process_insights_one)
    restarted = CompetitorAutofill(api_client.app.state.resources, model, tools)
    assert not api_client.portal.call(restarted.process_insights_one)
    assert tools.search_count == 2 and len(model.calls) == 4
    assert "Alpha" in tools.queries[0] and "Beta" in tools.queries[1]


@pytest.mark.parametrize(
    "defect,searches",
    [("query", 0), ("product", 1), ("citation", 1), ("provider", 0), ("schema", 1)],
)
def test_invalid_output_fails_once_without_publishing_another_products_findings(
    api_client, defect, searches
):
    register(api_client)
    item = create(api_client)
    autofill, model, tools = worker(api_client)
    model.defect = defect
    assert api_client.portal.call(autofill.process_insights_one)
    saved = read(api_client, item)["overview"]
    assert saved["insights_status"] == "failed" and saved["insights"] is None
    assert not api_client.portal.call(autofill.process_insights_one)
    assert tools.search_count == searches


def test_empty_search_is_not_repeated_and_does_not_invent_findings(api_client):
    register(api_client)
    item = create(api_client)
    autofill, model, tools = worker(api_client)
    tools.empty = True
    assert api_client.portal.call(autofill.process_insights_one)
    saved = read(api_client, item)["overview"]
    assert saved["insights_status"] == "failed" and saved["insights"] is None
    assert saved["insights_searched_at"] and saved["insights_query"]
    assert not api_client.portal.call(autofill.process_insights_one)
    assert tools.search_count == len(model.calls) == 1


def test_unsupported_risks_stay_empty_with_a_specific_gap(api_client):
    register(api_client)
    item = create(api_client)
    autofill, model, tools = worker(api_client)
    model.defect = "missing_risk"
    assert api_client.portal.call(autofill.process_insights_one)
    overview = read(api_client, item)["overview"]
    assert overview["insights_status"] == "completed"
    assert overview["insights"]["strengths"] and not overview["insights"]["risks"]
    assert overview["insights"]["gaps"] == ["Alpha 缺少可核实的风险资料"]
    assert tools.search_count == 1


def test_multiple_workers_do_not_claim_the_same_product(api_client):
    register(api_client)
    item = create(api_client)
    autofill, model, tools = worker(api_client)
    other = CompetitorAutofill(api_client.app.state.resources, model, tools)

    async def process():
        return await asyncio.gather(autofill.process_insights_one(), other.process_insights_one())

    assert sorted(api_client.portal.call(process)) == [False, True]
    assert tools.search_count == 1
    assert read(api_client, item)["overview"]["insights_status"] == "completed"


def test_sources_remain_tenant_scoped_and_concurrent_human_edits_survive(api_client):
    register(api_client)
    first = create(api_client)
    autofill, model, tools = worker(api_client)
    generate = model.generate
    edited = False

    async def edit_then_generate(call):
        nonlocal edited
        if "synthesis" in call.prompt_version and not edited:
            async with api_client.app.state.resources.sessions() as db:
                record = await db.scalar(
                    select(CompetitorRecord).where(CompetitorRecord.id == UUID(first["id"]))
                )
                assert record is not None
                record.company = "Concurrent human edit"
                await db.commit()
                edited = True
        return await generate(call)

    model.generate = edit_then_generate
    assert api_client.portal.call(autofill.process_insights_one)
    saved = read(api_client, first)
    assert saved["company"] == "Concurrent human edit"
    first_source = saved["overview"]["sources"][0]["id"]
    api_client.post("/api/v1/auth/logout", headers=headers(api_client))
    register(api_client, "insights-other@example.com")
    second = create(api_client)
    assert api_client.portal.call(autofill.process_insights_one)
    assert api_client.get(f"/api/v1/competitors/{first['id']}").status_code == 404
    own_sources = read(api_client, second)["overview"]["sources"]
    assert own_sources and tools.search_count == 2
    assert own_sources[0]["id"] != first_source
