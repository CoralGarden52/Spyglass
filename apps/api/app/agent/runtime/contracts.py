from collections.abc import Awaitable, Callable
from datetime import datetime
from math import isclose
from typing import Annotated, Any, Literal, Protocol, Self
from uuid import UUID

from pydantic import Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from app.agent.skills.contracts import Contract

Role = Literal["planner", "collector", "normalizer", "analyst", "writer", "reviewer"]
Target = Literal["collector", "analyst", "writer"]
ROLE_TOKEN_BUDGETS: dict[Role, int] = {
    "planner": 2000,
    "collector": 3000,
    "normalizer": 6000,
    "analyst": 6000,
    "writer": 8000,
    "reviewer": 4000,
}


class ModelInput(Contract):
    role: Role
    prompt_version: str = "research-v1"
    instructions: str
    context: dict[str, Any]
    output_schema: dict[str, Any]
    max_tokens: int = Field(
        default_factory=lambda data: ROLE_TOKEN_BUDGETS[data["role"]], ge=100, le=12000
    )
    on_delta: SkipJsonSchema[Callable[[str], Awaitable[None]] | None] = Field(
        default=None, exclude=True, repr=False
    )


class ModelReply(Contract):
    data: dict[str, Any]
    model: str
    usage: dict[str, int] | None = None


class ModelProvider(Protocol):
    async def generate(self, call: ModelInput) -> ModelReply: ...


class ResearchPlan(Contract):
    intent: Literal["research", "greeting"] = "research"
    competitor_names: list[str] = Field(max_length=6)
    scope: str = Field(min_length=1, max_length=2000)
    reply: str | None = Field(default=None, min_length=1, max_length=600)

    @model_validator(mode="after")
    def validate_intent(self) -> Self:
        if self.intent == "greeting":
            if self.competitor_names or self.reply is None or not self.reply.strip():
                raise ValueError("greeting_requires_reply_and_no_competitors")
        elif not self.competitor_names or self.reply is not None:
            raise ValueError("research_requires_competitors_and_no_conversation_reply")
        return self


class SearchTask(Contract):
    query: str = Field(min_length=1, max_length=128, pattern=r"\S")
    category: Literal["product", "pricing", "review", "market"]
    competitor_name: str | None = Field(default=None, max_length=200)
    search_index: int = Field(default=0, ge=0, le=4)


class CollectionPlan(Contract):
    searches: list[SearchTask] = Field(max_length=120)


class ProfileDraft(Contract):
    name: str = Field(min_length=1, max_length=200)
    evidence_ids: list[UUID]
    # Unknown websites must remain null; do not infer from product names.
    website: str | None = None


class ReviewDraft(Contract):
    competitor_name: str
    evidence_id: UUID
    quote: str = Field(min_length=5, max_length=2000)
    source_platform: str
    published_at: datetime | None = None
    language: str = "unknown"


class NormalizedBundle(Contract):
    profiles: list[ProfileDraft]
    reviews: list[ReviewDraft]
    limitations: list[str]


class Issue(Contract):
    type: Literal[
        "missing_evidence", "unsupported_claim", "contradiction", "schema_error", "outdated_source"
    ]
    severity: Literal["error", "warning"] = "error"
    target: Target
    skill_id: str | None = None
    claim_id: UUID | None = None
    evidence_id: UUID | None = None
    description: str = Field(min_length=1, max_length=1000)
    repair_request: str = Field(min_length=1, max_length=1000)


class ReviewVerdict(Contract):
    passed: bool
    issues: list[Issue] = Field(max_length=6)


class ReviewResult(ReviewVerdict):
    # Runtime merges deterministic validation with the bounded model verdict.
    issues: list[Issue]
    schema_version: Literal[1] = 1
    next_target: Target | None
    review_count: int
    status: Literal["passed", "repair", "needs_review"]
    before_digest: str


class ReportParagraph(Contract):
    statement: str = Field(
        min_length=1,
        max_length=3000,
        pattern=r"\S",
        description="解释表格之外的差异原因、使用场景和商业影响的一段连贯正文。",
    )
    evidence_ids: list[UUID] = Field(min_length=1)


class PricingComparison(Contract):
    competitor_name: str = Field(min_length=1, max_length=200)
    free_boundary: str = Field(min_length=1, max_length=600)
    paid_entry: str = Field(min_length=1, max_length=600)
    typical_cost: str = Field(min_length=1, max_length=800)
    key_limits: str = Field(min_length=1, max_length=600)
    evidence_ids: list[UUID] = Field(min_length=1)


