from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.agent.agents.reporting import ReportingNodes
from app.agent.runtime.contracts import ReportDraft
from app.domain.report_presentation import build_comparisons, covered_statements, reference_ids
from app.infrastructure.database.knowledge import ReportVersion, ResearchPlanRecord
from app.infrastructure.workspace_repository import WorkspaceRepository
from tests.runtime_fixtures import report_synthesis


def synthesis(ref):
    return report_synthesis(str(ref))


def pricing(ref):
    return {
        "competitor_name": "Alpha",
        "free_boundary": "No sourced free plan",
        "paid_entry": "USD 10 per seat/month",
        "typical_cost": "One seat for one month: USD 10",
        "key_limits": "Monthly billing, one seat",
        "evidence_ids": [str(ref)],
    }


@pytest.mark.parametrize(
    "defect",
    [
        None,
        "summary",
        "action",
        "pricing",
        "duplicate",
        "unknown_product",
        "wrong_section",
        "missing_summary",
        "missing_pricing",
        "finding",
        "extra_section",
    ],
)
async def test_writer_preserves_grounded_decisions_and_rejects_invalid_synthesis(defect):
    ref, claim_id = uuid4(), uuid4()
    original = {
        "statement": "Original plan",
        "competitor_name": "Alpha",
        "evidence_ids": [str(ref)],
    }
    output = {
        "title": "Decisions",
        **synthesis(ref),
        "sections": [
            {"skill_id": "pricing_analysis", "narrative": [], "pricing_comparison": [pricing(ref)]}
        ],
    }
    if defect in {"summary", "action", "pricing", "finding"}:
        item = {
            "summary": output["executive_summary"],
            "action": output["actions"][0],
            "pricing": output["sections"][0]["pricing_comparison"][0],
            "finding": output["key_findings"][0],
        }[defect]
        item["evidence_ids"] = [str(uuid4())]
    elif defect == "duplicate":
        output["sections"][0]["pricing_comparison"].append(pricing(ref))
    elif defect == "unknown_product":
        output["sections"][0]["pricing_comparison"][0]["competitor_name"] = "Not selected"
    elif defect == "missing_summary":
        output["executive_summary"] = None
    elif defect == "missing_pricing":
        output["sections"][0]["pricing_comparison"] = []
    key = "product_capability" if defect == "wrong_section" else "pricing_analysis"
    output["sections"][0]["skill_id"] = key
    keys = [
        key,
        *[
            k
            for k in ["product_capability", "pricing_analysis", "user_sentiment", "swot_analysis"]
            if k != key
        ],
    ]
    output["sections"].extend({"skill_id": k, "narrative": []} for k in keys[1:])
    if defect == "extra_section":
        output["sections"].append({"skill_id": "executive_summary", "narrative": []})
    store = SimpleNamespace(
        run=AsyncMock(return_value=SimpleNamespace(request_json={"mode": "quick"})),
        artifacts=AsyncMock(
            return_value={
                k: SimpleNamespace(
                    status="complete", payload={"plans": [original]} if k == key else {}
                )
                for k in keys
            }
        ),
        claims=AsyncMock(
            return_value=[
                {
                    "id": str(claim_id),
                    "skill_id": key,
                    "statement": original["statement"],
                    "status": "supported",
                    "evidence_ids": [str(ref)],
                }
            ]
        ),
        evidence=AsyncMock(return_value=[{"id": str(ref), "excerpt": "Sourced pricing"}]),
        rows=AsyncMock(
            side_effect=lambda model: (
                [SimpleNamespace(payload={"competitor_names": ["Alpha"]})]
                if model is ResearchPlanRecord
                else [SimpleNamespace(version=1)]
                if model is ReportVersion
                else []
            )
        ),
        save_report=AsyncMock(return_value=uuid4()),
    )
    context = SimpleNamespace(
        store=store,
        definitions={k: {"kind": "core", "manifest": {"name": k}} for k in keys},
        call=AsyncMock(return_value=output),
    )
    result = await ReportingNodes(context, 2).writer({})
    draft = store.save_report.call_args.args[0]
    assert draft.sections[0].claims[0].id == claim_id
    assert draft.sections[0].analysis["plans"] == [original]
    if defect:
        assert result["writer_error"] == "schema_error:writer_references"
        assert result["writer_feedback"]
        if defect in {"summary", "missing_summary"}:
            assert draft.executive_summary is None
        else:
            assert draft.executive_summary.statement == output["executive_summary"]["statement"]
        assert len(draft.actions) == (2 if defect == "action" else 3)
        assert len(draft.key_findings) == (2 if defect == "finding" else 3)
        assert all(item.evidence_ids == [ref] for item in [*draft.key_findings, *draft.actions])
        if defect in {
            "pricing",
            "duplicate",
            "unknown_product",
            "missing_pricing",
            "wrong_section",
        }:
            assert not draft.sections[0].pricing_comparison
    else:
        assert result["writer_error"] is None
        assert draft.executive_summary.statement == output["executive_summary"]["statement"]
        assert draft.actions[0].success_metric.startswith("Weekly active seats")
        assert len(draft.key_findings) == 3 and len(draft.actions) == 3
        assert draft.sections[0].pricing_comparison[0].competitor_name == "Alpha"


