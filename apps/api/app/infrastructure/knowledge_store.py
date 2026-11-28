"""Tenant-scoped, cross-run ingestion and concurrent keyword/vector retrieval."""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Row, func, literal_column, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql.elements import ColumnClause

from app.infrastructure.chunking import chunk_text
from app.infrastructure.database.knowledge import KnowledgeChunk
from app.infrastructure.providers.embeddings import EmbeddingProvider
from app.infrastructure.research_store import digest

_SIMPLE: ColumnClause[Any] = literal_column("'simple'")
_RRF_K = 60
logger = logging.getLogger(__name__)


def _rerank_bonus(source_ref: dict[str, Any], now: datetime) -> float:
    # Deterministic reranking; a cross-encoder/API reranker is a future configurable option.
    # confidence = mean(rerank_score / 3, authority / 4), missing scores contribute zero.
    confidence = (
        sum(
            min(max(float(source_ref[key]), 0), maximum) / maximum
            if source_ref.get(key) is not None
            else 0
            for key, maximum in (("rerank_score", 3), ("authority", 4))
        )
        / 2
    )
    freshness = 0.5  # Undated sources are neutral, never treated as newly published.
    published = source_ref.get("published_at")
    if published is not None:
        try:
            timestamp = datetime.fromisoformat(published)
        except (TypeError, ValueError):
            pass
        else:
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=UTC)
            age_days = max(0, (now - timestamp).total_seconds() / 86400)
            freshness = 1 / (1 + age_days / 365)
    return 0.01 * confidence + 0.01 * freshness


class KnowledgeStore:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], embedding: EmbeddingProvider):
        if embedding.enabled and embedding.dimensions != 1024:
            raise ValueError("knowledge_chunks requires embedding_dimensions=1024")
        self.sessions, self.embedding = sessions, embedding

    async def ingest(
        self, tenant_id: UUID, text: str, *, source_kind: str, source_ref: dict[str, Any]
    ) -> int:
        chunks = chunk_text(text)
        if not chunks:
            return 0
        async with self.sessions.begin() as db:
            inserted: list[Row[tuple[UUID, str]]] = []
            # Bound statement size for long documents and deduplicate before embedding.
            for start in range(0, len(chunks), 128):
                values = [
                    {
                        "tenant_id": tenant_id,
                        "chunk_index": index,
                        "chunk_text": chunk,
                        "search_text": func.to_tsvector(_SIMPLE, chunk),
                        "source_kind": source_kind,
                        "source_ref_json": source_ref,
                        "content_hash": digest(chunk),
                    }
                    for index, chunk in enumerate(chunks[start : start + 128], start)
                ]
                result = await db.execute(
                    insert(KnowledgeChunk)
                    .values(values)
                    .on_conflict_do_nothing(index_elements=["tenant_id", "content_hash"])
                    .returning(KnowledgeChunk.id, KnowledgeChunk.chunk_text)
                )
                inserted.extend(result.all())
            if self.embedding.enabled and inserted:
                vectors = await self.embedding.embed([row.chunk_text for row in inserted])
                for row, vector in zip(inserted, vectors, strict=True):
                    await db.execute(
                        update(KnowledgeChunk)
                        .where(KnowledgeChunk.tenant_id == tenant_id, KnowledgeChunk.id == row.id)
                        .values(embedding=vector)
                    )
            return len(inserted)

    async def search(self, tenant_id: UUID, query: str, limit: int = 8) -> list[dict[str, Any]]:
        query = query.strip()
        if not query or limit <= 0:
            return []
        candidates = max(32, limit * 4)
        # Each channel owns its Session: AsyncSession cannot run concurrent statements.
        channels = [self._keyword_search(tenant_id, query, candidates)]
        if self.embedding.enabled:
            channels.append(self._vector_search(tenant_id, query, candidates))
        rankings = await asyncio.gather(*channels, return_exceptions=True)
        fused: dict[UUID, dict[str, Any]] = {}
        for channel, rows in zip(("keyword", "vector"), rankings, strict=False):
            if isinstance(rows, BaseException):
                if isinstance(rows, asyncio.CancelledError):
                    raise rows
                logger.warning(
                    "knowledge_search_channel_failed channel=%s error=%s",
                    channel,
                    type(rows).__name__,
                )
                continue
            for rank, row in enumerate(rows, 1):
                chunk_id = row["id"]
                if chunk_id not in fused:
                    fused[chunk_id] = {
                        "chunk_text": row["chunk_text"],
                        "source_kind": row["source_kind"],
                        "source_ref": row["source_ref_json"],
                        "score": 0.0,
                        "matched_by": channel,
                    }
                elif fused[chunk_id]["matched_by"] != channel:
                    fused[chunk_id]["matched_by"] = "both"
                fused[chunk_id]["score"] += 1.0 / (_RRF_K + rank)
        now = datetime.now(UTC)
        for result in fused.values():
            result["score"] += _rerank_bonus(result["source_ref"], now)
        ordered = sorted(fused, key=lambda key: (-fused[key]["score"], str(key)))
        return [fused[key] for key in ordered[:limit]]

    async def _keyword_search(
        self, tenant_id: UUID, query: str, limit: int
    ) -> list[dict[str, Any]]:
        tsquery = func.plainto_tsquery(_SIMPLE, query)
        statement = (
            select(
                KnowledgeChunk.id,
                KnowledgeChunk.chunk_text,
                KnowledgeChunk.source_kind,
                KnowledgeChunk.source_ref_json,
            )
            .where(
                KnowledgeChunk.tenant_id == tenant_id,
                KnowledgeChunk.search_text.bool_op("@@")(tsquery),
            )
            .order_by(func.ts_rank(KnowledgeChunk.search_text, tsquery).desc(), KnowledgeChunk.id)
            .limit(limit)
        )
        async with self.sessions() as db:
            return [dict(row) for row in (await db.execute(statement)).mappings()]

    async def _vector_search(self, tenant_id: UUID, query: str, limit: int) -> list[dict[str, Any]]:
        vector = (await self.embedding.embed([query]))[0]
        statement = (
            select(
                KnowledgeChunk.id,
                KnowledgeChunk.chunk_text,
                KnowledgeChunk.source_kind,
                KnowledgeChunk.source_ref_json,
            )
            .where(KnowledgeChunk.tenant_id == tenant_id, KnowledgeChunk.embedding.is_not(None))
            .order_by(KnowledgeChunk.embedding.cosine_distance(vector), KnowledgeChunk.id)
            .limit(limit)
        )
        async with self.sessions() as db:
            return [dict(row) for row in (await db.execute(statement)).mappings()]
