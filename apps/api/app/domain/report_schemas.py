from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.agent.runtime.contracts import ReportDraft, ReviewResult
from app.domain.report_document import ReportDocument
from app.domain.search import SearchResultMetadata, SearchSourceView


class ReportSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    run_id: UUID
    project_id: UUID
    title: str
    current_version: int
    created_at: datetime


class ArtifactView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    skill_id: str
    skill_version: str
    revision: int
    status: str
    digest: str
    payload: dict[str, Any]


class AuditView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    kind: str
    step_id: UUID | None
    input_summary_json: dict[str, Any] | None
    name: str
    prompt_version: str | None
    model: str | None
    usage_json: dict[str, Any] | None
    status: str
    error_code: str | None
    started_at: datetime
    ended_at: datetime


class ComparisonEntry(BaseModel):
    statement: str
    original_statement: str | None = None
    evidence_ids: list[UUID]


class ComparisonRow(BaseModel):
    dimension: str
    cells: list[list[ComparisonEntry]]


class ComparisonTable(BaseModel):
    skill_id: str
    competitors: list[str]
    rows: list[ComparisonRow]


class ReportReference(BaseModel):
    number: int
    evidence_id: UUID
    title: str
    url: str


class ReportRead(ReportSummary):
    viewed_version: int
    versions: list[int]
    run_status: str
    content: ReportDraft
    document: ReportDocument | None = None
    review_history: list[ReviewResult]
    artifact_history: list[ArtifactView]
    calls: list[AuditView]
    search_sources: list[SearchSourceView] = Field(default_factory=list)
    comparisons: list[ComparisonTable] = Field(default_factory=list)
    references: list[ReportReference] = Field(default_factory=list)


class ReportList(BaseModel):
    schema_version: Literal[1] = 1
    data: list[ReportSummary]


class ReportResponse(BaseModel):
    schema_version: Literal[1] = 1
    data: ReportRead


class EvidenceRead(BaseModel):
    id: UUID
    source_id: UUID
    excerpt: str
    locator: dict[str, Any]
    collected_at: datetime
    validity_status: str
    url: str
    title: str
    origin: str
    permission_note: str
    search_result: SearchResultMetadata | None = None


class EvidenceResponse(BaseModel):
    schema_version: Literal[1] = 1
    data: EvidenceRead


class ClaimEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: UUID
    statement: str = Field(min_length=1, max_length=2000)


class SectionEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    skill_id: str = Field(min_length=1, max_length=64)
    heading: str = Field(min_length=1, max_length=200)
    claims: list[ClaimEdit] = Field(max_length=200)


class ReportEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_version: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=200)
    sections: list[SectionEdit] = Field(min_length=1, max_length=7)


class ReportExport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["pdf"] = "pdf"
    version: int | None = Field(default=None, ge=1)
