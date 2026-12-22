from datetime import date

import pytest
from pydantic import ValidationError

from app.agent.agents.queries import coverage_searches
from app.agent.runtime.contracts import CollectionPlan
from app.domain.research_brief import IntakeDraft, ResearchBrief


def brief(**updates) -> ResearchBrief:
    return ResearchBrief.model_validate(
        {
            "subject": "Trae",
            "domain": "AI 代码编辑器",
            "competitor_names": ["Trae", "Cursor", "Windsurf"],
            "dimensions": ["功能对比", "定价策略"],
            **updates,
        }
    )


@pytest.mark.parametrize(
    "updates",
    [
        {"competitor_names": ["Cursor"]},
        {"competitor_names": ["Trae", "trae"]},
        {"competitor_names": ["Trae", "A", "B", "C", "D", "E", "F"]},
        {"domain": "  "},
        {"dimensions": []},
    ],
)
def test_confirmed_scope_rejects_missing_subject_duplicates_and_over_six(updates):
    with pytest.raises(ValidationError):
        brief(**updates)


def test_subject_counts_toward_six_and_product_identity_stays_intact():
    selected = brief(competitor_names=["Trae", "Cursor", "Windsurf", "Claude Code", "A", "B"])
    assert len(selected.competitor_names) == 6
    assert "Claude Code" in selected.competitor_names


def test_domain_research_has_no_required_focal_product():
    selected = brief(
        scope_type="domain",
        subject="手机硬件领域的产品分析",
        domain="智能手机整机",
        competitor_names=["苹果 iPhone", "三星 Galaxy", "小米手机"],
    )
    assert selected.subject not in selected.competitor_names
    revised = ResearchBrief.model_validate(
        {**selected.model_dump(), "competitor_names": ["三星 Galaxy", "小米手机"]}
    )
    assert revised.competitor_names == ["三星 Galaxy", "小米手机"]


@pytest.mark.parametrize("names", [[], ["A", "a"], ["A", "B", "C", "D", "E", "F", "G"]])
def test_domain_research_still_requires_one_to_six_unique_products(names):
    with pytest.raises(ValidationError):
        brief(scope_type="domain", competitor_names=names)


def test_unspecified_report_filters_remain_general_and_unrestricted():
    selected = brief()
    assert selected.perspective == "通用／综合"
    assert selected.market == "不限"
    assert selected.target_user == "不限"
    assert selected.freshness == "不限时间"


def test_competitive_discovery_cannot_return_only_the_subject():
    with pytest.raises(ValidationError, match="comparison_requires_same_domain_competitors"):
        IntakeDraft(
            intent="research",
            comparison_requested=True,
            subject="Trae",
            domain="AI 编辑器",
            competitor_names=["Trae"],
            dimensions=["功能对比"],
        )


@pytest.mark.parametrize(
    "freshness,after",
    [
        ("优先最新（近一月）", "2026-10-27"),
        ("近一年即可", "2025-11-26"),
        ("不限时间", None),
    ],
)
def test_confirmed_scope_controls_all_products_context_and_search_recency(freshness, after):
    selected = brief(freshness=freshness, market="北美", target_user="开发者")
    tasks = coverage_searches(
        selected.competitor_names,
        CollectionPlan(
            searches=[
                {
                    "query": "Trae user reviews after:2099-01-01",
                    "category": "review",
                }
            ]
        ),
        "standard",
        "general_analysis",
        date(2026, 11, 26),
        brief=selected,
    )
    assert {task.competitor_name for task in tasks} == set(selected.competitor_names)
    assert len(tasks) == 36
    for task in tasks:
        assert "AI 代码编辑器" not in task.query
        assert "北美" in task.query and "开发者" in task.query
        assert len(task.query) <= 128
        assert "2099" not in task.query
        if task.category in {"review", "market"} and after:
            assert f"after:{after}" in task.query
        else:
            assert "after:" not in task.query
