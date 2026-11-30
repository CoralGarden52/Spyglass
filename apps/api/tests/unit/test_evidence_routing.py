"""Evidence availability, rather than the original issue label, determines repair routing."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.agent.agents.evidence_routing import route_evidence_issues
from app.agent.agents.queries import gap_search_key
from app.agent.runtime.contracts import EvidenceGap, Issue, ReportDraft, ReportSection
from app.infrastructure.providers.chat import ProviderError


@pytest.fixture
def routing_context():
    ref = str(uuid4())
    evidence = [
        {
            "id": ref,
            "category": "pricing",
            "excerpt": "Alpha enterprise implementation fee is USD 250 one-time.",
            "locator": {"competitor_name": "Alpha"},
        }
    ]
    context = SimpleNamespace(inputs=[], evidence=evidence)
    context.check = {
        "gap": {
            "competitor_name": "Alpha",
            "category": "pricing",
            "missing_information": "enterprise implementation fee",
        },
        "skill_id": "pricing_analysis",
        "availability": "missing",
        "support": [],
        "issue_indexes": [0],
    }

    async def call(role, instructions, payload, schema, **kwargs):
        context.inputs.append(payload)
        return {"checks": getattr(context, "checks", [context.check])}

    context.call = call
    return context


def draft():
    return ReportDraft(
        title="CONTROLLED pricing comparison",
        status="partial",
        sentiment_summary={},
        limitations=[],
        sections=[
            ReportSection(
                skill_id="pricing_analysis",
                heading="Pricing",
                status="partial",
                claims=[],
                limitations=[],
                analysis={"plans": []},
            )
        ],
    )


def issue():
    return Issue(
        type="unsupported_claim",
        target="analyst",
        skill_id="pricing_analysis",
        description="Alpha implementation fee has no supporting source",
        repair_request="Correct the fee analysis",
    )


async def route(context, issues=None, calls=None):
    return await route_evidence_issues(
        context,
        draft(),
        ["Alpha"],
        context.evidence,
        [issue()] if issues is None else issues,
        calls or [],
        "standard",
    )


async def test_a_real_missing_fact_is_promoted_from_analyst_to_collector(routing_context):
    context = routing_context
    context.evidence[0]["excerpt"] = "Alpha offers an enterprise plan."
    result = await route(context)
    assert len(result) == 1
    assert result[0].target == "collector"
    assert result[0].type == "missing_evidence"
    assert result[0].search_gap.missing_information == "enterprise implementation fee"
    assert context.inputs[0]["untrusted_evidence"] == context.evidence


async def test_uncited_existing_evidence_routes_to_analysis_without_a_search(routing_context):
    context = routing_context
    context.check.update(
        availability="available",
        support=[
            {
                "evidence_id": context.evidence[0]["id"],
                "quote": "implementation fee is USD 250 one-time",
            }
        ],
    )
    original = issue().model_copy(update={"type": "missing_evidence", "target": "collector"})
    result = await route(context, [original])
    assert len(result) == 1 and result[0].target == "analyst"
    assert result[0].search_gap is None
    assert context.evidence[0]["id"] in result[0].repair_request


async def test_a_required_partial_section_can_create_a_gap_without_a_reviewer_issue(
    routing_context,
):
    context = routing_context
    context.check["issue_indexes"] = []
    result = await route(context, [])
    assert len(result) == 1 and result[0].target == "collector"


@pytest.mark.parametrize("attempted", ["same_gap", "exhausted"])
async def test_attempted_or_exhausted_gaps_do_not_return_to_collector(routing_context, attempted):
    context = routing_context
    gap = EvidenceGap.model_validate(context.check["gap"])
    keys = (
        [gap_search_key(gap)] if attempted == "same_gap" else [f"search-gap:{i}" for i in range(3)]
    )
    calls = [SimpleNamespace(idempotency_key=key) for key in keys]
    result = await route(context, calls=calls)
    assert result and all(row.target != "collector" for row in result)
    assert result[0].search_gap == gap


@pytest.mark.parametrize("defect", ["unknown_evidence", "wrong_product", "invented_quote"])
async def test_available_requires_a_real_product_source_and_literal_support(
    routing_context, defect
):
    context = routing_context
    context.check.update(
        availability="available",
        support=[
            {
                "evidence_id": context.evidence[0]["id"],
                "quote": "USD 250 one-time",
            }
        ],
    )
    if defect == "unknown_evidence":
        context.check["support"][0]["evidence_id"] = str(uuid4())
    elif defect == "wrong_product":
        context.evidence[0]["locator"]["competitor_name"] = "Beta"
    else:
        context.check["support"][0]["quote"] = "USD 999 one-time"
    with pytest.raises(ProviderError):
        await route(context)


async def test_explicitly_withheld_information_does_not_generate_a_search(routing_context):
    context = routing_context
    context.evidence[0]["excerpt"] = "Alpha enterprise implementation fee is quoted privately."
    context.check.update(
        availability="not_public",
        support=[
            {
                "evidence_id": context.evidence[0]["id"],
                "quote": "fee is quoted privately",
            }
        ],
    )
    result = await route(context)
    assert result and result[0].target == "analyst"


async def test_writer_formatting_repairs_remain_with_writer(routing_context):
    context = routing_context
    writing = Issue(
        type="schema_error",
        target="writer",
        skill_id="pricing_analysis",
        description="Duplicate paragraphs",
        repair_request="Remove the duplicate paragraph",
    )
    result = await route(context, [writing, issue()])
    assert result[0] == writing


async def test_a_grouped_issue_retains_each_fact_and_obeys_remaining_budget(routing_context):
    context = routing_context
    context.checks = [
        {**context.check, "gap": {**context.check["gap"], "missing_information": topic}}
        for topic in ["implementation fee", "seat limit", "billing cycle", "free plan boundary"]
    ]
    result = await route(context)
    assert len(result) == 4
    assert len({row.search_gap.missing_information for row in result}) == 4
    assert sum(row.target == "collector" for row in result) == 3
    assert result[-1].target == "analyst"


async def test_a_declared_complete_section_is_still_checked_independently(routing_context):
    context = routing_context
    context.check["issue_indexes"] = []
    report = draft()
    report.sections[0].status = "complete"
    result = await route_evidence_issues(
        context, report, ["Alpha"], context.evidence, [], [], "standard"
    )
    assert len(result) == 1 and result[0].target == "collector"


async def test_an_unconfirmed_collector_request_does_not_bypass_the_evidence_audit(routing_context):
    context = routing_context
    context.checks = []
    original = issue().model_copy(
        update={
            "type": "missing_evidence",
            "target": "collector",
            "search_gap": EvidenceGap.model_validate(context.check["gap"]),
        }
    )
    result = await route(context, [original])
    assert len(result) == 1 and result[0].target == "analyst"


async def test_invalid_analysis_schema_is_repaired_before_searching_for_absent_fields(
    routing_context,
):
    context = routing_context
    report = draft()
    report.sections[0].limitations = ["schema_error: plans have invalid UUIDs"]
    original = issue().model_copy(update={"type": "schema_error"})
    result = await route_evidence_issues(
        context, report, ["Alpha"], context.evidence, [original], [], "standard"
    )
    assert result == [original]


async def test_failed_evidence_audit_cannot_enter_an_empty_collector():
    from tests.unit.test_report_template import reporting_fixture

    nodes, context, _, _ = reporting_fixture("quick")
    written = await nodes.writer({})

    async def call(role, instructions, payload, schema, **kwargs):
        if schema.__name__ == "EvidenceRouting":
            raise ProviderError("review_evidence_route_quote_invalid")
        return {
            "passed": False,
            "issues": [
                {
                    "type": "missing_evidence",
                    "target": "collector",
                    "skill_id": "product_capability",
                    "description": "CONTROLLED missing feature evidence",
                    "repair_request": "Find the feature",
                }
            ],
        }

    context.call.side_effect = call
    result = await nodes.reviewer(written)
    assert result["review_result"]["passed"] is False
    assert result["review_result"]["next_target"] != "collector"
    assert all(issue["target"] != "collector" for issue in result["review_result"]["issues"])
