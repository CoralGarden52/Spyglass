"""Tenant-owned read models for the four workspace navigation centers."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

from app.agent.runtime.contracts import ReportSection
from app.domain.competitor_overview import CompetitorOverview
from app.domain.report_schemas import ArtifactView, AuditView
from app.domain.schemas import PageMeta, ProjectView


class CompetitorInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    website: HttpUrl | None = None
    description: str = Field(default="", max_length=2000)
    company: str = Field(default="", max_length=200)
    category: str = Field(default="", max_length=80)
    country: str = Field(default="", max_length=100)
    founded_year: int | None = Field(default=None, ge=1000, le=2100)
    followed: bool = False

    @field_validator("website")
    @classmethod
    def website_length(cls, value: HttpUrl | None) -> HttpUrl | None:
        if value is not None and (len(str(value)) > 2048 or value.username or value.password):
            raise ValueError("请输入有效的公开网站地址")
        return value


class CompetitorUpdate(CompetitorInput):
    expected_updated_at: datetime


class IntelligenceRefresh(BaseModel):
    model_config = ConfigDict(extra="forbid")
    competitor_ids: list[UUID] = Field(min_length=1, max_length=10)

    @field_validator("competitor_ids")
    @classmethod
    def unique_ids(cls, value: list[UUID]) -> list[UUID]:
        if len(value) != len(set(value)):
            raise ValueError("竞品不得重复")
        return value


class CollectionDay(BaseModel):
    date: date
    count: int


class WorkspaceSummary(BaseModel):
    schema_version: Literal[1] = 1
    project_counts: dict[str, int]
    recent_project_count: int
    recent_projects: list[ProjectView]
    scenario_counts: dict[str, int]
    report_counts: dict[str, int]
    recent_report_count: int
    followed_count: int
    competitor_count: int
    intelligence_count: int
    source_count: int
    category_counts: dict[str, int]
    collection_trend: list[CollectionDay]
    run_counts: dict[str, int]
    run_average_seconds: float | None
    total_tokens: int | None
    known_token_runs: int
    tool_call_count: int
    model_call_count: int
    repair_count: int
    average_response_seconds: float | None


class CompetitorView(BaseModel):
    id: UUID
    name: str
    website: str | None
    run_id: UUID | None
    project_id: UUID | None
    project_title: str | None
    thread_id: UUID | None
    collected_at: datetime | None
    description: str
    company: str
    category: str
    country: str
    founded_year: int | None
    followed: bool
    updated_at: datetime


class CompetitorList(BaseModel):
    schema_version: Literal[1] = 1
    data: list[CompetitorView]
    meta: PageMeta


class CompetitorRead(CompetitorView):
    overview: CompetitorOverview
    evidence_ids: list[UUID]
    report_id: UUID | None
    snapshot_count: int
    sections: list[ReportSection]
    completeness: int
    completed_fields: int
    total_fields: int


class CompetitorResponse(BaseModel):
    schema_version: Literal[1] = 1
    data: CompetitorRead


class IntelligenceView(BaseModel):
    id: UUID
    title: str
    url: str
    excerpt: str
    category: str
    validity_status: str
    origin: str
    collected_at: datetime
    published_at: datetime | None
    site_name: str | None
    project_id: UUID
    project_title: str
    run_id: UUID
    thread_id: UUID
    competitor_name: str | None


class IntelligenceList(BaseModel):
    schema_version: Literal[1] = 1
    data: list[IntelligenceView]
    meta: PageMeta


class WorkspaceReportView(BaseModel):
    id: UUID
    title: str
    project_id: UUID
    project_title: str
    run_id: UUID
    thread_id: UUID
    current_version: int
    created_at: datetime
    status: str
    summary: str
    claim_count: int
    evidence_count: int
    coverage: float | None
    section_count: int


class WorkspaceReportList(BaseModel):
    schema_version: Literal[1] = 1
    data: list[WorkspaceReportView]
    meta: PageMeta


class TraceView(BaseModel):
    id: UUID
    project_id: UUID
    project_title: str
    thread_id: UUID
    status: str
    mode: str
    error_code: str | None
    requested_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    usage_json: dict[str, Any] | None
    report_id: UUID | None
    tool_call_count: int
    model_call_count: int
    repair_count: int


class TraceList(BaseModel):
    schema_version: Literal[1] = 1
    data: list[TraceView]
    meta: PageMeta


class TraceStepView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    node: str
    status: str
    started_at: datetime
    ended_at: datetime | None
    usage_json: dict[str, Any] | None
    artifact_refs: dict[str, Any]


class TraceToolView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    step_id: UUID | None
    tool_name: str
    args_redacted_json: dict[str, Any]
    result_ref: dict[str, Any] | None
    status: str
    error_code: str | None
    started_at: datetime
    ended_at: datetime | None


class TraceRead(TraceView):
    steps: list[TraceStepView]
    tools: list[TraceToolView]
    calls: list[AuditView]
    skills_snapshot: list[dict[str, Any]]
    artifacts: list[ArtifactView]


class TraceResponse(BaseModel):
    schema_version: Literal[1] = 1
    data: TraceRead
