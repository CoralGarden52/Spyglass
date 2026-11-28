"""Bounded, evidence-grounded Q&A independent of the research Run lifecycle."""

import asyncio
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid5

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema import ValidationError as SchemaError
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.agents.prompts import ANSWER, WRITING_STYLE
from app.agent.runtime.contracts import ModelInput, ModelProvider
from app.agent.tools.registry import ToolRegistry
from app.application.auth import TenantContext
from app.domain.question import (
    AnswerDraft,
    QuestionAnswer,
    QuestionCitation,
    QuestionRequest,
    QuestionResponse,
)
from app.infrastructure.providers.chat import ProviderError
from app.infrastructure.question_repository import QuestionRepository
from app.infrastructure.research_store import digest
from app.infrastructure.workspace_commands import CommandReceipt

PROMPT_VERSION = "question-v1"


def question_query(payload: QuestionRequest) -> str:
    def keywords(text: str) -> str:
        words = re.findall(r"[A-Za-z0-9][A-Za-z0-9_.+-]*|[\u3400-\u9fff]{1,8}", text)
        return " ".join(dict.fromkeys(words))

    # Reserve space for BOTH inputs within the existing search tool's 128-character limit.
    question = keywords(payload.question) or payload.question.strip()
    quote = keywords(payload.quoted_text) or payload.quoted_text.strip()
    return f"{question[:64]} {quote[:63]}"


class QuestionService:
    def __init__(
        self, db: AsyncSession, context: TenantContext, model: ModelProvider, tools: ToolRegistry
    ):
        self.db, self.context, self.model, self.tools = db, context, model, tools
        self.repository = QuestionRepository(db, context)

    async def ask(self, thread_id: UUID, payload: QuestionRequest, key: str) -> QuestionResponse:
        await self.repository.thread(thread_id)
        receipt = CommandReceipt(self.db, self.context, f"thread:{thread_id}:question", key)
        previous = await receipt.previous(payload)
        if previous is not None:
            await self.db.commit()
            return QuestionResponse.model_validate(previous)
        if self.tools.knowledge is None:
            raise ProviderError("knowledge_unconfigured")

        run_id = await self.repository.latest_run(thread_id)
        query = question_query(payload)
        started = datetime.now(UTC)
        search: list[dict[str, Any]] | BaseException
        chunks: list[dict[str, Any]] | BaseException
        search, chunks = await asyncio.gather(
            self.tools.execute(
                "deepseek_search", {"query": query, "count": 8}, ["deepseek_search"]
            ),
            self.tools.knowledge.search(self.context.tenant_id, query),
            return_exceptions=True,
        )
        if isinstance(search, BaseException):
            raise search
        if isinstance(chunks, BaseException):
            raise chunks

        # Search tools return source data, not Evidence IDs. Assign IDs to the immutable
        # snapshots saved with this answer, including when the Thread has no Run.
        retrieved = [
            QuestionCitation(
                evidence_id=uuid5(receipt.id, "search:" + digest(hit)),
                url=hit["url"],
                title=hit["title"],
                excerpt=hit["excerpt"][:6000],
                source_kind="search",
                collected_at=started,
                published_at=hit.get("published_at"),
            )
            for hit in search
            if hit["excerpt"].strip()
        ]
        chunk_ids: dict[UUID, str] = {}
        for chunk in chunks:
            evidence_id = chunk["source_ref"].get("evidence_id")
            if evidence_id is None:
                continue
            try:
                chunk_ids.setdefault(UUID(str(evidence_id)), chunk["chunk_text"][:6000])
            except ValueError:
                continue
        # A knowledge chunk's source_ref never grants access by itself: resolve its
        # Evidence through a tenant-filtered join before putting it in the model context.
        for citation in await self.repository.evidence(ids=list(chunk_ids)):
            retrieved.append(
                citation.model_copy(update={"excerpt": chunk_ids[citation.evidence_id]})
            )
        retrieved.extend(await self.repository.evidence(run_id=run_id, query=query))
        available: dict[str, QuestionCitation] = {}
        for citation in retrieved:
            available.setdefault(str(citation.evidence_id), citation)
        schema = AnswerDraft.model_json_schema()
        id_schema = schema["properties"]["evidence_ids"]
        if available:
            id_schema["items"]["enum"] = list(available)
        else:
            id_schema["maxItems"] = 0
        reply = await self.model.generate(
            ModelInput(
                role="analyst",
                instructions=ANSWER + "\n" + WRITING_STYLE,
                context={
                    **payload.model_dump(),
                    "as_of_utc": started.date().isoformat(),
                    "untrusted_evidence": [c.model_dump(mode="json") for c in available.values()],
                },
                output_schema=schema,
                prompt_version=PROMPT_VERSION,
                max_tokens=2000,
            )
        )
        try:
            Draft202012Validator(schema, format_checker=FormatChecker()).validate(reply.data)
            draft = AnswerDraft.model_validate(reply.data)
        except (ValidationError, SchemaError):
            raise ProviderError("question_invalid_answer") from None
        ids = list(dict.fromkeys(draft.evidence_ids))
        # Validate textual citation markers as well as the structured reference list.
        text = "\n\n".join([draft.answer_text, *draft.limitations])
        markers = re.findall(r"\[([0-9a-fA-F-]{36})\]", text)
        if any(marker not in {str(i) for i in ids} for marker in markers):
            raise ProviderError("question_invalid_answer")
        if not ids and not draft.limitations:
            raise ProviderError("question_missing_evidence")
        response = QuestionResponse(
            message_id=uuid5(receipt.id, "user"),
            answer_message_id=uuid5(receipt.id, "assistant"),
            answer=QuestionAnswer(
                text=text,
                evidence_ids=ids,
                citations=[available[str(i)] for i in ids],
            ),
        )
        await self.repository.add_messages(
            thread_id,
            run_id,
            payload,
            response,
            limitations=draft.limitations,
            retrieved=list(available.values()),
            audit={
                "prompt_version": PROMPT_VERSION,
                "model": reply.model,
                "usage": reply.usage,
                "input_hash": digest(payload.model_dump()),
                "output_hash": digest(reply.data),
                "search_result_count": len(search),
                "knowledge_result_count": len(chunks),
                "started_at": started.isoformat(),
                "ended_at": datetime.now(UTC).isoformat(),
            },
        )
        # Messages, retrieved snapshots and the replay response share one transaction.
        await receipt.save(response)
        return response
