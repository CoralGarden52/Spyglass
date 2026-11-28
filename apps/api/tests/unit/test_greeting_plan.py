import pytest
from pydantic import ValidationError

from app.agent.runtime.contracts import ResearchPlan


@pytest.mark.parametrize(
    "data",
    [
        {"competitor_names": [], "scope": "Research must name products"},
        {"intent": "greeting", "competitor_names": ["你好"], "scope": "Greeting", "reply": "你好"},
        {"intent": "greeting", "competitor_names": [], "scope": "Greeting"},
        {"intent": "greeting", "competitor_names": [], "scope": "Greeting", "reply": "  "},
        {"competitor_names": ["Alpha"], "scope": "Research", "reply": "你好"},
    ],
)
def test_plan_rejects_missing_targets_and_mixed_greeting_research_outputs(data):
    with pytest.raises(ValidationError):
        ResearchPlan.model_validate(data)


def test_existing_research_plan_remains_compatible():
    plan = ResearchPlan(competitor_names=["Alpha"], scope="Pricing comparison")
    assert plan.intent == "research"
    assert plan.reply is None
