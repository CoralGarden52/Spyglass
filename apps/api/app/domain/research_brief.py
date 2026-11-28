"""Editable research scope shared by intake, execution and the client."""

from typing import Annotated, Literal, Self, get_args

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.domain.schemas import Scenario

ProductName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Dimension = Literal[
    "功能对比",
    "定价策略",
    "用户口碑",
    "市场份额",
    "SWOT",
    "舆情趋势",
    "技术架构",
    "增长趋势",
    "商业模式",
    "生态壁垒",
]
Perspective = Literal["产品经理", "运营", "销售", "用户／消费者", "投资人", "通用／综合"]
Market = Literal["中国大陆", "全球", "北美", "东南亚", "欧洲", "不限"]
Audience = Literal["个人用户", "中小团队", "大型企业", "开发者", "学生教育", "不限"]
Freshness = Literal["优先最新（近一月）", "近一年即可", "不限时间"]
Accuracy = Literal["准确，继续", "大致准确，已修改或补充", "不准确，已纠正"]
ScopeType = Annotated[
    Literal["product", "domain"],
    Field(description="product: explicitly named focal product; domain: topic or peer research"),
]


class ResearchBrief(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    scope_type: ScopeType = "product"
    subject: ProductName
    domain: str = Field(min_length=1, max_length=200)
    scope_accuracy: Accuracy = "准确，继续"
    competitor_names: list[ProductName] = Field(min_length=1, max_length=6)
    dimensions: list[Dimension] = Field(min_length=1, max_length=10)
    perspective: Perspective = "通用／综合"
    market: Market = "不限"
    target_user: Audience = "不限"
    freshness: Freshness = "不限时间"
    extra: str = Field(default="", max_length=4000)

    @model_validator(mode="after")
    def validate_selection(self) -> Self:
        names = [name.casefold() for name in self.competitor_names]
        if len(names) != len(set(names)):
            raise ValueError("duplicate_competitors")
        if self.scope_type == "product" and self.subject.casefold() not in names:
            raise ValueError("research_subject_must_be_included")
        if len(self.dimensions) != len(set(self.dimensions)):
            raise ValueError("duplicate_dimensions")
        return self


class IntakeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    user_message: str = Field(min_length=1, max_length=8000)
    scenario_skill_id: Scenario = "general_analysis"


class IntakeDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    intent: Literal["research", "greeting"]
    comparison_requested: bool
    scope_type: ScopeType = "product"
    subject: str = Field(max_length=200)
    domain: str = Field(max_length=200)
    competitor_names: list[ProductName] = Field(max_length=6)
    dimensions: list[Dimension] = Field(max_length=10)
    perspective: Perspective = "通用／综合"
    market: Market = "不限"
    target_user: Audience = "不限"
    freshness: Freshness = "不限时间"
    extra: str = Field(default="", max_length=4000)
    reply: str | None = Field(default=None, min_length=1, max_length=600)

    @model_validator(mode="after")
    def validate_intent(self) -> Self:
        if self.intent == "greeting":
            if self.competitor_names or not self.reply or self.comparison_requested:
                raise ValueError("invalid_greeting_intake")
        else:
            ResearchBrief.model_validate(
                self.model_dump(
                    exclude={
                        "intent",
                        "comparison_requested",
                        "reply",
                    }
                )
            )
            if self.reply is not None:
                raise ValueError("research_intake_has_no_conversation_reply")
            if self.comparison_requested and len(self.competitor_names) < 2:
                raise ValueError("comparison_requires_same_domain_competitors")
        return self


class IntakeOptions(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    dimensions: list[Dimension] = Field(default_factory=lambda: list(get_args(Dimension)))
    perspectives: list[Perspective] = Field(default_factory=lambda: list(get_args(Perspective)))
    markets: list[Market] = Field(default_factory=lambda: list(get_args(Market)))
    target_users: list[Audience] = Field(default_factory=lambda: list(get_args(Audience)))
    freshness: list[Freshness] = Field(default_factory=lambda: list(get_args(Freshness)))
    scope_accuracy: list[Accuracy] = Field(default_factory=lambda: list(get_args(Accuracy)))


class IntakeResponse(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    schema_version: Literal[1] = 1
    data: IntakeDraft
    options: IntakeOptions = Field(default_factory=IntakeOptions)
