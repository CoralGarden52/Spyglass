from datetime import date
from types import SimpleNamespace

import pytest

from app.agent.agents.collection import (
    CollectionNodes,
    _domain_key,
    _looks_official,
    mentions_product,
    screen_search_pages,
)
from app.agent.runtime.contracts import CollectionPlan
from app.infrastructure.database.events import ToolCall
from app.infrastructure.providers.chat import ProviderError


@pytest.mark.parametrize(
    "scenario",
    ["general_analysis", "ecommerce", "internet_product", "hardware_iot", "ai_llm", "finance"],
)
def test_query_template_uses_arbitrary_requested_names_for_every_scenario(scenario):
    from uuid import uuid4

    from app.agent.agents.queries import coverage_searches

    names = ["产品甲" + uuid4().hex[:5], "Example " + uuid4().hex[:5]]
    tasks = coverage_searches(names, None, "quick", scenario, date(2026, 10, 21))
    assert len(tasks) == 6
    assert {t.competitor_name for t in tasks} == set(names)
    for name in names:
        own = [t for t in tasks if t.competitor_name == name]
        assert {t.category for t in own} == {"product", "pricing", "review"}
        assert all(name in t.query and len(t.query) <= 128 for t in own)
        assert all("site:" not in t.query for t in own)


def test_search_screening_deduplicates_tracking_urls_and_limits_domain_dominance():
    pages = [
        {
            "url": "https://www.alpha.com/pricing?utm_source=search",
            "title": "Alpha pricing",
            "search_result": {
                "title": "Alpha pricing",
                "url": "https://www.alpha.com/pricing?utm_source=search",
                "summary": "Official plans",
                "rerank_score": 2.5,
                "authority": 4,
            },
        },
        {
            "url": "https://alpha.com/pricing/",
            "title": "Alpha pricing",
            "search_result": {
                "title": "Alpha pricing",
                "url": "https://alpha.com/pricing/",
                "summary": "Duplicate official plans",
                "rerank_score": 2.4,
                "authority": 4,
            },
        },
        {
            "url": "https://help.alpha.com/billing",
            "title": "Alpha billing",
            "search_result": {
                "title": "Alpha billing",
                "url": "https://help.alpha.com/billing",
                "summary": "Official billing details",
                "rerank_score": 2.2,
                "authority": 3,
            },
        },
        {
            "url": "https://review.example.com/alpha",
            "title": "Alpha pricing review",
            "search_result": {
                "title": "Alpha pricing review",
                "url": "https://review.example.com/alpha",
                "summary": "Independent pricing report",
                "rerank_score": 2.1,
                "authority": 3,
            },
        },
    ]

    selected = screen_search_pages(pages, "pricing", "Alpha")

    assert [page["url"] for page in selected if not page["screening_reason"]] == [
        pages[0]["url"],
        pages[2]["url"],
        pages[3]["url"],
    ]
    assert selected[1]["screening_reason"] == "duplicate_url"


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://docs.alpha.co.uk/billing", "alpha.co.uk"),
        ("https://www.alpha.com.cn/pricing", "alpha.com.cn"),
        ("https://alpha.github.io/docs", "alpha.github.io"),
        ("https://beta.github.io/docs", "beta.github.io"),
    ],
)
def test_domain_screening_respects_public_and_private_suffixes(url, expected):
    assert _domain_key(url) == expected


@pytest.mark.parametrize(
    "name,text,expected",
    [
        ("Trae", "Betrayed players discuss a game", False),
        ("Trae", "TRAE: current plans", True),
        ("Claude Code", "Claude-Code documentation", True),
        ("飞书", "飞书收费与计费说明", True),
    ],
)
def test_product_matching_uses_entity_boundaries(name, text, expected):
    assert mentions_product(name, text) is expected


def test_domain_limit_rejects_third_page_without_losing_other_publishers():
    pages = [
        {"url": "https://alpha.com/" + path, "excerpt": path}
        for path in ["pricing", "billing", "terms"]
    ] + [{"url": "https://beta.com/alpha", "excerpt": "Independent Alpha review"}]
    selected = screen_search_pages(pages, "pricing", "Alpha")
    assert [row["screening_reason"] for row in selected] == [None, None, "domain_limit", None]


