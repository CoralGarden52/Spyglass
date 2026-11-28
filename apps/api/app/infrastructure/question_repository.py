"""Tenant-scoped context and atomic message allocation for report questions."""

from datetime import UTC, datetime
from typing import cast
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.auth import TenantContext
from app.domain.errors import DomainError
from app.domain.question import QuestionCitation, QuestionRequest, QuestionResponse
from app.infrastructure.database.knowledge import Evidence, Source
from app.infrastructure.database.research import Message, Run, Thread


class QuestionRepository:
    def __init__(self, db: AsyncSession, context: TenantContext):
        self.db, self.context = db, context

    async def thread(self, thread_id: UUID, *, lock: bool = False) -> None:
        statement = select(Thread.id).where(
            Thread.tenant_id == self.context.tenant_id, Thread.id == thread_id
        )
        if lock:
            statement = statement.with_for_update()
        if await self.db.scalar(statement) is None:
            raise DomainError(404, "not_found", "会话不存在或无权访问")

    async def latest_run(self, thread_id: UUID) -> UUID | None:
        return cast(
            UUID | None,
            await self.db.scalar(
                select(Run.id)
                .where(Run.tenant_id == self.context.tenant_id, Run.thread_id == thread_id)
                .order_by(Run.requested_at.desc(), Run.id.desc())
                .limit(1)
            ),
        )

    async def evidence(
        self, *, ids: list[UUID] | None = None, run_id: UUID | None = None, query: str = ""
    ) -> list[QuestionCitation]:
        statement = (
            select(Evidence, Source)
            .join(
                Source, (Source.id == Evidence.source_id) & (Source.tenant_id == Evidence.tenant_id)
            )
            .where(
                Evidence.tenant_id == self.context.tenant_id,
                Evidence.validity_status == "valid",
            )
        )
        if ids is not None:
            statement = statement.where(Evidence.id.in_(ids))
        else:
            if run_id is None:
                return []
            statement = statement.where(
                Evidence.run_id == run_id,
                or_(*(Evidence.excerpt.icontains(term, autoescape=True) for term in query.split())),
            )
        rows = await self.db.execute(
            statement.order_by(Evidence.created_at.desc(), Evidence.id).limit(8)
        )
        return [
            QuestionCitation(
                evidence_id=evidence.id,
                url=source.canonical_url,
                title=source.title,
                excerpt=evidence.excerpt[:6000],
                source_kind="knowledge" if ids is not None else "run",
                collected_at=evidence.created_at,
                published_at=evidence.locator_json.get("published_at"),
            )
            for evidence, source in rows
        ]

    async def add_messages(
        self,
        thread_id: UUID,
        run_id: UUID | None,
        payload: QuestionRequest,
        response: QuestionResponse,
        *,
        limitations: list[str],
        audit: dict[str, object],
        retrieved: list[QuestionCitation],
    ) -> None:
        # Match RunPreparation and EventStore.finish: lock Thread before allocating sequences.
        await self.thread(thread_id, lock=True)
        sequence = await self.db.scalar(
            select(func.coalesce(func.max(Message.sequence), 0)).where(
                Message.tenant_id == self.context.tenant_id, Message.thread_id == thread_id
            )
        )
        if sequence is None:
            raise RuntimeError("question_message_sequence_missing")
        common = {
            "schema_version": 1,
            "type": "question",
            **payload.model_dump(),
            "timestamp": datetime.now(UTC).isoformat(),
        }
        self.db.add_all(
            [
                Message(
                    id=response.message_id,
                    tenant_id=self.context.tenant_id,
                    thread_id=thread_id,
                    run_id=run_id,
                    role="user",
                    sequence=sequence + 1,
                    content_json={**common, "text": payload.question},
                ),
                Message(
                    id=response.answer_message_id,
                    tenant_id=self.context.tenant_id,
                    thread_id=thread_id,
                    run_id=run_id,
                    role="assistant",
                    sequence=sequence + 2,
                    content_json={
                        **common,
                        "text": response.answer.text,
                        "question_message_id": str(response.message_id),
                        "answer": response.answer.model_dump(mode="json"),
                        "citations": [c.model_dump(mode="json") for c in response.answer.citations],
                        "retrieved_evidence": [c.model_dump(mode="json") for c in retrieved],
                        "limitations": limitations,
                        "audit": audit,
                    },
                ),
            ]
        )
