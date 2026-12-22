import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.agent.runtime.context import NodeContext
from app.agent.runtime.contracts import EVIDENCE_TOKEN_BUDGETS, ModelReply
from app.agent.runtime.evidence_context import (
    REVIEW_EVIDENCE_TOKENS,
    evidence_context,
    review_reference_queries,
)


def evidence(key, name="Alpha", category="product", excerpt="Exact quote", **values):
    return {
        "id": key,
        "source_id": f"source-{key}",
        "category": category,
        "excerpt": excerpt,
        "url": f"https://example.com/{key}",
        "locator": {"competitor_name": name, "query": "fixture query"},
        "search_scores": {},
        "origin": "search_summary",
        **values,
    }


def estimated_tokens(rows):
    return (len(json.dumps(rows, ensure_ascii=False, default=str).encode("utf-8")) + 2) // 3


def test_covers_every_competitor_category_and_selects_each_groups_best_evidence():
    rows = [
        evidence(f"{name}-{category}-{i}", name, category, excerpt=text)
        for name in ["Alpha", "Beta", "Gamma"]
        for category in ["product", "pricing", "review", "market"]
        for i, text in enumerate(["Unrelated workflow", "Enterprise pricing limits"])
    ]
    result = evidence_context(rows, "analyst", "enterprise pricing limits")
    leaders = result[:12]
    assert {(r["locator"]["competitor_name"], r["category"]) for r in leaders} == {
        (name, category)
        for name in ["Alpha", "Beta", "Gamma"]
        for category in ["product", "pricing", "review", "market"]
    }
    assert all(r["id"].endswith("-1") for r in leaders)


@pytest.mark.parametrize("query", ["enterprise pricing", "企业定价"])
def test_relevance_selects_late_evidence_and_fills_remaining_budget_by_score(query):
    rows = [evidence(f"noise-{i}", excerpt="Unrelated workflow " * 100) for i in range(40)]
    rows.extend(evidence(f"relevant-{i}", excerpt=(query + " ") * 100) for i in range(3))
    result = evidence_context(rows, "analyst", query, budget=1800)
    assert [r["id"] for r in result[:3]] == [f"relevant-{i}" for i in range(3)]
    assert len(result) < len(rows)
    assert estimated_tokens(result) <= 1800


@pytest.mark.parametrize(
    "better,worse",
    [
        ({"source_confidence": 0.9}, {"source_confidence": 0.1}),
        ({"rerank_score": 3, "authority": 4}, {"rerank_score": 1.5, "authority": 0}),
        ({"rerank_score": 3}, {"rerank_score": 1.5}),
        ({"authority": 4}, {"authority": -1}),
        ({"date": "2026-11-28T00:00:00Z"}, {"date": "2024-01-01T00:00:00Z"}),
        ({"date": "2026-11-28T00:00:00Z"}, {"date": None}),
    ],
)
def test_native_quality_and_publication_date_contribute_to_ranking(better, worse):
    rows = [evidence("a-worse", search_scores=worse), evidence("z-better", search_scores=better)]
    assert evidence_context(rows, "writer")[0]["id"] == "z-better"


@pytest.mark.parametrize("origin", ["web_fetch", "search_content"])
def test_full_content_is_preferred_to_search_summary(origin):
    rows = [evidence("a-summary"), evidence("z-content", origin=origin)]
    assert evidence_context(rows, "analyst")[0]["id"] == "z-content"


def test_ties_and_timezone_dates_are_deterministic_without_using_collection_time():
    rows = [
        evidence("b", search_scores={"date": "2026-11-28T08:00:00+08:00"}),
        evidence("a", search_scores={"date": "2026-11-28T00:00:00Z"}),
        evidence("unknown", collected_at="2099-01-01T00:00:00Z"),
    ]
    first = evidence_context(rows, "analyst")
    assert [r["id"] for r in first] == ["a", "b", "unknown"]
    assert evidence_context(list(reversed(rows)), "analyst") == first


@pytest.mark.parametrize("role", ["analyst", "normalizer"])
def test_compression_extracts_relevant_tail_and_preserves_original_spans_and_fields(role):
    text = "Unrelated introduction. " * 160 + "\nEnterprise pricing limits: USD 25 per seat. " * 25
    rows = [evidence("tail", excerpt=text, search_scores={"source_confidence": 0.9})]
    original = deepcopy(rows)
    selected = evidence_context(rows, role, "enterprise pricing limits")[0]
    assert len(selected["excerpt"]) <= 2000
    assert "USD 25 per seat" in selected["excerpt"]
    assert selected["excerpt"] != text[:2000]
    assert selected["context_excerpt_compressed"] is True
    assert "context_excerpt_truncated" not in selected
    spans = selected["context_excerpt_spans"]
    assert spans == sorted(spans, key=lambda span: span["start"])
    assert selected["excerpt"] == "\n\n".join(text[s["start"] : s["end"]] for s in spans)
    assert rows == original
    for key in original[0].keys() - {"excerpt"}:
        assert selected[key] == original[0][key]


