from copy import deepcopy
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from pypdf import PdfReader

from app.agent.agents.decision_quality import decision_issues
from app.agent.runtime.contracts import (
    AssessmentOutline,
    DecisionFrame,
    ReportDraft,
    ReportSection,
    WritingOutline,
)
from app.domain.report_presentation import build_comparisons, reference_ids
from app.domain.research_brief import ResearchBrief
from app.infrastructure.report_pdf import render_report_pdf
from tests.runtime_fixtures import decision_frame
from tests.unit.test_report_charts import chart_report
from tests.unit.test_report_template import NAMES, reporting_fixture


def scope(scope_type="product"):
    return ResearchBrief(
        scope_type=scope_type,
        subject="Alpha" if scope_type == "product" else "Collaboration",
        domain="Team software",
        competitor_names=NAMES,
        dimensions=["功能对比"],
        perspective="产品经理",
    )


def draft_with_frame():
    ref = uuid4()
    brief = scope()
    draft = ReportDraft(
        title="Controlled decision report",
        status="partial",
        sections=[],
        limitations=[],
        sentiment_summary={},
        research_scope=brief,
        decision_frame=DecisionFrame.model_validate(
            decision_frame(NAMES, str(ref), brief.model_dump())
        ),
    )
    return draft, ref


def test_legacy_report_does_not_invent_a_scope_or_decision_frame():
    draft, _ = draft_with_frame()
    payload = draft.model_dump(exclude={"research_scope", "decision_frame"})
    legacy = ReportDraft.model_validate(payload)
    assert legacy.research_scope is None and legacy.decision_frame is None
    assert decision_issues(legacy, NAMES, set()) == []


async def test_model_only_notes_do_not_discard_valid_report_content():
    nodes, _, versions, output = reporting_fixture("quick")
    output["extra_writer_note"] = "Model metadata outside the business contract"
    output["sections"][0]["extra_pricing_comparison_skill_id"] = "pricing_analysis"
    result = await nodes.writer({})
    saved = ReportDraft.model_validate(versions[0].content_json)
    assert result["writer_error"] is None
    assert saved.executive_summary.statement == output["executive_summary"]["statement"]
    canonical = WritingOutline.model_validate(output).model_dump()
    assert "extra_writer_note" not in canonical
    assert "extra_pricing_comparison_skill_id" not in canonical["sections"][0]


def test_score_notes_are_ignored_only_at_the_model_handoff():
    dimensions = ["协作", "集成", "易用性"]
    ref = uuid4()
    outline = AssessmentOutline.model_validate(
        {
            "dimensions": dimensions,
            "scores": [
                {
                    "dimension": dimension,
                    "competitor_name": "Alpha",
                    "score": 3,
                    "explanation": "Qualitative evidence supports an adequate rating",
                    "evidence_ids": [ref],
                }
                for dimension in dimensions
            ],
            "weights": dict(zip(dimensions, [0.4, 0.3, 0.3], strict=True)),
            "methodology": "Controlled source-based scoring",
            "extra_scores_note": "This metadata is not report content",
        }
    )
    assessment = outline.as_assessment()
    assert assessment.scores["协作"]["Alpha"].score == 3
    assert "extra_scores_note" not in assessment.model_dump()


@pytest.mark.parametrize(
    "defect",
    ["missing", "omitted_product", "duplicate", "focal", "foreign_product", "foreign_evidence"],
)
def test_decision_coverage_defects_return_to_writer_without_mutating_the_report(defect):
    draft, ref = draft_with_frame()
    frame = draft.decision_frame
    if defect == "missing":
        draft.decision_frame = None
    elif defect == "omitted_product":
        frame.competitor_selection.pop()
    elif defect == "duplicate":
        frame.competitor_selection.append(deepcopy(frame.competitor_selection[0]))
    elif defect == "focal":
        frame.competitor_selection[0].relationship = "direct"
    elif defect == "foreign_product":
        frame.scenario_decisions[0].preferred_products = ["Invented product"]
    else:
        frame.scenario_decisions[0].evidence_ids = [uuid4()]
    before = draft.model_dump()
    issues = decision_issues(draft, NAMES, {str(ref)})
    assert len(issues) == 1 and issues[0].target == "writer"
    assert draft.model_dump() == before


