"""Large audits must inspect every source before deciding that a fact is missing."""

from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.agent.agents.evidence_routing import route_evidence_issues
from app.agent.runtime.context import NodeContext
from app.agent.runtime.evidence_context import (
    REVIEW_EVIDENCE_TOKENS,
    EvidenceContextBudgetError,
    evidence_context,
    review_evidence_batches,
)
from app.infrastructure.providers.chat import ProviderError
from tests.unit.test_evidence_context import estimated_tokens
from tests.unit.test_evidence_routing import draft, issue

FACT = "Alpha enterprise implementation fee is USD 250 one-time."
REQUIREMENT = {
    "gap": {
        "competitor_name": "Alpha",
        "category": "pricing",
        "missing_information": "enterprise implementation fee",
    },
    "skill_id": "pricing_analysis",
    "issue_indexes": [0],
}


def large_evidence():
    return [
        {
            "id": str(uuid4()),
            "source_id": str(uuid4()),
            "category": "pricing",
            "excerpt": "CONTROLLED unrelated plan introduction. " * 50,
            "url": "https://controlled.example/pricing?tracking=" + "a" * 160,
            "locator": {"competitor_name": "Alpha"},
            "origin": "search_summary",
            "search_scores": {},
        }
        for _ in range(208)
    ]


def test_large_review_is_partitioned_without_losing_sources_or_exceeding_budget():
    rows = large_evidence()
    original = deepcopy(rows)
    with pytest.raises(EvidenceContextBudgetError):
        evidence_context(rows, "reviewer")
    batches = review_evidence_batches(rows)
    assert len(batches) > 1
    assert [r["id"] for batch in batches for r in batch] == [r["id"] for r in rows]
    for batch in batches:
        compressed = evidence_context(batch, "reviewer")
        assert {r["id"] for r in compressed} == {r["id"] for r in batch}
        assert estimated_tokens(compressed) <= REVIEW_EVIDENCE_TOKENS
    assert rows == original


@pytest.mark.parametrize("found", [False, True])
async def test_only_a_fact_absent_from_all_batches_can_trigger_collection(found):
    rows = large_evidence()
    if found:
        rows[-1]["excerpt"] = FACT
    seen = []

    async def call(role, instructions, payload, schema, **kwargs):
        if schema.__name__ == "EvidenceRequirements":
            return {"requirements": [REQUIREMENT]}
        batch = evidence_context(payload["untrusted_evidence"], "reviewer", "implementation fee")
        seen.extend(row["id"] for row in batch)
        source = next((row for row in batch if FACT in row["excerpt"]), None)
        return {
            "checks": [
                {
                    **REQUIREMENT,
                    "availability": "available" if source else "missing",
                    "support": [{"evidence_id": source["id"], "quote": FACT}] if source else [],
                }
            ]
        }

    result = await route_evidence_issues(
        SimpleNamespace(call=call), draft(), ["Alpha"], rows, [issue()], [], "standard"
    )
    assert len(seen) == len(rows) and set(seen) == {row["id"] for row in rows}
    assert len(result) == 1
    assert result[0].target == ("analyst" if found else "collector")
    if found:
        assert rows[-1]["id"] in result[0].repair_request


async def test_an_incomplete_batch_cannot_be_treated_as_proof_of_missing_evidence():
    async def call(role, instructions, payload, schema, **kwargs):
        if schema.__name__ == "EvidenceRequirements":
            return {"requirements": [REQUIREMENT]}
        return {"checks": []}

    with pytest.raises(ProviderError, match="coverage_incomplete"):
        await route_evidence_issues(
            SimpleNamespace(call=call),
            draft(),
            ["Alpha"],
            large_evidence(),
            [issue()],
            [],
            "standard",
        )


async def test_a_batch_cannot_cite_a_source_from_another_batch():
    rows = large_evidence()
    rows[-1]["excerpt"] = FACT

    async def call(role, instructions, payload, schema, **kwargs):
        if schema.__name__ == "EvidenceRequirements":
            return {"requirements": [REQUIREMENT]}
        return {
            "checks": [
                {
                    **REQUIREMENT,
                    "availability": "available",
                    "support": [{"evidence_id": rows[-1]["id"], "quote": FACT}],
                }
            ]
        }

    with pytest.raises(ProviderError, match="source_invalid"):
        await route_evidence_issues(
            SimpleNamespace(call=call), draft(), ["Alpha"], rows, [issue()], [], "standard"
        )


async def test_unrepresentable_source_is_a_provider_failure_before_model_execution():
    rows = large_evidence()[:1]
    rows[0]["locator"]["oversized_metadata"] = "x" * 80_000
    context = NodeContext(SimpleNamespace(), SimpleNamespace(), SimpleNamespace(), {})
    with pytest.raises(ProviderError, match="budget_insufficient_for_coverage"):
        await context.call("reviewer", "Controlled input", {"untrusted_evidence": rows}, {})
    with pytest.raises(ProviderError, match="budget_insufficient_for_coverage"):
        await route_evidence_issues(context, draft(), ["Alpha"], rows, [issue()], [], "standard")
