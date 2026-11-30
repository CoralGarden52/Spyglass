"""Isolated report contracts and quality handoffs; no external research or model calls."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.agent.agents.prompts import REVIEWER, WRITER
from app.agent.agents.reporting import ReportingNodes
from app.agent.runtime.contracts import (
    AssessmentOutline,
    CompetitiveAssessment,
    ReportDraft,
    WritingOutline,
    WritingPlan,
)
from app.infrastructure.database.knowledge import ReportVersion, ResearchPlanRecord
from app.infrastructure.providers.chat import ProviderError
from tests.runtime_fixtures import competitive_assessment, report_synthesis

KEYS = ["product_capability", "pricing_analysis", "user_sentiment", "swot_analysis"]
NAMES = ["Alpha", "Beta"]


def reporting_fixture(mode):
    ref, score_ref = str(uuid4()), str(uuid4())
    versions = []
    output = {
        "title": "CONTROLLED SYNTHETIC REPORT",
        **report_synthesis(ref),
        "sections": [{"skill_id": key, "narrative": []} for key in KEYS],
        "competitive_assessment": competitive_assessment(NAMES, score_ref)
        if mode != "quick"
        else None,
    }

    async def save(draft, count):
        versions.append(
            SimpleNamespace(version=len(versions) + 1, content_json=draft.model_dump(mode="json"))
        )
        return uuid4()

    async def rows(model):
        if model is ResearchPlanRecord:
            return [SimpleNamespace(payload={"competitor_names": NAMES})]
        return versions if model is ReportVersion else []

    async def call(role, instructions, context, schema, **kwargs):
        if schema.__name__ == "EvidenceRouting":
            return {"checks": []}
        return deepcopy(output) if role == "writer" else {"passed": True, "issues": []}

    store = SimpleNamespace(
        artifacts=AsyncMock(
            return_value={key: SimpleNamespace(status="complete", payload={}) for key in KEYS}
        ),
        claims=AsyncMock(return_value=[]),
        run=AsyncMock(return_value=SimpleNamespace(request_json={"mode": mode})),
        evidence=AsyncMock(
            return_value=[
                {"id": ref, "excerpt": "CONTROLLED source for the report synthesis"},
                {"id": score_ref, "excerpt": "CONTROLLED source for comparative ratings only"},
            ]
        ),
        rows=AsyncMock(side_effect=rows),
        save_report=AsyncMock(side_effect=save),
        review=AsyncMock(),
    )
    context = SimpleNamespace(
        store=store,
        definitions={key: {"kind": "core", "manifest": {"name": key}} for key in KEYS},
        call=AsyncMock(side_effect=call),
    )
    return ReportingNodes(context, 2), context, versions, output


def test_assessment_field_is_identical_and_optional_in_all_three_contracts():
    models = [WritingOutline, WritingPlan, ReportDraft]
    schemas = [model.model_json_schema() for model in models]
    assert all(
        schema["properties"]["competitive_assessment"]
        == schemas[0]["properties"]["competitive_assessment"]
        for schema in schemas
    )
    for schema in schemas:
        assert "competitive_assessment" not in schema["required"]
        assert (
            schema["$defs"]["CompetitiveAssessment"] == schemas[0]["$defs"]["CompetitiveAssessment"]
        )
    legacy = {
        "title": "Old report",
        "sections": [{"skill_id": key, "narrative": []} for key in KEYS],
        "executive_summary": None,
        "key_findings": [],
        "actions": [],
    }
    assert WritingOutline.model_validate(legacy).competitive_assessment is None
    legacy["sections"] = [{"skill_id": key, "claim_ids": []} for key in KEYS]
    assert WritingPlan.model_validate(legacy).competitive_assessment is None
    old = ReportDraft.model_validate(
        {
            "title": "Old report",
            "status": "partial",
            "sections": [],
            "limitations": [],
            "sentiment_summary": {},
        }
    )
    assert old.competitive_assessment is None and old.schema_version == 1


@pytest.mark.parametrize(
    "defect",
    [
        "no_evidence",
        "negative",
        "too_large",
        "nan",
        "infinity",
        "string_score",
        "unexplained_null",
        "duplicate_dimension",
        "missing_dimension",
        "missing_product",
        "missing_weight",
        "negative_weight",
        "bad_total",
        "nan_weight",
        "empty_methodology",
    ],
)
def test_invalid_rating_matrix_is_rejected_by_the_shared_contract(defect):
    matrix = competitive_assessment(NAMES, str(uuid4()))
    cell = matrix["scores"]["产品能力"]["Alpha"]
    if defect == "no_evidence":
        cell["evidence_ids"] = []
    elif defect in {"negative", "too_large", "nan", "infinity", "string_score"}:
        cell["score"] = {
            "negative": -1,
            "too_large": 6,
            "nan": float("nan"),
            "infinity": float("inf"),
            "string_score": "3",
        }[defect]
    elif defect == "unexplained_null":
        cell["score"] = None
    elif defect == "duplicate_dimension":
        matrix["dimensions"].append("产品能力")
    elif defect == "missing_dimension":
        del matrix["scores"]["定价"]
    elif defect == "missing_product":
        del matrix["scores"]["定价"]["Beta"]
    elif defect == "missing_weight":
        del matrix["weights"]["定价"]
    elif defect == "negative_weight":
        matrix["weights"] = {"产品能力": -0.1, "定价": 1.1}
    elif defect == "bad_total":
        matrix["weights"]["定价"] = 0.3
    elif defect == "nan_weight":
        matrix["weights"]["定价"] = float("nan")
    else:
        matrix["methodology"] = " "
    with pytest.raises(ValidationError):
        CompetitiveAssessment.model_validate(matrix)


@pytest.mark.parametrize("mode", ["quick", "standard", "deep"])
async def test_writer_to_reviewer_preserves_mode_and_grounded_assessment(mode):
    nodes, context, versions, output = reporting_fixture(mode)
    written = await nodes.writer({})
    assert written["writer_error"] is None
    draft = ReportDraft.model_validate(versions[0].content_json)
    assert context.call.call_args.args[2]["mode"] == mode
    if mode == "quick":
        assert draft.competitive_assessment is None
    else:
        assert (
            draft.competitive_assessment.model_dump(mode="json") == output["competitive_assessment"]
        )
        assert all(
            cell.evidence_ids and cell.explanation and cell.score == 3
            for row in draft.competitive_assessment.scores.values()
            for cell in row.values()
        )
    reviewed = await nodes.reviewer(written)
    assert reviewed["review_result"]["passed"] is True
    review_input = next(
        call.args[2] for call in reversed(context.call.call_args_list) if call.args[1] == REVIEWER
    )
    assert review_input["mode"] == mode and review_input["request"] == {"mode": mode}
    if mode != "quick":
        assert review_input["competitor_names"] == NAMES
        assert review_input["untrusted_evidence"] == await context.store.evidence()


async def test_quick_writer_rejects_a_matrix_instead_of_saving_ratings():
    nodes, _, versions, output = reporting_fixture("quick")
    output["competitive_assessment"] = competitive_assessment(NAMES, str(uuid4()))
    result = await nodes.writer({})
    assert result["writer_error"] == "schema_error:writer_assessment"
    assert versions[0].content_json["competitive_assessment"] is None


@pytest.mark.parametrize("failure", [False, True])
async def test_separate_model_assessment_keeps_the_report_summary_when_scoring_fails(failure):
    nodes, context, versions, output = reporting_fixture("standard")
    output["competitive_assessment"] = None
    evidence = await context.store.evidence()

    async def call(role, instructions, payload, schema, **kwargs):
        if schema is AssessmentOutline:
            assert payload["competitor_names"] == NAMES
            assert payload["untrusted_evidence"] == evidence
            if failure:
                raise ProviderError("model_timeout")
            dimensions = ["产品能力", "协作", "集成"]
            return {
                "dimensions": dimensions,
                "weights": dict(zip(dimensions, [0.4, 0.3, 0.3], strict=True)),
                "scores": [
                    {
                        "dimension": dimension,
                        "competitor_name": name,
                        "score": 3,
                        "evidence_ids": [evidence[0]["id"]],
                        "explanation": "Qualitative workflow evidence supports an adequate rating",
                    }
                    for dimension in dimensions
                    for name in NAMES
                ],
                "methodology": "Controlled qualitative analytical assessment",
            }
        return deepcopy(output)

    context.call.side_effect = call
    result = await nodes.writer({})
    draft = ReportDraft.model_validate(versions[0].content_json)
    assert draft.executive_summary.statement == output["executive_summary"]["statement"]
    assert len(draft.key_findings) == 3
    assert context.call.await_count == 2
    if failure:
        assert result["writer_error"] == "schema_error:writer_assessment"
        assert draft.competitive_assessment is None
    else:
        assert result["writer_error"] is None
        assert draft.competitive_assessment.scores["产品能力"]["Alpha"].score == 3


@pytest.mark.parametrize("defect", ["foreign_evidence", "unselected_product"])
async def test_writer_rejects_ungrounded_or_unselected_competitive_cells(defect):
    nodes, _, versions, output = reporting_fixture("standard")
    matrix = output["competitive_assessment"]
    if defect == "foreign_evidence":
        matrix["scores"]["产品能力"]["Alpha"]["evidence_ids"] = [str(uuid4())]
    else:
        for row in matrix["scores"].values():
            row["Unselected"] = row.pop("Beta")
    result = await nodes.writer({})
    assert result["writer_error"] == "schema_error:writer_assessment"
    assert versions[0].content_json["competitive_assessment"] is None


@pytest.mark.parametrize("mode", ["standard", "deep"])
async def test_missing_evidence_is_unscored_not_zero_or_fabricated(mode):
    nodes, _, versions, output = reporting_fixture(mode)
    output["competitive_assessment"] = competitive_assessment(NAMES, None)
    written = await nodes.writer({})
    assert written["writer_error"] is None
    assert all(
        cell["score"] is None and cell["evidence_ids"] == [] and "证据不足" in cell["explanation"]
        for row in versions[0].content_json["competitive_assessment"]["scores"].values()
        for cell in row.values()
    )
    assert (await nodes.reviewer(written))["review_result"]["passed"] is True


@pytest.mark.parametrize("score", [0, 5])
def test_supported_scale_endpoints_are_valid_scores(score):
    matrix = competitive_assessment(NAMES, str(uuid4()))
    matrix["scores"]["产品能力"]["Alpha"]["score"] = score
    assert CompetitiveAssessment.model_validate(matrix).scores["产品能力"]["Alpha"].score == score


async def test_invalid_persisted_matrix_cannot_pass_or_loop_when_unchanged():
    nodes, _, versions, _ = reporting_fixture("standard")
    written = await nodes.writer({})
    versions[0].content_json["competitive_assessment"]["weights"] = {}
    first = await nodes.reviewer(written)
    assert first["review_result"]["status"] == "repair"
    unchanged = await nodes.reviewer({**written, **first})
    assert unchanged["review_result"]["status"] == "needs_review"
    assert unchanged["review_result"]["passed"] is False
    assert versions[0].content_json["competitive_assessment"]["weights"] == {}
    assert versions[-1].content_json["status"] == "needs_review"


@pytest.mark.parametrize(
    "defect",
    [
        "missing",
        "quick_matrix",
        "foreign_evidence",
        "unselected_product",
        "missing_product",
        "missing_weight",
        "no_basis",
        "empty_methodology",
        "duplicate_prose",
    ],
)
async def test_deterministic_reviewer_rejects_defects_even_if_model_passes(defect):
    nodes, context, versions, output = reporting_fixture("standard")
    written = await nodes.writer({})
    content = versions[0].content_json
    matrix = content["competitive_assessment"]
    if defect == "missing":
        content.pop("competitive_assessment")
    elif defect == "quick_matrix":
        context.store.run.return_value.request_json["mode"] = "quick"
    elif defect == "foreign_evidence":
        matrix["scores"]["产品能力"]["Alpha"]["evidence_ids"] = [str(uuid4())]
    elif defect == "unselected_product":
        for row in matrix["scores"].values():
            row["Other"] = row.pop("Beta")
    elif defect == "missing_product":
        for row in matrix["scores"].values():
            row.pop("Beta")
    elif defect == "missing_weight":
        matrix["weights"] = {}
    elif defect == "no_basis":
        matrix["scores"]["产品能力"]["Alpha"]["evidence_ids"] = []
    elif defect == "empty_methodology":
        matrix["methodology"] = ""
    else:
        paragraph = deepcopy(output["key_findings"][0])
        content["sections"][0]["narrative"] = [paragraph]
        content["sections"][1]["narrative"] = [
            {**paragraph, "statement": " " + paragraph["statement"]}
        ]
    result = (await nodes.reviewer(written))["review_result"]
    assert result["passed"] is False
    assert result["next_target"] == "writer" and result["status"] == "repair"
    assert result["issues"][0]["type"] == (
        "missing_evidence" if defect == "foreign_evidence" else "schema_error"
    )


@pytest.mark.parametrize("changed", ["score", "weight", "explanation", "methodology", "evidence"])
async def test_matrix_only_repairs_are_real_content_changes(changed):
    nodes, context, versions, _ = reporting_fixture("deep")
    written = await nodes.writer({})
    first = await nodes.reviewer(written)
    repaired = deepcopy(versions[0].content_json)
    matrix = repaired["competitive_assessment"]
    cell = matrix["scores"]["产品能力"]["Alpha"]
    if changed == "score":
        cell["score"] = 4
    elif changed == "weight":
        matrix["weights"] = {"产品能力": 0.5, "定价": 0.5}
    elif changed == "explanation":
        cell["explanation"] = "Revised fixture explanation with an explicit rating anchor"
    elif changed == "methodology":
        matrix["methodology"] += " Scenario priority is clarified."
    else:
        cell["evidence_ids"] = [output["id"] for output in await context.store.evidence()]
    version = len(versions) + 1
    versions.append(SimpleNamespace(version=version, content_json=repaired))
    result = await nodes.reviewer({**first, "report_version": version})
    assert result["repair_changed"] is True and result["review_result"]["passed"] is True
    assert result["review_result"]["before_digest"] != first["review_result"]["before_digest"]


@pytest.mark.parametrize("defect", ["市场格局缺失", "深度专题缺失", "评分证据不支持", "未结论先行"])
async def test_semantic_template_issues_route_to_writer(defect):
    nodes, context, _, _ = reporting_fixture("deep")
    written = await nodes.writer({})
    verdict = {
        "passed": False,
        "issues": [
            {
                "type": "schema_error",
                "target": "writer",
                "description": defect,
                "repair_request": f"按模板修复：{defect}",
            }
        ],
    }

    async def review(role, instructions, payload, schema, **kwargs):
        return {"checks": []} if schema.__name__ == "EvidenceRouting" else verdict

    context.call.side_effect = review
    result = await nodes.reviewer(written)
    assert result["review_result"]["next_target"] == "writer"
    assert result["review_result"]["issues"][0]["description"] == defect
    assert any(call.args[1] == REVIEWER for call in context.call.call_args_list)


def test_role_prompts_cover_all_template_topics_without_changing_skill_structure():
    for prompt in [WRITER, REVIEWER]:
        for topic in [
            "执行摘要",
            "市场概况与竞争格局",
            "竞品定位与产品概况",
            "产品功能与用户体验对比",
            "定价与商业模式",
            "用户评价与需求分析",
            "SWOT 综合分析",
            "竞争结论与产品建议",
            "methodology",
            "market_trends",
            "user_personas",
            "growth_strategy",
            "competitive_moats",
            "multi_dimension_assessment",
            "competitive_dynamics",
            "industry_or_technology_deep_dive",
            "monetization_mechanism",
            "unmet_needs",
            "risk_scenarios",
            "action_roadmap_and_monitoring",
            "证据不足",
        ]:
            assert topic in prompt