def test_brand_in_unrelated_subdomain_is_not_an_official_domain():
    assert not _looks_official("https://alpha.unrelated.com/pricing", "Alpha")
    assert not _looks_official("https://notalpha.com/pricing", "Alpha")
    assert _looks_official("https://docs.alpha.com/billing", "Alpha")


class MemoryCollectionStore:
    """No DB or network; tests the production node's search and persistence boundary."""

    def __init__(self, names: list[str], mode: str = "quick"):
        self.plan = {
            "competitor_names": names,
            "scope": "AI coding tools",
            "request": {"mode": mode},
        }
        self.saved = []
        self.attempts = []

    async def rows(self, model):
        if model is ToolCall:
            return self.attempts
        return [SimpleNamespace(payload=self.plan)]

    async def evidence(self):
        return self.saved

    async def collection_pages(self):
        return [
            page
            for page in self.saved
            if page.get("origin") in {"search_summary", "search_snippet", "web_fetch"}
        ]

    async def save_source(self, page, category):
        self.saved.append({"id": str(len(self.saved)), "category": category, **page})


async def test_quick_collection_covers_every_competitor_and_core_category() -> None:
    store = MemoryCollectionStore(["Cursor", "Claude Code", "Windsurf"])
    queries = []

    async def call(*args, **kwargs):
        return {"searches": [{"query": "Cursor official features", "category": "product"}]}

    async def tool(name, arguments, skill, **kwargs):
        queries.append(arguments["query"])
        return [{"url": "https://controlled.example", "excerpt": "controlled summary"}]

    context = SimpleNamespace(
        store=store,
        call=call,
        tool=tool,
        definitions={
            "ai_llm": {
                "id": "ai_llm",
                "kind": "scenario",
                "instructions": "AI coding",
                "manifest": {},
            }
        },
    )
    await CollectionNodes(context).collector({})
    assert len(queries) == 9
    assert {row["category"] for row in store.saved} == {"product", "pricing", "review"}
    for name in ("Cursor", "Claude Code", "Windsurf"):
        assert len([q for q in queries if name.casefold() in q.casefold()]) == 3
    assert all(len(q) <= 128 for q in queries)
    assert any('"Windsurf" AI software' in q for q in queries)


async def test_collector_model_failure_uses_safe_coverage_searches() -> None:
    store = MemoryCollectionStore(["Unknown Brand"])
    queries = []

    async def call(*args, **kwargs):
        raise ProviderError("model_output_truncated")

    async def tool(name, arguments, skill, **kwargs):
        queries.append(arguments["query"])
        return [{"url": "https://controlled.example", "excerpt": "controlled summary"}]

    context = SimpleNamespace(
        store=store,
        call=call,
        tool=tool,
        definitions={
            "general_analysis": {
                "id": "general_analysis",
                "kind": "scenario",
                "instructions": "",
                "manifest": {},
            }
        },
    )
    result = await CollectionNodes(context).collector({})
    assert len(queries) == 3
    assert len(result["evidence_ids"]) == 3
    assert all("site:" not in query for query in queries)


async def test_empty_results_and_provider_errors_consume_one_attempt_per_direction() -> None:
    store = MemoryCollectionStore(["Alpha"])
    queries = []

    async def call(*args, **kwargs):
        return {
            "searches": [
                {"query": "Alpha product", "category": "product"},
                {"query": "Alpha pricing", "category": "pricing"},
                {"query": "Alpha reviews", "category": "review"},
            ]
        }

    async def tool(name, arguments, skill, **kwargs):
        queries.append(arguments["query"])
        if "pricing" in arguments["query"]:
            raise ProviderError("search_http_429")
        return []

    context = SimpleNamespace(
        store=store,
        call=call,
        tool=tool,
        definitions={
            "general_analysis": {
                "id": "general_analysis",
                "kind": "scenario",
                "instructions": "",
                "manifest": {},
            }
        },
    )
    with pytest.raises(ProviderError, match="^collection_unavailable$"):
        await CollectionNodes(context).collector({})
    assert len(queries) == 3
    assert len(set(queries)) == 3


def test_query_coverage_long_identity_keeps_128_character_contract() -> None:
    from app.agent.agents.queries import coverage_searches

    tasks = coverage_searches(
        ["长名称" * 65], CollectionPlan(searches=[]), "quick", "ai_llm", date(2026, 10, 21)
    )
    assert len(tasks) == 3
    assert all(1 <= len(task.query) <= 128 for task in tasks)
    assert any("after:2025-10-21" in task.query for task in tasks)


