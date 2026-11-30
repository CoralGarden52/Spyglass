from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.agent.agents.queries import coverage_searches
from app.agent.agents.reporting import comparison_issues
from app.agent.runtime.contracts import (
    AssessmentOutline,
    CompetitiveScore,
    ReportDraft,
    ReportSection,
)
from app.domain.research_brief import ResearchBrief


def test_queries_keep_the_confirmed_domain_as_context_without_adding_it_to_searches():
    from datetime import date

    scope = ResearchBrief(
        subject="Alpha",
        domain="企业协作与办公套件",
        competitor_names=["Alpha", "Beta"],
        dimensions=["功能对比"],
    )
    tasks = coverage_searches(
        scope.competitor_names, None, "deep", "ai_llm", date(2026, 11, 29), brief=scope
    )
    assert len(tasks) == 30
    assert all(scope.domain not in task.query and "AI software" not in task.query for task in tasks)
    assert {task.competitor_name for task in tasks} == {"Alpha", "Beta"}
    assert scope.domain == "企业协作与办公套件"


@pytest.mark.parametrize("explicit_gap", [False, True])
def test_sparse_comparison_requests_analysis_repair_but_accepts_an_explicit_data_gap(explicit_gap):
    feature = {
        "feature_name": "Shared workflow",
        "comparison_key": "任务覆盖",
        "competitor_name": "Alpha",
        "statement": "Alpha supports a shared workspace",
        "evidence_ids": [str(uuid4())],
        "evidence_status": "supported",
        "feature_status": "supported",
    }
    features = [feature]
    if explicit_gap:
        features.append(
            {
                **feature,
                "competitor_name": "Beta",
                "statement": "未检索到 Beta 的共享工作流说明",
                "feature_status": "not_found",
                "evidence_status": "insufficient_evidence",
                "evidence_ids": [],
            }
        )
    draft = ReportDraft(
        title="Controlled comparison",
        status="partial",
        sentiment_summary={},
        limitations=[],
        sections=[
            ReportSection(
                skill_id="product_capability",
                heading="产品能力",
                status="partial",
                claims=[],
                limitations=[],
                analysis={"features": features},
            )
        ],
    )
    issues = comparison_issues(draft, ["Alpha", "Beta"])
    if explicit_gap:
        assert issues == []
    else:
        assert len(issues) == 1
        assert issues[0].target == "analyst"
        assert issues[0].skill_id == "product_capability"
        assert "任务覆盖：Beta" in issues[0].description


def test_qualitative_evidence_can_support_an_analytical_score():
    evidence = SimpleNamespace(
        id=uuid4(), excerpt="The workspace supports joint editing and permission controls."
    )
    score = CompetitiveScore(
        score=4,
        evidence_ids=[evidence.id],
        explanation="共同编辑和权限控制覆盖团队协作任务，因此模型在协作能力维度评为强。",
    )
    assert not any(char.isdigit() for char in evidence.excerpt)
    assert score.score == 4
    assert score.evidence_ids == [evidence.id]


@pytest.mark.parametrize("defect", ["duplicate", "missing_product"])
def test_flat_assessment_rejects_duplicate_or_incomplete_product_ratings(defect):
    dimensions = ["协作", "集成", "管理"]
    scores = [
        {
            "dimension": dimension,
            "competitor_name": name,
            "score": 3,
            "evidence_ids": [str(uuid4())],
            "explanation": "Qualitative evidence supports this rating",
        }
        for dimension in dimensions
        for name in ["Alpha", "Beta"]
    ]
    if defect == "duplicate":
        scores.append(scores[0].copy())
    else:
        scores.pop()
    with pytest.raises(ValidationError):
        AssessmentOutline.model_validate(
            {
                "dimensions": dimensions,
                "scores": scores,
                "weights": dict(zip(dimensions, [0.4, 0.3, 0.3], strict=True)),
                "methodology": "Controlled qualitative scoring",
            }
        )
