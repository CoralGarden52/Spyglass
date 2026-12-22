"""Reviewer-directed searches use fresh evidence without replaying paid attempts."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.agent.agents.collection import CollectionNodes
from app.agent.agents.gap_searches import unresolved_gap_issues
from app.agent.agents.queries import gap_search_key
from app.agent.runtime.context import NodeContext
from app.agent.runtime.contracts import EvidenceGap, ReportDraft, ReportSection
from app.agent.runtime.evidence_context import evidence_context
from app.infrastructure.providers.chat import ProviderError
from tests.runtime_fixtures import ControlledModel, ControlledTools
from tests.unit.test_collection_coverage import MemoryCollectionStore


def missing_fee_review(topic="enterprise implementation fee"):
    return {
        "review_result": {
            "issues": [
                {
                    "type": "missing_evidence",
                    "target": "collector",
                    "skill_id": "pricing_analysis",
                    "description": f"Alpha {topic} is missing",
                    "repair_request": f"Find a source for Alpha {topic}",
                    "search_gap": {
                        "competitor_name": "Alpha",
                        "category": "pricing",
                        "missing_information": topic,
                    },
                }
            ]
        }
    }


@pytest.fixture
def collection_context():
    store = MemoryCollectionStore(["Alpha"], mode="standard")
    context = SimpleNamespace(
        store=store,
        planning=[],
        queries=[],
        initial_searches=[],
        gap_query=None,
        gap_outcome="found",
        definitions={
            "general_analysis": {
                "id": "general_analysis",
                "kind": "scenario",
                "instructions": "",
                "manifest": {},
            }
        },
    )

    async def call(role, instructions, payload, schema, **kwargs):
        context.planning.append(payload)
        if "evidence_gaps" in payload:
            gap = payload["evidence_gaps"][0]
            return {
                "searches": [
                    {
                        "gap_id": gap["gap_id"],
                        "query": context.gap_query
                        if context.gap_query is not None
                        else f"Alpha {gap['missing_information']} official",
                    }
                ]
            }
        return {"searches": context.initial_searches}

    async def tool(name, arguments, skill, *, idempotency_key):
        store.attempts.append(
            SimpleNamespace(
                idempotency_key=idempotency_key,
                tool_name=name,
                args_redacted_json=arguments,
            )
        )
        context.queries.append(arguments["query"])
        if idempotency_key.startswith("search-gap:"):
            if context.gap_outcome == "failed":
                raise ProviderError("search_http_429")
            if context.gap_outcome == "empty":
                return []
        return [
            {
                "url": f"https://controlled.example/{len(context.queries)}",
                "excerpt": "CONTROLLED SYNTHETIC SOURCE " + arguments["query"],
            }
        ]

    context.call, context.tool = call, tool
    return context


@pytest.mark.parametrize("mode,initial", [("quick", 3), ("standard", 12), ("deep", 20)])
async def test_report_gap_executes_a_new_targeted_query_and_reentry_reuses_it(
    collection_context, mode, initial
):
    context = collection_context
    context.store.plan["request"]["mode"] = mode
    await CollectionNodes(context).collector({})
    assert len(context.queries) == initial

    result = await CollectionNodes(context).collector(missing_fee_review())
    assert len(context.queries) == initial + 1
    assert "enterprise implementation fee" in context.queries[-1]
    assert context.store.saved[-1]["category"] == "pricing"
    assert context.store.saved[-1]["id"] in result["evidence_ids"]
    assert context.planning[-1]["search_history"]

    await CollectionNodes(context).collector(missing_fee_review())
    assert len(context.queries) == initial + 1
    assert len(context.planning) == 2


@pytest.mark.parametrize("outcome", ["empty", "failed"])
async def test_unsuccessful_gap_search_consumes_its_attempt(collection_context, outcome):
    context = collection_context
    await CollectionNodes(context).collector({})
    previous = list(context.store.saved)
    context.gap_outcome = outcome
    await CollectionNodes(context).collector(missing_fee_review())
    await CollectionNodes(context).collector(missing_fee_review())
    assert len(context.queries) == 13
    assert context.store.saved == previous
    assert len(context.planning) == 2


@pytest.mark.parametrize(
    "query",
    ["Alpha product official pricing plans billing", "Beta fee", "Alpha site:invented.example fee"],
)
async def test_gap_queries_cannot_repeat_history_or_switch_products(collection_context, query):
    context = collection_context
    await CollectionNodes(context).collector({})
    context.gap_query = query
    await CollectionNodes(context).collector(missing_fee_review())
    assert len(context.queries) == 12


async def test_gap_search_rejects_a_product_outside_the_confirmed_scope(collection_context):
    context = collection_context
    await CollectionNodes(context).collector({})
    review = missing_fee_review()
    review["review_result"]["issues"][0]["search_gap"]["competitor_name"] = "Beta"
    await CollectionNodes(context).collector(review)
    assert len(context.queries) == 12
    assert len(context.planning) == 1


@pytest.mark.parametrize("role,field", [("analyst", "repair_issues"), ("writer", "repair")])
def test_gap_fact_survives_context_compression(collection_context, role, field):
    context = NodeContext(collection_context.store, ControlledModel(), ControlledTools(), {})
    fact = "Alpha enterprise implementation fee is USD 250 one-time."
    excerpt = "Alpha pricing historical plan details. " * 80 + fact + " Old plan details." * 100
    source = {
        "id": "controlled-evidence",
        "excerpt": excerpt,
        "category": "pricing",
        "locator": {"competitor_name": "Alpha"},
    }
    review = missing_fee_review()["review_result"]
    payload = {
        "untrusted_evidence": [source],
        "request": {"user_message": "Alpha pricing"},
        "skill_id": "pricing_analysis",
        "skill_input": {"user_request": "Alpha pricing"},
        field: review["issues"] if role == "analyst" else review,
    }
    query = context._evidence_query(role, payload)
    rendered = evidence_context([source], role, query=query)
    assert fact in rendered[0]["excerpt"]
    assert rendered[0]["context_excerpt_compressed"] is True
    assert source["excerpt"] == excerpt


@pytest.mark.parametrize("location", ["claims", "narrative", "reviews", "wrong_section", "uncited"])
def test_a_gap_requires_recovered_evidence_in_its_affected_section(location):
    ref = str(uuid4())
    review = missing_fee_review()["review_result"]
    issue = review["issues"][0]
    if location == "reviews":
        issue["skill_id"] = "user_sentiment"
        issue["search_gap"]["category"] = "review"
    gap = EvidenceGap.model_validate(issue["search_gap"])
    query = "Alpha enterprise implementation fee official"
    statement = "CONTROLLED SYNTHETIC FEE FACT"
    section = ReportSection(
        skill_id="product_capability" if location == "wrong_section" else issue["skill_id"],
        heading="CONTROLLED SECTION",
        status="complete",
        claims=[
            {"id": uuid4(), "statement": statement, "status": "supported", "evidence_ids": [ref]}
        ]
        if location == "claims"
        else [],
        narrative=[{"statement": statement, "evidence_ids": [ref]}]
        if location in {"narrative", "wrong_section"}
        else [],
        analysis={"reviews": [{"evidence_id": ref}]} if location == "reviews" else {},
        limitations=[],
    )
    draft = ReportDraft(
        title="CONTROLLED REPORT",
        status="partial",
        sections=[section],
        limitations=[],
        sentiment_summary={},
    )
    evidence = [{"id": ref, "category": gap.category, "locator": {"search_query": query}}]
    calls = [
        SimpleNamespace(idempotency_key=gap_search_key(gap), args_redacted_json={"query": query})
    ]
    unresolved = unresolved_gap_issues(review, draft, evidence, calls)
    assert bool(unresolved) is (location in {"wrong_section", "uncited"})


async def test_initial_searches_reserve_gap_budget_and_all_searches_stay_within_120(
    collection_context,
):
    context = collection_context
    names = ["Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta"]
    context.store.plan["competitor_names"] = names
    context.store.plan["request"]["mode"] = "deep"
    context.initial_searches = [
        {"query": f"{name} market topic {index}", "category": "market"}
        for name in names
        for index in range(5)
    ]
    await CollectionNodes(context).collector({})
    assert len(context.queries) == 115
    for index in range(6):
        await CollectionNodes(context).collector(missing_fee_review(f"enterprise fee {index}"))
    assert len(context.queries) == 120
    assert len(context.store.attempts) == 120
