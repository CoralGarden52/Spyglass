from collections.abc import Awaitable, Callable
from datetime import datetime
from math import isclose
from typing import Annotated, Any, Literal, Protocol, Self
from uuid import UUID

from pydantic import ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from app.agent.skills.contracts import Contract
from app.domain.research_brief import ResearchBrief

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
EVIDENCE_TOKEN_BUDGETS: dict[Role, int] = {
    "planner": 4000,
    "collector": 6000,
    "normalizer": 32000,
    "analyst": 24000,
    "writer": 24000,
    "reviewer": 24000,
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


class EvidenceGap(Contract):
    competitor_name: str = Field(min_length=1, max_length=200, pattern=r"\S")
    category: Literal["product", "pricing", "review", "market"]
    missing_information: str = Field(min_length=1, max_length=500, pattern=r"\S")


class GapSearch(Contract):
    gap_id: str = Field(min_length=1, max_length=80)
    query: str = Field(min_length=1, max_length=128, pattern=r"\S")


class GapCollectionPlan(Contract):
    searches: list[GapSearch] = Field(max_length=6)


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
    source_kind: Literal[
        "individual_review", "user_post", "article", "marketing", "aggregate", "unknown"
    ] = "unknown"
    context_quote: str | None = Field(
        default=None,
        min_length=5,
        max_length=3000,
        description="包含原文 quote 及产品/作者归属的连续上下文；不得拼接不同用户。",
    )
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
    search_gap: EvidenceGap | None = None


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
    model_config = ConfigDict(extra="ignore")

    heading: str | None = Field(
        default=None,
        min_length=1,
        max_length=120,
        pattern=r"\S",
        description="可选小节标题，用于长报告按主题分段。",
    )
    statement: str = Field(
        min_length=1,
        max_length=4000,
        pattern=r"\S",
        description="充分结合网页正文证据的连贯深度分析段落，含现象、机理、对比与商业判断。",
    )
    evidence_ids: list[UUID] = Field(min_length=1)


class PricingComparison(Contract):
    model_config = ConfigDict(extra="ignore")

    competitor_name: str = Field(min_length=1, max_length=200)
    free_boundary: str = Field(min_length=1, max_length=600)
    paid_entry: str = Field(min_length=1, max_length=600)
    typical_cost: str = Field(min_length=1, max_length=800)
    key_limits: str = Field(min_length=1, max_length=600)
    evidence_ids: list[UUID] = Field(min_length=1)


class ReportAction(Contract):
    model_config = ConfigDict(extra="ignore")

    priority: Literal["P0", "P1", "P2"]
    target_user: str = Field(min_length=1, max_length=400)
    problem: str = Field(min_length=1, max_length=600)
    action: str = Field(min_length=1, max_length=800)
    expected_impact: str = Field(min_length=1, max_length=600)
    success_metric: str = Field(min_length=1, max_length=600)
    tradeoff: str = Field(min_length=1, max_length=600)
    evidence_ids: list[UUID] = Field(min_length=1)
    owner_role: str | None = Field(default=None, min_length=1, max_length=200, pattern=r"\S")
    time_horizon: str | None = Field(default=None, min_length=1, max_length=200, pattern=r"\S")
    validation_plan: str | None = Field(default=None, min_length=1, max_length=800, pattern=r"\S")


class CompetitorSelection(Contract):
    model_config = ConfigDict(extra="ignore")

    competitor_name: str = Field(min_length=1, max_length=200)
    relationship: Literal["focal", "direct", "indirect", "substitute"]
    rationale: str = Field(min_length=1, max_length=600, pattern=r"\S")
    evidence_ids: list[UUID] = Field(min_length=1)


class ScenarioDecision(Contract):
    model_config = ConfigDict(extra="ignore")

    scenario: str = Field(min_length=1, max_length=200, pattern=r"\S")
    target_user: str = Field(min_length=1, max_length=300, pattern=r"\S")
    preferred_products: list[str] = Field(min_length=1, max_length=6)
    rationale: str = Field(min_length=1, max_length=800, pattern=r"\S")
    tradeoff: str = Field(min_length=1, max_length=600, pattern=r"\S")
    evidence_ids: list[UUID] = Field(min_length=1)


class DecisionFrame(Contract):
    model_config = ConfigDict(extra="ignore")

    research_question: str = Field(min_length=1, max_length=600, pattern=r"\S")
    comparison_basis: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    competitor_selection: list[CompetitorSelection] = Field(min_length=1, max_length=6)
    scenario_decisions: list[ScenarioDecision] = Field(min_length=1, max_length=3)

    @property
    def evidence_ids(self) -> list[UUID]:
        return [ref for item in self.competitor_selection for ref in item.evidence_ids] + [
            ref for item in self.scenario_decisions for ref in item.evidence_ids
        ]


class CompetitiveScore(Contract):
    score: float | None = Field(
        default=None,
        ge=0,
        le=5,
        allow_inf_nan=False,
        strict=True,
        description="模型基于定性检索证据评定的 0–5 分；来源无需数字评分，无相关依据时为 null。",
    )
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


class AssessmentRating(CompetitiveScore):
    model_config = ConfigDict(extra="ignore")

    dimension: str = Field(min_length=1)
    competitor_name: str = Field(min_length=1)


class AssessmentOutline(Contract):
    """Flat model handoff; the persisted assessment keeps its existing matrix shape."""

    model_config = ConfigDict(extra="ignore")

    dimensions: list[str] = Field(min_length=3, max_length=5)
    scores: list[AssessmentRating] = Field(min_length=3, max_length=30)
    weights: dict[str, Annotated[float, Field(ge=0, le=1, allow_inf_nan=False, strict=True)]]
    methodology: str = Field(min_length=1, max_length=4000, pattern=r"\S")

    def as_assessment(self) -> CompetitiveAssessment:
        scores: dict[str, dict[str, CompetitiveScore]] = {}
        for item in self.scores:
            row = scores.setdefault(item.dimension, {})
            if item.competitor_name in row:
                raise ValueError("duplicate_competitive_rating")
            row[item.competitor_name] = CompetitiveScore(
                score=item.score, evidence_ids=item.evidence_ids, explanation=item.explanation
            )
        return CompetitiveAssessment(
            dimensions=self.dimensions,
            scores=scores,
            weights=self.weights,
            methodology=self.methodology,
        )

    @model_validator(mode="after")
    def require_complete_matrix(self) -> Self:
        self.as_assessment()
        return self


class SectionPlan(Contract):
    skill_id: str
    claim_ids: list[UUID]
    narrative: list[ReportParagraph] = Field(default_factory=list, max_length=10)
    pricing_comparison: list[PricingComparison] = Field(default_factory=list, max_length=6)


class WritingPlan(Contract):
    title: str = Field(min_length=1, max_length=200)
    sections: list[SectionPlan] = Field(min_length=4, max_length=7)
    executive_summary: ReportParagraph | None = None
    key_findings: list[ReportParagraph] = Field(default_factory=list, max_length=3)
    actions: list[ReportAction] = Field(default_factory=list, max_length=3)
    competitive_assessment: CompetitiveAssessment | None = None
    decision_frame: DecisionFrame | None = None


class OutlineSection(Contract):
    model_config = ConfigDict(extra="ignore")

    @model_validator(mode="before")
    @classmethod
    def reject_claim_selection(cls, value: Any) -> Any:
        if isinstance(value, dict) and "claim_ids" in value:
            raise ValueError("writer_cannot_select_or_omit_persisted_claims")
        return value

    skill_id: str
    narrative: list[ReportParagraph] = Field(
        max_length=10,
        description=(
            "每章先写 1 段 60–120 字核心导语（详细多段正文将在后续分章节步骤生成）；"
            "无相关证据时返回 []。"
        ),
    )
    pricing_comparison: list[PricingComparison] = Field(default_factory=list, max_length=6)


class SectionNarrativeOutline(Contract):
    """Per-section deep prose handoff inspired by VerdaAI-Investigator."""

    model_config = ConfigDict(extra="ignore")

    skill_id: str
    narrative: list[ReportParagraph] = Field(
        max_length=10, description="围绕本节主题基于网页正文证据撰写 3–6 段连贯深度分析。"
    )


class WritingOutline(Contract):
    model_config = ConfigDict(extra="ignore")

    title: str = Field(min_length=1, max_length=200)
    sections: list[OutlineSection] = Field(min_length=4, max_length=7)
    executive_summary: ReportParagraph | None
    key_findings: list[ReportParagraph] = Field(max_length=3)
    actions: list[ReportAction] = Field(max_length=3)
    competitive_assessment: CompetitiveAssessment | None = None
    decision_frame: DecisionFrame | None = None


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
    narrative: list[ReportParagraph] = Field(default_factory=list, max_length=10)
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
    decision_frame: DecisionFrame | None = None
    research_scope: ResearchBrief | None = None