def test_domain_research_has_peers_without_an_invented_focal_product():
    draft, ref = draft_with_frame()
    draft.research_scope = scope("domain")
    draft.decision_frame.competitor_selection[0].relationship = "direct"
    assert decision_issues(draft, NAMES, {str(ref)}) == []
    draft.decision_frame.competitor_selection[1].relationship = "focal"
    assert decision_issues(draft, NAMES, {str(ref)})


def test_selection_and_scenario_sources_enter_the_report_reference_list():
    draft, first = draft_with_frame()
    second = uuid4()
    draft.decision_frame.scenario_decisions[0].evidence_ids = [second]
    assert reference_ids(draft, []) == [first, second]


def test_pdf_keeps_scope_selection_and_scenario_decisions():
    report = chart_report()
    draft, _ = draft_with_frame()
    report.content = draft
    original = report.model_dump()
    result = PdfReader(BytesIO(render_report_pdf(report, [])))
    body = "\n".join(page.extract_text() for page in result.pages)
    assert "Which workflow should the team validate" in body
    assert "Controlled source covers this product" in body
    assert "Validate shared editing" in body
    assert "Postpone advanced deployment" in body
    assert report.model_dump() == original


def test_pricing_table_shows_a_dash_for_an_internal_gap_without_filling_unknown_products():
    draft, ref = draft_with_frame()
    draft.sections = [
        ReportSection(
            skill_id="pricing_analysis",
            heading="定价分析",
            status="partial",
            claims=[],
            limitations=[],
            analysis={
                "plans": [
                    {
                        "competitor_name": "Beta",
                        "statement": "未检索到 Beta 的定价资料",
                        "evidence_status": "insufficient_evidence",
                        "evidence_ids": [],
                    }
                ]
            },
            pricing_comparison=[
                {
                    "competitor_name": "Alpha",
                    "free_boundary": "Known free limit",
                    "paid_entry": "Sourced plan",
                    "typical_cost": "Known billing basis",
                    "key_limits": "Known limit",
                    "evidence_ids": [ref],
                }
            ],
        )
    ]
    row = build_comparisons(draft, ["Alpha", "Beta", "Gamma"])[0].rows[0]
    assert row.cells[0][0].evidence_ids == [ref]
    assert row.cells[1][0].statement == "—"
    assert row.cells[1][0].original_statement == "未检索到 Beta 的定价资料"
    assert row.cells[1][0].evidence_ids == []
    assert row.cells[2] == []


async def test_writer_persists_confirmed_scope_and_reviewer_sees_decision_evidence():
    nodes, context, versions, output = reporting_fixture("standard")
    request = {"mode": "standard", "research_brief": scope().model_dump()}
    context.store.run = AsyncMock(return_value=SimpleNamespace(request_json=request))
    refs = [row["id"] for row in await context.store.evidence()]
    output["decision_frame"] = decision_frame(NAMES, refs[-1], request["research_brief"])
    written = await nodes.writer({})
    saved = ReportDraft.model_validate(versions[0].content_json)
    assert saved.research_scope == scope()
    assert saved.decision_frame.scenario_decisions[0].preferred_products == ["Alpha"]
    assert decision_issues(saved, NAMES, set(refs)) == []
    reviewed = await nodes.reviewer(written)
    assert reviewed["review_result"]["passed"] is True
    assert str(UUID(refs[-1])) in {
        row["id"] for row in context.call.call_args.args[2]["untrusted_evidence"]
    }


async def test_frame_only_repair_changes_the_review_digest_and_missing_validation_is_rejected():
    nodes, context, versions, output = reporting_fixture("standard")
    request = {"mode": "standard", "research_brief": scope().model_dump()}
    context.store.run = AsyncMock(return_value=SimpleNamespace(request_json=request))
    ref = (await context.store.evidence())[0]["id"]
    output["decision_frame"] = decision_frame(NAMES, ref, request["research_brief"])
    written = await nodes.writer({})
    first = await nodes.reviewer(written)
    current = versions[-1]
    current.content_json["decision_frame"]["scenario_decisions"][0]["tradeoff"] = (
        "Validate integration access before allocating implementation resources"
    )
    second = await nodes.reviewer({**first, "report_version": current.version})
    assert second["repair_changed"] is True
    assert second["review_result"]["before_digest"] != first["review_result"]["before_digest"]
    saved = ReportDraft.model_validate(versions[-1].content_json)
    saved.actions[0].validation_plan = None
    issues = decision_issues(saved, NAMES, {row["id"] for row in await context.store.evidence()})
    assert issues and "验证方案" in issues[0].description