@pytest.mark.parametrize("role", list(EVIDENCE_TOKEN_BUDGETS))
def test_serialized_evidence_fits_each_role_budget_including_metadata(role):
    rows = [
        evidence(
            str(i),
            excerpt=("企业定价、功能与用户评价。" if i % 2 else "Enterprise pricing. ") * 350,
        )
        for i in range(60)
    ]
    result = evidence_context(rows, role, "企业定价 enterprise pricing")
    assert result
    expected = REVIEW_EVIDENCE_TOKENS if role == "reviewer" else EVIDENCE_TOKEN_BUDGETS[role]
    assert estimated_tokens(result) <= expected


def test_coverage_survives_tight_budget_with_long_multilingual_excerpts():
    rows = [
        evidence(f"{name}-{category}", name, category, excerpt="企业定价方案。" * 600)
        for name in ["Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta"]
        for category in ["product", "pricing", "review", "market"]
    ]
    result = evidence_context(rows, "analyst", "企业定价", budget=4000)
    assert {r["id"] for r in result} == {r["id"] for r in rows}
    assert all(r["excerpt"] for r in result)
    assert estimated_tokens(result) <= 4000


def test_six_product_coverage_does_not_spend_context_on_duplicate_trace_metadata():
    rows = []
    for name in ["Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta"]:
        for category in ["product", "pricing", "review", "market"]:
            row = evidence(
                f"{name}-{category}",
                name,
                category,
                excerpt="企业套餐支持角色管理与审计日志。" * 150,
            )
            row["url"] += "/" + "public-document-" * 16
            row["locator"].update(
                url=row["url"],
                kind=row["origin"],
                search_query=f"{name} 产品功能与套餐权益 用户评价与适用场景 " * 5,
                fetch_url=row["url"],
                published_at="2026-11-29T00:00:00Z",
                rejection_reason=None,
            )
            rows.append(row)
    original = deepcopy(rows)

    result = evidence_context(rows, "analyst", "企业套餐与审计日志")

    assert {row["id"] for row in result} == {row["id"] for row in rows}
    assert estimated_tokens(result) <= EVIDENCE_TOKEN_BUDGETS["analyst"]
    assert all(row["excerpt"] for row in result)
    for selected in result:
        source = next(row for row in original if row["id"] == selected["id"])
        assert selected["url"] == source["url"]
        assert selected["source_id"] == source["source_id"]
        assert selected["locator"]["competitor_name"] == source["locator"]["competitor_name"]
        assert selected["locator"]["published_at"] == source["locator"]["published_at"]
        assert not {"url", "kind", "search_query", "fetch_url", "rejection_reason"} & set(
            selected["locator"]
        )
    assert rows == original


def test_budget_controls_selection_without_a_fixed_row_count():
    rows = [evidence(str(i)) for i in range(100)]
    small = evidence_context(rows, "writer", budget=1000)
    large = evidence_context(rows, "writer", budget=8000)
    assert len(small) < len(large)
    assert len(large) > 32
    assert estimated_tokens(small) <= 1000
    assert estimated_tokens(large) <= 8000


def test_relevant_extra_is_selected_before_expanding_an_unrelated_group_leader():
    rows = [
        evidence("a", excerpt="pricing " * 120),
        evidence("b", excerpt="pricing " * 120),
        evidence("other", "Beta", excerpt="Unrelated introduction. " * 200),
    ]
    result = evidence_context(rows, "analyst", "pricing", budget=1200)
    assert {row["id"] for row in result} == {"a", "b", "other"}
    assert estimated_tokens(result) <= 1200


def test_default_budget_tracks_role_allocation(monkeypatch):
    monkeypatch.setitem(EVIDENCE_TOKEN_BUDGETS, "analyst", 600)
    result = evidence_context([evidence(str(i)) for i in range(30)], "analyst")
    assert result and estimated_tokens(result) <= 600


def test_coverage_compresses_below_initial_reservation_when_budget_is_tight():
    rows = [
        evidence("a", "Alpha", excerpt="企业定价方案。" * 500),
        evidence("b", "Beta", excerpt="企业定价方案。" * 500),
    ]
    result = evidence_context(rows, "analyst", "企业定价", budget=360)
    assert {row["id"] for row in result} == {"a", "b"}
    assert all(row["excerpt"] for row in result)
    assert estimated_tokens(result) <= 360


def test_invalid_or_missing_dates_do_not_override_native_quality_or_change_original_scores():
    rows = [
        evidence("bad-date", search_scores={"date": "invalid", "source_confidence": None}),
        evidence("undated", search_scores={"date": None, "source_confidence": None}),
        evidence("known", search_scores={"date": "2026-11-28T00:00:00"}),
    ]
    original = deepcopy(rows)
    assert evidence_context(rows, "analyst")[0]["id"] == "known"
    assert rows == original


