"""Production collection/tools/store with in-memory persistence and controlled HTTP only."""

import asyncio
import json
import socket
from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from app.agent.agents.collection import CollectionNodes
from app.agent.agents.queries import coverage_searches, search_direction_key
from app.agent.runtime.context import NodeContext
from app.agent.runtime.contracts import ModelReply
from app.agent.tools.registry import ToolRegistry
from app.core.config import Settings
from app.domain.search import SearchResultMetadata
from app.infrastructure.database.events import ToolCall
from app.infrastructure.database.knowledge import Evidence, ResearchPlanRecord, Source
from app.infrastructure.providers.chat import ProviderError
from app.infrastructure.research_store import ResearchStore


class MemoryResearchStore(ResearchStore):
    """Exercise save_source/evidence unchanged; replace DB transactions and event storage."""

    def __init__(self):
        self.run_id = uuid4()
        self.context = SimpleNamespace(tenant_id=uuid4())
        self.entities = {}
        self.recorded_events = SimpleNamespace(
            emit=AsyncMock(), start_tool=self.start_tool, finish_tool=self.finish_tool
        )
        self.audit = AsyncMock()

    @property
    def events(self):
        return self.recorded_events

    async def rows(self, entity):
        return list(self.entities.get(entity, {}).values())

    async def put(self, entity, values):
        self.entities.setdefault(entity, {}).setdefault(
            values["id"],
            SimpleNamespace(
                **values,
                tenant_id=self.context.tenant_id,
                run_id=self.run_id,
                created_at=datetime.now(UTC),
            ),
        )
        return values["id"]

    async def start_tool(self, name, args, *, idempotency_key):
        if any(row.idempotency_key == idempotency_key for row in await self.rows(ToolCall)):
            return None
        return await self.put(
            ToolCall,
            {
                "id": uuid4(),
                "tool_name": name,
                "idempotency_key": idempotency_key,
                "status": "running",
            },
        )

    async def finish_tool(self, call_id, name, count, error):
        self.entities[ToolCall][call_id].status = "failed" if error else "completed"


def public_dns(monkeypatch):
    async def resolved(host, port, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolved)


async def collection_context(client, *, mode="quick", store=None):
    if store is None:
        store = MemoryResearchStore()
        await store.put(
            ResearchPlanRecord,
            {
                "id": uuid4(),
                "payload": {"competitor_names": ["Alpha"], "request": {"mode": mode}},
            },
        )
    return NodeContext(
        store,
        SimpleNamespace(
            generate=AsyncMock(return_value=ModelReply(data={"searches": []}, model="fixture"))
        ),
        ToolRegistry(client, Settings(_env_file=None, deepseek3_api_key="controlled-fixture")),
        {
            "general_analysis": {
                "id": "general_analysis",
                "kind": "scenario",
                "instructions": "",
                "allowed_tools": ["deepseek_search", "web_fetch"],
            }
        },
    )