@pytest.mark.parametrize(
    "changed_field",
    [
        "summary",
        "action",
        "pricing",
        "finding",
        "missing_findings",
        "missing_actions",
        "duplicate_findings",
    ],
)
async def test_reviewer_sees_synthesis_only_sources_and_detects_synthesis_only_repairs(
    changed_field,
):
    ref = uuid4()
    draft = ReportDraft(
        title="Fixture",
        status="partial",
        limitations=[],
        sentiment_summary={},
        **synthesis(ref),
        sections=[
            {
                "skill_id": "pricing_analysis",
                "heading": "Pricing",
                "status": "complete",
                "claims": [],
                "analysis": {},
                "limitations": [],
                "pricing_comparison": [pricing(ref)],
            }
        ],
    )
    evidence = [{"id": str(ref), "excerpt": "Original source"}]
    store = SimpleNamespace(
        run=AsyncMock(return_value=SimpleNamespace(request_json={"mode": "quick"})),
        artifacts=AsyncMock(
            return_value={"pricing_analysis": SimpleNamespace(status="complete", payload={})}
        ),
        evidence=AsyncMock(return_value=evidence),
        rows=AsyncMock(
            return_value=[SimpleNamespace(version=1, content_json=draft.model_dump(mode="json"))],
            side_effect=lambda model: store.rows.return_value if model is ReportVersion else [],
        ),
        review=AsyncMock(),
        save_report=AsyncMock(),
    )
    context = SimpleNamespace(
        store=store,
        definitions={"pricing_analysis": {"kind": "core"}},
        call=AsyncMock(return_value={"passed": True, "issues": []}),
    )
    nodes = ReportingNodes(context, 2)
    first = await nodes.reviewer({})
    assert first["review_result"]["passed"] is True
    assert context.call.call_args.args[2]["untrusted_evidence"] == evidence
    if changed_field == "summary":
        draft.executive_summary.statement = "A clearer landscape conclusion"
    elif changed_field == "action":
        draft.actions[0].tradeoff = "Defer additional paid seats"
    elif changed_field == "finding":
        draft.key_findings[0].statement = "A clearer decision-critical capability difference"
    elif changed_field == "missing_findings":
        draft.key_findings.pop()
    elif changed_field == "missing_actions":
        draft.actions.pop()
    elif changed_field == "duplicate_findings":
        draft.key_findings[1] = draft.key_findings[0]
    else:
        draft.sections[0].pricing_comparison[
            0
        ].typical_cost = "One seat x USD 10/month = USD 10/month"
    store.rows.return_value = [
        SimpleNamespace(version=2, content_json=draft.model_dump(mode="json"))
    ]
    result = await nodes.reviewer(first)
    assert result["repair_changed"] is True
    if changed_field in {"missing_findings", "missing_actions", "duplicate_findings"}:
        assert result["review_result"]["passed"] is False
        assert result["review_result"]["next_target"] == "writer"
    else:
        assert result["review_result"]["passed"] is True


def test_cost_overview_is_one_row_keeps_plan_details_and_places_invisible_summary_sources_last():
    summary_ref, overview_ref, plan_ref, action_ref = [uuid4() for _ in range(4)]
    data = synthesis(summary_ref)
    for item in data["actions"]:
        item["evidence_ids"] = [str(action_ref)]
    for item in data["key_findings"]:
        item["evidence_ids"] = [str(overview_ref)]
    original = {
        "competitor_name": "Alpha",
        "statement": "Enterprise pricing on request",
        "evidence_ids": [str(plan_ref)],
    }
    draft = ReportDraft(
        title="Domain research",
        status="partial",
        limitations=[],
        sentiment_summary={},
        **data,
        sections=[
            {
                "skill_id": "pricing_analysis",
                "heading": "Pricing",
                "status": "complete",
                "claims": [],
                "analysis": {"plans": [original]},
                "limitations": [],
                "pricing_comparison": [pricing(overview_ref)],
            }
        ],
    )
    tables = build_comparisons(draft, ["Alpha"])
    assert len(tables) == 1 and len(tables[0].rows) == 1
    assert tables[0].rows[0].dimension == "可比使用成本"
    assert "免费边界" in tables[0].rows[0].cells[0][0].statement
    assert "Enterprise pricing" not in tables[0].rows[0].cells[0][0].statement
    assert original["statement"] in covered_statements(tables[0], draft.sections[0])
    assert reference_ids(draft, tables) == [overview_ref, action_ref, plan_ref, summary_ref]
    assert draft.sections[0].analysis["plans"] == [original]
    metrics = WorkspaceRepository.report_metrics(draft.model_dump(mode="json"))
    assert metrics["summary"] == data["executive_summary"]["statement"]
    assert metrics["evidence_count"] == 3


def test_list_summary_never_substitutes_a_local_claim_for_the_whole_report():
    content = {
        "sections": [{"claims": [{"statement": "Only a local price finding", "evidence_ids": []}]}]
    }
    assert WorkspaceRepository.report_metrics(content)["summary"] == ""
    content["executive_summary"] = {"statement": "Whole report judgment", "evidence_ids": []}
    assert WorkspaceRepository.report_metrics(content)["summary"] == "Whole report judgment"