def test_unverified_site_domain_is_not_used_and_large_plan_is_bounded() -> None:
    from app.agent.agents.queries import coverage_searches

    tasks = coverage_searches(
        ["Unknown"],
        CollectionPlan(
            searches=[{"query": "Unknown site:invented.example pricing", "category": "pricing"}]
        ),
        "quick",
        "general_analysis",
        date(2026, 10, 21),
    )
    assert all("invented.example" not in task.query for task in tasks)
    large = coverage_searches(
        [f"Brand{i}" for i in range(10)], None, "deep", "general_analysis", date(2026, 10, 21)
    )
    assert len(large) == 120


async def test_low_relevance_summaries_do_not_trigger_paid_rewrites() -> None:
    store = MemoryCollectionStore(["Alpha"])
    queries = []

    async def call(*args, **kwargs):
        return {"searches": []}

    async def tool(name, arguments, skill, **kwargs):
        queries.append(arguments["query"])
        return [
            {
                "url": "https://controlled.example",
                "excerpt": "irrelevant sport result",
                "search_result": {
                    "title": "Controlled irrelevant fixture",
                    "url": "https://controlled.example",
                    "rerank_score": 0.4,
                    "summary": "irrelevant sport result",
                },
            }
        ]

    context = SimpleNamespace(
        store=store,
        call=call,
        tool=tool,
        definitions={
            "ai_llm": {"id": "ai_llm", "kind": "scenario", "instructions": "", "manifest": {}}
        },
    )
    await CollectionNodes(context).collector({})
    assert len(queries) == 3
    # Rejected candidates remain available to the store's source/score audit policy.
    assert len(store.saved) == 3


def test_model_review_query_keeps_entity_context_and_bounded_recent_date() -> None:
    from app.agent.agents.queries import coverage_searches

    tasks = coverage_searches(
        ["Windsurf"],
        CollectionPlan(
            searches=[{"query": "Windsurf reviews after:2099-01-01", "category": "review"}]
        ),
        "quick",
        "ai_llm",
        date(2026, 10, 21),
    )
    reviews = [task.query for task in tasks if task.category == "review"]
    assert len(reviews) == 1
    assert "AI software" in reviews[0]
    assert "after:2025-10-21" in reviews[0]
    assert "2099" not in reviews[0]


@pytest.mark.parametrize(
    "mode,expected,limit", [("quick", 6, 1), ("standard", 24, 3), ("deep", 40, 5)]
)
def test_query_variants_share_bounded_product_direction_slots(mode, expected, limit) -> None:
    from collections import Counter

    from app.agent.agents.queries import coverage_searches

    collection = CollectionPlan(
        searches=[
            {"query": f"{name} {category} variant {i}", "category": category}
            for name in ["Alpha", "Beta"]
            for category in ["product", "pricing", "review", "market"]
            for i in range(5)
        ]
    )
    tasks = coverage_searches(
        ["Alpha", "Beta", "alpha"], collection, mode, "general_analysis", date(2026, 11, 26)
    )
    counts = Counter((task.competitor_name.casefold(), task.category) for task in tasks)
    assert len(tasks) == expected
    assert set(counts.values()) == {limit}
    assert (
        len({(task.competitor_name, task.category, task.search_index) for task in tasks})
        == expected
    )
    for name, category in counts:
        queries = [
            task.query.casefold()
            for task in tasks
            if task.competitor_name.casefold() == name and task.category == category
        ]
        assert len(set(queries)) == limit


@pytest.mark.parametrize("outcome", ["empty", "failed", "low_relevance"])
async def test_collector_reentry_reuses_attempts_even_without_usable_results(outcome) -> None:
    store = MemoryCollectionStore(["Alpha"], mode="deep")
    queries = []
    planning_calls = 0

    async def call(*args, **kwargs):
        nonlocal planning_calls
        planning_calls += 1
        return {"searches": []}

    async def tool(name, arguments, skill, *, idempotency_key):
        store.attempts.append(SimpleNamespace(idempotency_key=idempotency_key))
        queries.append(arguments["query"])
        if outcome == "failed":
            raise ProviderError("search_http_429")
        if outcome == "empty":
            return []
        return [{"url": "https://controlled.example", "excerpt": "unverified summary"}]

    context = SimpleNamespace(
        store=store,
        call=call,
        tool=tool,
        definitions={
            "ai_llm": {"id": "ai_llm", "kind": "scenario", "instructions": "", "manifest": {}}
        },
    )
    for state in [{}, {"review_result": {"issues": [{"target": "collector"}]}}]:
        if outcome == "low_relevance":
            await CollectionNodes(context).collector(state)
        else:
            with pytest.raises(ProviderError, match="^collection_unavailable$"):
                await CollectionNodes(context).collector(state)
    assert len(queries) == 20
    assert planning_calls == 1