@pytest.mark.parametrize(
    "content,score,fetch_expected,usable",
    [
        ("", 1.5, True, True),
        ("Partial body", 2.4, True, True),
        ("Truncated body " * 30 + "...", 2.4, True, True),
        ("Complete body. " * 120, 2.4, False, True),
        ("", 1.49, False, False),
        ("", None, False, False),
    ],
)
async def test_collection_fetches_only_high_relevance_incomplete_hits(
    monkeypatch, content, score, fetch_expected, usable
):
    public_dns(monkeypatch)
    requests = []
    body = "Fetched fixture body. " * 1000

    async def handler(request):
        requests.append(request)
        if request.method == "POST":
            args = json.loads(request.content)
            assert args["count"] == 3 and args["need_content"] is True
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Alpha controlled fixture",
                            "url": "https://controlled.example/source",
                            "summary": "Search summary",
                            "content": content,
                            "rerank_score": score,
                            "authority": 4,
                        }
                    ]
                },
            )
        text = "User-agent: *\nAllow: /" if request.url.path == "/robots.txt" else body
        return httpx.Response(200, text=text, headers={"content-type": "text/plain"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        context = await collection_context(client)
        if usable:
            await CollectionNodes(context).collector({})
        else:
            with pytest.raises(ProviderError, match="^collection_unavailable$"):
                await CollectionNodes(context).collector({})
        # Recreate the context to prove reservations and saved bodies survive node reentry.
        resumed = await collection_context(client, store=context.store)
        if usable:
            await CollectionNodes(resumed).collector({})
        else:
            with pytest.raises(ProviderError, match="^collection_unavailable$"):
                await CollectionNodes(resumed).collector({})

    assert sum(request.method == "POST" for request in requests) == 3
    assert sum(request.url.path == "/source" for request in requests) == int(fetch_expected)
    assert sum(request.url.path == "/robots.txt" for request in requests) == int(fetch_expected)
    evidence = await context.store.evidence()
    assert all(row["search_scores"]["rerank_score"] == score for row in evidence)
    assert {row["category"] for row in evidence} == (
        {"product", "pricing", "review"} if usable else set()
    )
    fetched = [row for row in evidence if row["origin"] == "web_fetch"]
    assert len(fetched) == (3 if fetch_expected else 0)
    assert all(row["excerpt"] == body[:14000] for row in fetched)
    assert all(row["url"] == "https://controlled.example/source" for row in fetched)
    if content and usable:
        assert {row["excerpt"] for row in evidence if row["origin"] == "search_content"} == {
            content.strip()
        }
    if not usable:
        assert all(row.validity_status == "rejected" for row in await context.store.rows(Evidence))
    assert resumed.model.generate.await_count == 0


@pytest.mark.parametrize("failure", ["robots", "unsafe", "http", "empty"])
async def test_safe_fetch_failure_preserves_summaries_without_retry(monkeypatch, failure):
    public_dns(monkeypatch)
    requests = []

    async def handler(request):
        requests.append(request)
        if request.url.path == "/robots.txt":
            policy = "Disallow: /" if failure == "robots" else "Allow: /"
            return httpx.Response(
                200, text="User-agent: *\n" + policy, headers={"content-type": "text/plain"}
            )
        return httpx.Response(
            500 if failure == "http" else 200,
            text="",
            headers={"content-type": "text/plain"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        context = await collection_context(client)
        tasks = coverage_searches(["Alpha"], None, "quick", "general_analysis", date(2026, 11, 28))
        for task in tasks:
            await context.store.start_tool(
                "deepseek_search", {}, idempotency_key=search_direction_key(task)
            )
        url = (
            "http://127.0.0.1/private"
            if failure == "unsafe"
            else "https://controlled.example/private"
        )
        native = SearchResultMetadata(
            title="Fixture", url=url, summary="Saved summary", rerank_score=2.4
        )
        await context.store.save_source(
            {
                "url": url,
                "excerpt": native.summary,
                "origin": "search_summary",
                "search_result": native.model_dump(mode="json"),
            },
            "product",
        )
        for _ in range(2):
            await CollectionNodes(await collection_context(client, store=context.store)).collector(
                {}
            )
    assert {row["origin"] for row in await context.store.evidence()} == {"search_summary"}
    calls = await context.store.rows(ToolCall)
    assert sum(call.tool_name == "web_fetch" for call in calls) == 1
    if failure in {"robots", "unsafe"}:
        assert all(request.url.path != "/private" for request in requests)


async def test_saved_search_can_finish_fetch_on_resume_and_origins_remain_distinct(monkeypatch):
    public_dns(monkeypatch)
    summary = "Identical search and fetched text"
    requests = []

    async def handler(request):
        requests.append(request)
        text = "User-agent: *\nAllow: /" if request.url.path == "/robots.txt" else summary
        return httpx.Response(200, text=text, headers={"content-type": "text/plain"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        context = await collection_context(client)
        for task in coverage_searches(
            ["Alpha"], None, "quick", "general_analysis", date(2026, 11, 28)
        ):
            await context.store.start_tool(
                "deepseek_search", {}, idempotency_key=search_direction_key(task)
            )
        native = SearchResultMetadata(
            title="Fixture",
            url="https://controlled.example/page",
            summary=summary,
            rerank_score=2.4,
        )
        await context.store.save_source(
            {
                "url": native.url,
                "title": native.title,
                "excerpt": summary,
                "origin": "search_summary",
                "search_result": native.model_dump(mode="json"),
            },
            "product",
        )
        await CollectionNodes(context).collector({})
        await CollectionNodes(await collection_context(client, store=context.store)).collector({})
    evidence = await context.store.evidence()
    assert len(evidence) == 2
    assert {row["origin"] for row in evidence} == {"search_summary", "web_fetch"}
    assert len(await context.store.rows(Source)) == 2
    assert len(requests) == 2
    assert context.model.generate.await_count == 0


@pytest.mark.parametrize("prior_count", [114, 116, 120])
async def test_collector_reserves_gap_budget_across_replanning(prior_count):
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"results": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        context = await collection_context(client, mode="deep")
        for index in range(prior_count):
            await context.store.start_tool(
                "deepseek_search", {}, idempotency_key="search-direction:prior-" + str(index)
            )
        with pytest.raises(ProviderError, match="^collection_unavailable$"):
            await CollectionNodes(context).collector({})
        resumed = await collection_context(client, store=context.store)
        with pytest.raises(ProviderError, match="^collection_unavailable$"):
            await CollectionNodes(resumed).collector({})
    assert len(requests) == max(0, 115 - prior_count)
    assert len(await context.store.rows(ToolCall)) == max(prior_count, 115)
    assert resumed.model.generate.await_count == 0


async def test_interrupted_first_fetch_keeps_other_search_hits_for_resume(monkeypatch):
    public_dns(monkeypatch)
    requests = []

    async def handler(request):
        requests.append(request)
        if request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Alpha interrupted fixture",
                            "url": f"https://controlled.example/{name}",
                            "summary": f"Saved {name} summary",
                            "rerank_score": 2.4,
                        }
                        for name in ["first", "second"]
                    ]
                },
            )
        if request.url.path == "/first":
            raise asyncio.CancelledError
        text = "User-agent: *\nAllow: /" if request.url.path == "/robots.txt" else "Resumed body"
        return httpx.Response(200, text=text, headers={"content-type": "text/plain"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        context = await collection_context(client)
        for task in coverage_searches(
            ["Alpha"], None, "quick", "general_analysis", date(2026, 11, 28)
        ):
            if task.category != "product":
                await context.store.start_tool(
                    "deepseek_search", {}, idempotency_key=search_direction_key(task)
                )
        with pytest.raises(asyncio.CancelledError):
            await CollectionNodes(context).collector({})
        assert len(await context.store.evidence()) == 2
        resumed = await collection_context(client, store=context.store)
        await CollectionNodes(resumed).collector({})
    assert sum(request.method == "POST" for request in requests) == 1
    assert sum(request.url.path == "/first" for request in requests) == 1
    assert sum(request.url.path == "/second" for request in requests) == 1
    evidence = await context.store.evidence()
    assert len(evidence) == 3
    assert evidence[0]["origin"] == "web_fetch" and evidence[0]["excerpt"] == "Resumed body"
    assert resumed.model.generate.await_count == 0


@pytest.mark.parametrize("origin", ["search_summary", "search_content", "web_fetch"])
async def test_empty_native_summary_remains_rejected_for_every_origin(origin):
    store = MemoryResearchStore()
    native = SearchResultMetadata(
        title="Fixture", url="https://controlled.example/page", summary="", rerank_score=2.4
    )
    await store.save_source(
        {
            "url": native.url,
            "excerpt": "Fetched text cannot manufacture a missing search summary",
            "origin": origin,
            "fetch_url": native.url,
            "search_result": native.model_dump(mode="json"),
        },
        "product",
    )
    assert await store.evidence() == []
    row = (await store.rows(Evidence))[0]
    assert row.validity_status == "rejected"
    assert row.locator_json["rejection_reason"] == "missing_summary"


async def test_official_price_pages_are_fetched_even_when_search_content_looks_complete(
    monkeypatch,
):
    public_dns(monkeypatch)
    requests = []
    complete_content = "Official Alpha plans: $20 per seat monthly. " * 40

    async def handler(request):
        requests.append(request)
        if request.method == "POST":
            query = json.loads(request.content)["query"]
            pricing = "pricing" in query
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Alpha Pricing" if pricing else "Alpha Product",
                            "url": "https://alpha.com/pricing"
                            if pricing
                            else "https://docs.example.com/product",
                            "summary": "Official Alpha pricing details"
                            if pricing
                            else "Alpha product details",
                            "content": complete_content,
                            "rerank_score": 2.4,
                            "authority": 4,
                        }
                    ]
                },
            )
        text = (
            "User-agent: *\nAllow: /"
            if request.url.path == "/robots.txt"
            else "Fetched official price details. " * 100
        )
        return httpx.Response(200, text=text, headers={"content-type": "text/plain"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        context = await collection_context(client)
        await CollectionNodes(context).collector({})
        evidence = await context.store.evidence()
    assert sum(request.url.path == "/pricing" for request in requests) == 1
    assert sum(request.url.path == "/robots.txt" for request in requests) == 1
    assert any(row["origin"] == "web_fetch" and row["category"] == "pricing" for row in evidence)


async def test_high_scored_unrelated_page_is_audited_but_not_analyzed_or_fetched(monkeypatch):
    public_dns(monkeypatch)
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Football championship",
                        "url": "https://sports.example/game",
                        "summary": "Football match results",
                        "rerank_score": 2.8,
                        "authority": 4,
                    },
                    {
                        "title": "Alpha pricing and capabilities",
                        "url": "https://docs.example/alpha",
                        "summary": "Alpha uses per-seat billing",
                        "content": "Alpha facts. " * 120,
                        "rerank_score": 2.4,
                        "authority": 3,
                    },
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        context = await collection_context(client)
        await CollectionNodes(context).collector({})
        await CollectionNodes(context).collector({})
    rejected = [
        row for row in await context.store.rows(Evidence) if row.validity_status == "rejected"
    ]
    assert len(rejected) == 3
    assert all(row.locator_json["rejection_reason"] == "product_not_mentioned" for row in rejected)
    assert all("Alpha" in row["excerpt"] for row in await context.store.evidence())
    assert all(request.method == "POST" for request in requests)
    assert len(requests) == 3


async def test_fetch_follows_robots_redirect_and_decodes_gb18030(monkeypatch):
    from app.agent.tools.fetch import SafeFetcher

    public_dns(monkeypatch)
    html_text = (
        "<html><meta charset='gbk'><body><main>"
        "中文定价页测试：专业版 199 元/月。</main></body></html>"
    )
    html_bytes = html_text.encode("gb18030")

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.headers.get("host", request.url.host)
        if request.url.path == "/robots.txt" and host == "example.com":
            return httpx.Response(302, headers={"location": "https://www.example.com/robots.txt"})
        if request.url.path == "/robots.txt" and host == "www.example.com":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        if request.url.path == "/pricing":
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                content=html_bytes,
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        page = await SafeFetcher(client).fetch("https://example.com/pricing")

    assert "中文定价页测试：专业版 199 元/月" in page["text"]
