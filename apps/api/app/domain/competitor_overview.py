"""Source-backed profile enrichment with automatically generated core findings."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class OverviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_updated_at: datetime
    query: str = Field(default="", max_length=80)


class OverviewFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    statement: str = Field(min_length=1, max_length=400)
    evidence_ids: list[UUID] = Field(min_length=1, max_length=8)


class OverviewSynthesis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    findings: list[OverviewFinding] = Field(min_length=1, max_length=1)


class ProfileFacts(OverviewSynthesis):
    company: str | None = Field(default=None, max_length=200)
    founded_year: int | None = Field(default=None, ge=1000, le=2100)
    country: str | None = Field(default=None, max_length=100)
    category: str | None = Field(default=None, max_length=80)
    website: HttpUrl | None = None
    description: str | None = Field(default=None, max_length=1200)
    field_sources: dict[str, list[UUID]]


class ProfileSource(BaseModel):
    id: UUID
    title: str
    url: str
    excerpt: str


class ProductInsights(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    competitor_name: str = Field(min_length=1, max_length=200)
    strengths: list[OverviewFinding] = Field(max_length=3)
    risks: list[OverviewFinding] = Field(max_length=3)
    gaps: list[str] = Field(max_length=4)


class CompetitorOverview(BaseModel):
    schema_version: Literal[1] = 1
    sources: list[ProfileSource]
    field_sources: dict[str, list[UUID]]
    findings: list[OverviewFinding]
    searched_at: datetime | None = None
    summarized_at: datetime | None = None
    summary_report_id: UUID | None = None
    search_query: str | None = None
    autofill_status: Literal["running", "completed", "failed"] | None = None
    insights: ProductInsights | None = None
    insights_status: Literal["running", "completed", "failed"] | None = None
    insights_query: str | None = None
    insights_searched_at: datetime | None = None