@pytest.mark.parametrize("mode,limit", [("quick", 1), ("standard", 3), ("deep", 5)])
def test_fallback_subqueries_are_distinct_and_slot_keys_survive_replanning(mode, limit):
    from app.agent.agents.queries import coverage_searches, search_direction_key

    tasks = coverage_searches(["Alpha"], None, mode, "ai_llm", date(2026, 11, 28))
    expected_categories = ["product", "pricing", "review"] + ([] if mode == "quick" else ["market"])
    assert len(tasks) == len(expected_categories) * limit
    assert len({search_direction_key(task) for task in tasks}) == len(tasks)
    assert all(len(task.query) <= 128 for task in tasks)
    assert all("AI software" in task.query for task in tasks)
    for task in tasks:
        rephrased = task.model_copy(update={"query": "new wording", "competitor_name": " ALPHA "})
        assert search_direction_key(task) == search_direction_key(rephrased)
    for category in expected_categories:
        assert len({task.query for task in tasks if task.category == category}) == limit


def test_search_plan_contract_and_total_budget_reject_unbounded_expansion():
    from pydantic import ValidationError

    from app.agent.agents.queries import coverage_searches

    task = {"query": "Alpha product", "category": "product"}
    assert len(CollectionPlan(searches=[task] * 120).searches) == 120
    with pytest.raises(ValidationError):
        CollectionPlan(searches=[task] * 121)
    tasks = coverage_searches(
        [f"Brand{i}" for i in range(100)], None, "deep", "general_analysis", date(2026, 11, 28)
    )
    assert len(tasks) == 120


def test_optional_market_queries_cannot_shift_the_runs_allowed_slot_window():
    from app.agent.agents.queries import coverage_searches, search_direction_key

    names = [f"Brand{i}" for i in range(7)]
    plans = [None] + [
        CollectionPlan(
            searches=[
                {"query": f"{name} market subtopic {index}", "category": "market"}
                for name in subset
                for index in range(3)
            ]
        )
        for subset in [names, names[::2], names[1::2]]
    ]
    keys = set()
    for plan in plans:
        tasks = coverage_searches(names, plan, "deep", "general_analysis", date(2026, 11, 28))
        assert len(tasks) <= 120
        keys.update(search_direction_key(task) for task in tasks)
    assert len(keys) == 120


def test_standard_mode_falls_back_to_default_market_queries_when_plan_is_none():
    from app.agent.agents.queries import coverage_searches

    tasks = coverage_searches(["Alpha"], None, "standard", "general_analysis", date(2026, 11, 28))
    market = [t for t in tasks if t.category == "market"]
    assert len(market) == 3
    assert all("Alpha" in t.query and len(t.query) <= 128 for t in market)


def test_cjk_product_uses_chinese_default_queries():
    from app.agent.agents.queries import coverage_searches

    tasks = coverage_searches(["飞书"], None, "standard", "general_analysis", date(2026, 11, 28))
    by_cat = {t.category: [] for t in tasks}
    for t in tasks:
        by_cat[t.category].append(t.query)
    assert any("官网" in q and "功能" in q for q in by_cat["product"])
    assert any("定价" in q for q in by_cat["pricing"])
    assert any("评价" in q for q in by_cat["review"])
    assert any("市场" in q for q in by_cat["market"])
    assert all(len(t.query) <= 128 for t in tasks)


def test_looks_official_supports_cjk_title_and_site_name():
    from app.agent.agents.collection import _looks_official

    assert _looks_official("https://www.feishu.cn/pricing", "飞书", site_name="飞书官网")
    assert _looks_official("https://example.com/p", "飞书", title="飞书官方定价与收费说明")
    assert not _looks_official("https://blog.example/a", "飞书", title="飞书与竞品对比评测")
