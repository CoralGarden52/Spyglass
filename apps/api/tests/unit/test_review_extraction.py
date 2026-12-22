"""Admit literal individual feedback, never model summaries or cross-product quotes."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.agent.agents.analysis import AnalysisNodes
from app.agent.agents.collection import CollectionNodes
from app.agent.runtime.reviews import review_platform
from app.agent.runtime.sentiment import summarize_samples
from app.agent.skills.contracts import SentimentResult
from app.agent.tools.fetch import extract_readable_text
from app.domain.search import SearchResultMetadata
from app.infrastructure.database.knowledge import ResearchPlanRecord, ReviewSample
from tests.unit.test_collection_evidence import MemoryResearchStore


async def normalize(
    *,
    origin="search_content",
    quote="Alpha is fast but expensive.",
    body="User feedback: Alpha is fast\n but expensive. Beta is slow.",
    **changes,
):
    store = MemoryResearchStore()
    await store.put(
        ResearchPlanRecord, {"id": uuid4(), "payload": {"competitor_names": ["Alpha", "Beta"]}}
    )
    native = SearchResultMetadata(
        title="Alpha user discussion",
        url="https://www.reddit.com/r/tools/comments/fixture",
        summary="A model-generated summary of Alpha feedback.",
        content=body,
        rerank_score=2.4,
        authority=3,
    )
    evidence_id = await store.save_source(
        {
            "url": native.url,
            "title": native.title,
            "origin": origin,
            "excerpt": native.summary if origin == "search_summary" else native.content,
            "competitor_name": "Alpha",
            "search_result": native.model_dump(mode="json"),
        },
        "review",
    )
    draft = {
        "competitor_name": "Alpha",
        "evidence_id": str(evidence_id),
        "quote": quote,
        "source_kind": "user_post",
        "source_platform": "Invented platform",
        **changes,
    }
    call = AsyncMock(return_value={"profiles": [], "reviews": [draft, draft], "limitations": []})
    await CollectionNodes(SimpleNamespace(store=store, call=call)).normalizer({})
    return await store.rows(ReviewSample), native


@pytest.mark.parametrize(
    "kwargs",
    [
        {"origin": "search_summary", "quote": "A model-generated summary of Alpha feedback."},
        {"quote": "Beta is slow."},
        {"source_kind": "article"},
        {"source_kind": "marketing"},
        {"source_kind": "aggregate"},
        {"source_kind": "unknown"},
        {"quote": "Alpha is perfect."},
    ],
)
async def test_unverifiable_or_non_individual_reviews_are_not_samples(kwargs):
    samples, _ = await normalize(**kwargs)
    assert samples == []


async def test_literal_span_and_real_platform_survive_deduplication():
    samples, native = await normalize(published_at="2026-12-01T00:00:00Z")
    assert len(samples) == 1
    sample = samples[0].payload
    assert sample["quote"] == "Alpha is fast\n but expensive."
    assert sample["source_platform"] == "Reddit"
    assert sample["source_url"] == native.url
    start, end = sample["source_span"]["start"], sample["source_span"]["end"]
    assert native.content[start:end] == sample["quote"]
    assert sample["published_at"] is None


async def test_unnamed_opinion_requires_one_product_in_continuous_context():
    samples, _ = await normalize(
        quote="is fast but expensive.", context_quote="Alpha is fast but expensive."
    )
    assert len(samples) == 1
    for context in [None, "Alpha is perfect.", "Alpha is fast but expensive. Beta is slow."]:
        samples, _ = await normalize(quote="is fast but expensive.", context_quote=context)
        assert samples == []


async def test_explicit_review_date_is_preserved_only_with_its_literal_context():
    context = "Alpha is fast but expensive. Published: 2026-12-01T10:30:00Z"
    samples, _ = await normalize(
        body=context, context_quote=context, published_at="2026-12-01T10:30:00Z"
    )
    assert samples[0].payload["published_at"] == "2026-12-01T10:30:00+00:00"


async def test_without_admitted_samples_sentiment_does_not_call_model():
    skill = {
        "kind": "core",
        "instructions": "Analyze individual feedback",
        "requires": [],
        "config": {},
        "manifest": {
            "name": "用户评价",
            "applies_to": ["analyst"],
            "input_schema": "EvidenceInput",
        },
        "output_schema": SentimentResult.model_json_schema(),
    }
    scenario = {
        "kind": "scenario",
        "instructions": "Fixture scenario",
        "manifest": {
            "dimensions": ["experience"],
            "source_priorities": ["review"],
            "review_aspects": ["features"],
        },
    }
    artifact_id = uuid4()
    store = SimpleNamespace(
        run=AsyncMock(
            return_value=SimpleNamespace(
                id=uuid4(), request_json={"user_message": "Compare Alpha and Beta user feedback"}
            )
        ),
        artifacts=AsyncMock(return_value={}),
        rows=AsyncMock(return_value=[]),
        artifact=AsyncMock(return_value=artifact_id),
    )

    async def tool(name, args, skill_id):
        return (
            [{"id": str(uuid4()), "excerpt": "A search summary says Alpha users like it."}]
            if name == "evidence_search"
            else []
        )

    context = SimpleNamespace(
        store=store,
        definitions={"user_sentiment": skill, "general_analysis": scenario},
        resuming=False,
        tool=tool,
        call=AsyncMock(),
    )
    assert await AnalysisNodes(context).skill("user_sentiment", {}) == str(artifact_id)
    context.call.assert_not_awaited()
    result = SentimentResult.model_validate(store.artifact.await_args.args[1])
    assert result.status == "insufficient_evidence"
    assert result.reviews == []


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://old.reddit.com/r/tools", "Reddit"),
        ("https://reddit.com.evil.org/reviews", "reddit.com.evil.org"),
        ("https://notreddit.com/review", "notreddit.com"),
        ("https://www.zhihu.com/question/123", "知乎"),
        ("https://news.ycombinator.com/item?id=123", "Hacker News"),
    ],
)
def test_platform_comes_from_actual_host(url, expected):
    assert review_platform(url) == expected


def test_json_ld_keeps_individual_feedback_and_never_expands_aggregate_count():
    html = """<script type="application/ld+json">{
      "@type":"SoftwareApplication", "name":"Alpha",
      "aggregateRating":{"@type":"AggregateRating", "ratingValue":4.9, "reviewCount":9999},
      "review":[{"@type":"Review", "reviewBody":"I use it daily but the price is high.",
        "datePublished":"2026-12-01T10:30:00Z"}, {"@type":"Review", "reviewRating":5}]
    }</script><main>Alpha community feedback</main>"""
    text = extract_readable_text(html)
    assert text.count("用户评价记录") == 1
    assert "产品：Alpha" in text
    assert "I use it daily but the price is high." in text
    assert "2026-12-01T10:30:00Z" in text
    assert "9999" not in text
    assert (
        extract_readable_text('<script type="application/ld+json">bad</script><p>Visible</p>')
        == "Visible"
    )


def test_product_and_platform_denominators_include_unclassified_and_exclude_stale_results():
    samples = [
        {"fingerprint": "a", "competitor_name": "Alpha", "source_platform": "Reddit", "quote": "A"},
        {
            "fingerprint": "b",
            "competitor_name": "Beta",
            "source_platform": "知乎",
            "quote": "B",
            "classification": {"overall_sentiment": "positive"},
        },
    ]
    observation = {"fingerprint": "a", "overall_sentiment": "mixed", "aspects": []}
    summary = summarize_samples(samples, [observation, observation])
    assert summary["sample_count"] == 2 and summary["classified_count"] == 1
    assert summary["overall"]["mixed"] == {"count": 1, "ratio": 0.5}
    assert summary["by_competitor"]["Alpha"]["sample_count"] == 1
    assert summary["by_platform"]["知乎"]["unclassified_count"] == 1
    assert summary["samples"][1]["overall_sentiment"] is None
    assert "classification" not in summary["samples"][1]