def test_impossible_coverage_budget_raises_instead_of_dropping_a_group():
    with pytest.raises(ValueError, match="evidence_context_budget"):
        evidence_context([evidence("a", "Alpha"), evidence("b", "Beta")], "analyst", budget=1)


def test_reviewer_keeps_each_cited_source_even_when_they_share_one_product_category():
    rows = [
        evidence(str(i), excerpt="Relevant qualitative workflow evidence. " * 150)
        for i in range(20)
    ]
    original = deepcopy(rows)
    result = evidence_context(rows, "reviewer", "workflow", budget=6000)
    assert {row["id"] for row in result} == {row["id"] for row in rows}
    assert all(row["excerpt"] for row in result)
    assert estimated_tokens(result) <= 6000
    assert rows == original


def test_reviewer_extracts_the_passage_for_the_specific_cited_fact():
    quote = "离职前支持导出个人资料并确认文件归属"
    rows = [evidence("late", excerpt="Unrelated introduction. " * 500 + quote)]
    original = deepcopy(rows)
    queries = review_reference_queries(
        {"sections": [{"narrative": [{"statement": quote, "evidence_ids": ["late"]}]}]}
    )
    result = evidence_context(rows, "reviewer", "workspace", budget=600, reference_queries=queries)
    assert quote in result[0]["excerpt"]
    assert result[0]["id"] == "late"
    assert rows == original


@pytest.mark.parametrize("budget", [0, -1])
def test_nonpositive_budget_is_rejected(budget):
    with pytest.raises(ValueError, match="evidence_context_budget"):
        evidence_context([], "analyst", budget=budget)


def test_normalizer_only_receives_review_and_product_and_short_quotes_are_unchanged():
    rows = [
        evidence(str(i), category=kind)
        for i, kind in enumerate(["pricing", "review", "product", "market"])
    ]
    result = evidence_context(rows, "normalizer")
    assert {r["id"] for r in result} == {"1", "2"}
    assert all(
        r["excerpt"] == "Exact quote" and not r["context_excerpt_compressed"] for r in result
    )
    assert evidence_context([], "analyst") == []
    assert evidence_context([evidence("price", category="pricing")], "normalizer") == []


@pytest.mark.parametrize(
    "role,extra,expected",
    [
        (
            "analyst",
            {
                "skill_id": "pricing_analysis",
                "skill_input": {
                    "user_request": "比较企业定价",
                    "competitor_ids": ["profile-alpha"],
                },
            },
            ["定价策略分析", "比较企业定价", "Alpha"],
        ),
        (
            "writer",
            {"request": {"user_message": "比较套餐限制"}, "competitor_names": ["Beta"]},
            ["比较套餐限制", "Beta"],
        ),
        (
            "writer",
            {
                "request": "比较协作能力",
                "research_brief": {
                    "subject": "协作工具",
                    "domain": "任务管理",
                    "dimensions": ["订阅价格"],
                    "competitor_names": ["Eta"],
                    "extra": "关注小团队",
                },
            },
            ["比较协作能力", "协作工具", "任务管理", "订阅价格", "Eta", "关注小团队"],
        ),
        (
            "collector",
            {"plan": {"scope": "调查产品工作流", "competitor_names": ["Gamma"]}},
            ["调查产品工作流", "Gamma"],
        ),
        (
            "normalizer",
            {"plan": {"scope": "提取公开评价", "competitor_names": ["Delta"]}},
            ["提取公开评价", "Delta"],
        ),
        (
            "reviewer",
            {"request": {"user_message": "核对价格"}, "competitor_names": ["Beta"]},
            ["核对价格", "Beta"],
        ),
    ],
)
async def test_node_call_passes_role_specific_query_without_an_extra_model_call(
    monkeypatch, role, extra, expected
):
    from app.agent.runtime import context as context_module

    queries = []
    select = context_module.evidence_context

    def capture(rows, role, query="", **kwargs):
        queries.append(query)
        return select(rows, role, query, **kwargs)

    monkeypatch.setattr(context_module, "evidence_context", capture)
    model = SimpleNamespace(generate=AsyncMock(return_value=ModelReply(data={}, model="fixture")))
    store = SimpleNamespace(audit=AsyncMock(), events=SimpleNamespace(emit=AsyncMock()))
    node = NodeContext(
        store, model, None, {"pricing_analysis": {"manifest": {"name": "定价策略分析"}}}
    )
    payload = {"untrusted_evidence": [evidence("current")], **extra}
    original = deepcopy(payload)
    assert await node.call(role, "Fixture instructions", payload, {"type": "object"}) == {}
    assert all(term in queries[0] for term in expected)
    assert payload == original
    assert model.generate.await_count == 1
    assert model.generate.await_args.args[0].context["untrusted_evidence"][0]["id"] == "current"