class ReportAction(Contract):
    priority: Literal["P0", "P1", "P2"]
    target_user: str = Field(min_length=1, max_length=400)
    problem: str = Field(min_length=1, max_length=600)
    action: str = Field(min_length=1, max_length=800)
    expected_impact: str = Field(min_length=1, max_length=600)
    success_metric: str = Field(min_length=1, max_length=600)
    tradeoff: str = Field(min_length=1, max_length=600)
    evidence_ids: list[UUID] = Field(min_length=1)


class CompetitiveScore(Contract):
    score: float | None = Field(default=None, ge=0, le=5, allow_inf_nan=False, strict=True)
    evidence_ids: list[UUID] = Field(default_factory=list)
    explanation: str = Field(min_length=1, max_length=1000, pattern=r"\S")

    @model_validator(mode="after")
    def require_score_basis(self) -> Self:
        if self.score is not None and not self.evidence_ids:
            raise ValueError("competitive_score_requires_evidence")
        if self.score is None and "证据不足" not in self.explanation:
            raise ValueError("unscored_cell_requires_insufficient_evidence_explanation")
        return self


class CompetitiveAssessment(Contract):
    dimensions: list[str] = Field(min_length=1, max_length=10)
    scores: dict[str, dict[str, CompetitiveScore]]
    weights: dict[str, Annotated[float, Field(ge=0, le=1, allow_inf_nan=False, strict=True)]]
    methodology: str = Field(min_length=1, max_length=4000, pattern=r"\S")

    @model_validator(mode="after")
    def require_comparable_matrix(self) -> Self:
        dimensions = set(self.dimensions)
        if len(dimensions) != len(self.dimensions) or any(not d.strip() for d in dimensions):
            raise ValueError("competitive_dimensions_must_be_distinct_and_nonempty")
        if set(self.scores) != dimensions or set(self.weights) != dimensions:
            raise ValueError("competitive_matrix_and_weights_must_cover_dimensions")
        if not isclose(sum(self.weights.values()), 1, rel_tol=0, abs_tol=1e-6):
            raise ValueError("competitive_weights_must_sum_to_one")
        products = set(self.scores[self.dimensions[0]])
        if not 1 <= len(products) <= 6 or any(not name.strip() for name in products):
            raise ValueError("competitive_matrix_requires_named_products")
        if any(set(row) != products for row in self.scores.values()):
            raise ValueError("competitive_matrix_must_compare_the_same_products")
        return self


class SectionPlan(Contract):
    skill_id: str
    claim_ids: list[UUID]
    narrative: list[ReportParagraph] = Field(default_factory=list, max_length=4)
    pricing_comparison: list[PricingComparison] = Field(default_factory=list, max_length=6)


class WritingPlan(Contract):
    title: str = Field(min_length=1, max_length=200)
    sections: list[SectionPlan] = Field(min_length=4, max_length=7)
    executive_summary: ReportParagraph | None = None
    key_findings: list[ReportParagraph] = Field(default_factory=list, max_length=3)
    actions: list[ReportAction] = Field(default_factory=list, max_length=3)
    competitive_assessment: CompetitiveAssessment | None = None


class OutlineSection(Contract):
    skill_id: str
    narrative: list[ReportParagraph] = Field(
        max_length=4, description="有相关证据时写 1–3 段正文；无相关证据时返回 []。"
    )
    pricing_comparison: list[PricingComparison] = Field(default_factory=list, max_length=6)


class WritingOutline(Contract):
    title: str = Field(min_length=1, max_length=200)
    sections: list[OutlineSection] = Field(min_length=4, max_length=7)
    executive_summary: ReportParagraph | None
    key_findings: list[ReportParagraph] = Field(max_length=3)
    actions: list[ReportAction] = Field(max_length=3)
    competitive_assessment: CompetitiveAssessment | None = None


class ReportClaim(Contract):
    id: UUID
    statement: str
    status: str
    evidence_ids: list[UUID]


class ReportSection(Contract):
    skill_id: str
    heading: str
    status: str
    claims: list[ReportClaim]
    analysis: dict[str, Any]
    limitations: list[str]
    narrative: list[ReportParagraph] = Field(default_factory=list, max_length=4)
    pricing_comparison: list[PricingComparison] = Field(default_factory=list, max_length=6)


class ReportDraft(Contract):
    schema_version: Literal[1] = 1
    title: str
    status: Literal["partial", "complete", "needs_review"]
    sections: list[ReportSection]
    limitations: list[str]
    sentiment_summary: dict[str, Any]
    executive_summary: ReportParagraph | None = None
    key_findings: list[ReportParagraph] = Field(default_factory=list, max_length=3)
    actions: list[ReportAction] = Field(default_factory=list, max_length=3)
    competitive_assessment: CompetitiveAssessment | None = None
