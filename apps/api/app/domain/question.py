"""Versioned contracts for questions about a report excerpt."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.domain.schemas import Input


class QuestionRequest(Input):
    quoted_text: str = Field(min_length=1, max_length=4000, pattern=r"\S")
    question: str = Field(min_length=1, max_length=1000, pattern=r"\S")


class AnswerDraft(Input):
    answer_text: str = Field(min_length=1, max_length=8000, pattern=r"\S")
    evidence_ids: list[UUID] = Field(max_length=24)
    limitations: list[str] = Field(max_length=8)


class QuestionCitation(Input):
    evidence_id: UUID
    url: str
    title: str
    excerpt: str
    source_kind: Literal["search", "knowledge", "run"]
    collected_at: datetime
    published_at: str | None = None


class QuestionAnswer(Input):
    text: str
    evidence_ids: list[UUID]
    citations: list[QuestionCitation]


class QuestionResponse(Input):
    schema_version: Literal[1] = 1
    answer: QuestionAnswer
    message_id: UUID
    answer_message_id: UUID
