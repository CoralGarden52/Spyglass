import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from sqlalchemy.dialects import postgresql

from app.infrastructure.database.knowledge import KnowledgeChunk
from app.infrastructure.knowledge_store import KnowledgeStore, _rerank_bonus
from app.infrastructure.providers.chat import ProviderError
from app.infrastructure.research_store import digest


def mock_store(*, enabled=False):
    embedding = MagicMock(enabled=enabled, dimensions=1024)
    embedding.embed = AsyncMock(side_effect=lambda texts: [[1.0] * 1024 for _ in texts])
    sessions = MagicMock()
    return KnowledgeStore(sessions, embedding), sessions, embedding


def result_rows(*texts):
    result = MagicMock()
    result.all.return_value = [SimpleNamespace(id=uuid4(), chunk_text=text) for text in texts]
    return result


def compiled(statement):
    return statement.compile(dialect=postgresql.dialect())


async def test_ingest_uses_tenant_hash_conflict_target_and_skips_duplicate_embedding():
    store, sessions, embedding = mock_store(enabled=True)
    db = AsyncMock()
    sessions.begin.return_value.__aenter__.return_value = db
    db.execute.side_effect = [
        result_rows("Orbit X200"),
        MagicMock(),
        result_rows(),
        result_rows("Orbit X200"),
        MagicMock(),
    ]
    tenant, other = uuid4(), uuid4()
    reference = {"source_id": "fixture-source", "run_id": "historical-run"}
    assert await store.ingest(tenant, "Orbit X200", source_kind="source", source_ref=reference) == 1
    assert await store.ingest(tenant, "Orbit X200", source_kind="report", source_ref={}) == 0
    assert await store.ingest(other, "Orbit X200", source_kind="source", source_ref={}) == 1
    assert embedding.embed.await_count == 2
    for call, owner in zip([0, 2, 3], [tenant, tenant, other], strict=True):
        statement = compiled(db.execute.await_args_list[call].args[0])
        assert "ON CONFLICT (tenant_id, content_hash) DO NOTHING" in str(statement)
        assert "to_tsvector('simple'," in str(statement)
        assert statement.params["tenant_id_m0"] == owner
        assert statement.params["content_hash_m0"] == digest("Orbit X200")
    first = compiled(db.execute.await_args_list[0].args[0])
    assert first.params["source_ref_json_m0"] == reference
    for call, owner in [(1, tenant), (4, other)]:
        statement = compiled(db.execute.await_args_list[call].args[0])
        assert "knowledge_chunks.tenant_id =" in str(statement)
        assert owner in statement.params.values()
        assert "knowledge_chunks.id =" in str(statement)
        assert statement.params["embedding"] == [1.0] * 1024


async def test_disabled_ingest_stores_all_chunks_without_embedding_and_keeps_indices():
    store, sessions, embedding = mock_store()
    db = AsyncMock()
    sessions.begin.return_value.__aenter__.return_value = db
    db.execute.return_value = result_rows("first", "second")
    tenant = uuid4()
    assert (
        await store.ingest(
            tenant, "a" * 800 + "b" * 200, source_kind="source", source_ref={"id": "one"}
        )
        == 2
    )
    params = compiled(db.execute.await_args.args[0]).params
    assert params["chunk_index_m0"] == 0 and params["chunk_index_m1"] == 1
    assert params["tenant_id_m0"] == params["tenant_id_m1"] == tenant
    embedding.embed.assert_not_awaited()


async def test_empty_ingest_and_queries_do_not_open_a_session():
    store, sessions, embedding = mock_store(enabled=True)
    assert await store.ingest(uuid4(), "\n ", source_kind="source", source_ref={}) == 0
    assert await store.search(uuid4(), "\n ") == []
    assert await store.search(uuid4(), "query", limit=0) == []
    sessions.assert_not_called()
    sessions.begin.assert_not_called()
    embedding.embed.assert_not_awaited()


async def test_embedding_failure_rolls_back_ingest_instead_of_committing_partial_vectors():
    store, sessions, embedding = mock_store(enabled=True)
    db = AsyncMock()
    sessions.begin.return_value.__aenter__.return_value = db
    db.execute.return_value = result_rows("text")
    embedding.embed.side_effect = ProviderError("embedding_timeout")
    with pytest.raises(ProviderError, match="embedding_timeout"):
        await store.ingest(uuid4(), "text", source_kind="source", source_ref={})
    assert sessions.begin.return_value.__aexit__.await_args.args[0] is ProviderError


def candidate(index, text):
    return {
        "id": UUID(int=index),
        "chunk_text": text,
        "source_kind": "source",
        "source_ref_json": {"id": text},
    }


async def test_hybrid_runs_both_channels_concurrently_and_fuses_by_rank():
    store, sessions, embedding = mock_store(enabled=True)
    tenant = uuid4()
    keyword_started, vector_started = asyncio.Event(), asyncio.Event()
    statements = []
    keyword = [candidate(1, "keyword-only"), candidate(2, "both")]
    vector = [candidate(3, "vector-only"), candidate(2, "both")]

    async def embed(texts):
        vector_started.set()
        await asyncio.wait_for(keyword_started.wait(), 1)
        return [[1.0] * 1024]

    async def execute(statement):
        sql = compiled(statement)
        statements.append(sql)
        if "@@" in str(sql):
            keyword_started.set()
            await asyncio.wait_for(vector_started.wait(), 1)
            rows = keyword
        else:
            rows = vector
        result = MagicMock()
        result.mappings.return_value = rows
        return result

    dbs = [AsyncMock(), AsyncMock()]
    for db in dbs:
        db.execute.side_effect = execute
    contexts = [MagicMock(), MagicMock()]
    for context, db in zip(contexts, dbs, strict=True):
        context.__aenter__.return_value = db
    sessions.side_effect = contexts
    embedding.embed.side_effect = embed
    results = await store.search(tenant, "Orbit X200", limit=3)
    assert [row["matched_by"] for row in results] == ["both", "keyword", "vector"]
    assert results[0]["score"] == pytest.approx(2 / 62 + 0.005)
    assert results[1]["score"] == pytest.approx(1 / 61 + 0.005)
    assert results[0]["source_ref"] == {"id": "both"}
    assert set(results[0]) == {"chunk_text", "source_kind", "source_ref", "score", "matched_by"}
    assert sessions.call_count == 2
    assert len(statements) == 2
    for statement in statements:
        assert "knowledge_chunks.tenant_id =" in str(statement)
        assert tenant in statement.params.values()
    assert any("<=>" in str(statement) for statement in statements)
    assert any("ts_rank" in str(statement) and "@@" in str(statement) for statement in statements)


async def test_keyword_only_search_never_calls_embedding():
    store, sessions, embedding = mock_store()
    db = AsyncMock()
    sessions.return_value.__aenter__.return_value = db
    db.execute.return_value.mappings = MagicMock(return_value=[candidate(1, "Orbit X200 USD 49")])
    result = await store.search(uuid4(), "Orbit X200", limit=1)
    assert len(result) == 1 and result[0]["matched_by"] == "keyword"
    embedding.embed.assert_not_awaited()


async def test_empty_keyword_channel_does_not_disable_vector_channel():
    store, _, _ = mock_store(enabled=True)
    store._keyword_search = AsyncMock(return_value=[])
    store._vector_search = AsyncMock(return_value=[candidate(1, "中文语义")])
    result = await store.search(uuid4(), "中文提问")
    assert len(result) == 1 and result[0]["matched_by"] == "vector"


def test_table_is_tenant_scoped_and_dimension_mismatch_is_explicit():
    table = KnowledgeChunk.__table__
    assert "run_id" not in table.columns
    assert table.c.embedding.type.dim == 1024
    assert table.c.embedding.nullable
    assert any(
        [column.name for column in constraint.columns] == ["tenant_id", "content_hash"]
        for constraint in table.constraints
    )
    with pytest.raises(ValueError, match="embedding_dimensions=1024"):
        KnowledgeStore(MagicMock(), MagicMock(enabled=True, dimensions=16))


async def test_rerank_combines_rrf_confidence_and_recency_before_top_k():
    store, _, _ = mock_store()
    now = datetime.now(UTC)
    rows = [
        candidate(index, label)
        for index, label in enumerate(
            ["old-low", "old-trusted", "unknown-trusted", "fresh-trusted"], 1
        )
    ]
    for row in rows:
        row["source_ref_json"] = {
            "rerank_score": 3,
            "authority": 4,
            "published_at": (now - timedelta(days=3650)).isoformat(),
        }
    rows[0]["source_ref_json"].update(rerank_score=0, authority=0)
    rows[2]["source_ref_json"]["published_at"] = None
    rows[3]["source_ref_json"]["published_at"] = now.isoformat()
    store._keyword_search = AsyncMock(return_value=rows)
    results = await store.search(uuid4(), "fixture", limit=3)
    assert [row["chunk_text"] for row in results] == [
        "fresh-trusted",
        "unknown-trusted",
        "old-trusted",
    ]
    assert results[0]["score"] == pytest.approx(1 / 64 + 0.02)
    assert results[1]["score"] == pytest.approx(1 / 63 + 0.015)
    assert all(row["matched_by"] == "keyword" for row in results)


@pytest.mark.parametrize("published_at", [None, "bad-date"])
def test_rerank_missing_or_invalid_date_is_neutral(published_at):
    now = datetime(2026, 11, 28, tzinfo=UTC)
    assert _rerank_bonus({"published_at": published_at}, now) == pytest.approx(0.005)


def test_rerank_confidence_normalization_dates_and_future_clamping():
    now = datetime(2026, 11, 28, tzinfo=UTC)
    assert _rerank_bonus({"rerank_score": 1.5, "authority": 2}, now) == pytest.approx(0.01)
    assert _rerank_bonus({"rerank_score": 3}, now) == pytest.approx(0.01)
    assert _rerank_bonus({"published_at": "2026-11-28"}, now) == pytest.approx(0.01)
    assert _rerank_bonus({"published_at": "2026-11-29T08:00:00+08:00"}, now) == 0.01
    assert _rerank_bonus({"published_at": "2026-11-28T08:00:00+08:00"}, now) == 0.01


@pytest.mark.parametrize("failed", ["keyword", "vector", "both"])
async def test_search_retains_surviving_channel_on_errors(failed, caplog):
    store, _, _ = mock_store(enabled=True)
    store._keyword_search = AsyncMock(return_value=[candidate(1, "keyword")])
    store._vector_search = AsyncMock(return_value=[candidate(2, "vector")])
    if failed in {"keyword", "both"}:
        store._keyword_search.side_effect = RuntimeError("private-db-credential")
    if failed in {"vector", "both"}:
        store._vector_search.side_effect = ProviderError("embedding_timeout")
    result = await store.search(uuid4(), "fixture")
    assert [row["matched_by"] for row in result] == (
        [] if failed == "both" else ["vector" if failed == "keyword" else "keyword"]
    )
    assert "knowledge_search_channel_failed" in caplog.text
    assert "private-db-credential" not in caplog.text


async def test_search_cancellation_propagates():
    store, _, _ = mock_store(enabled=True)
    store._keyword_search = AsyncMock(side_effect=asyncio.CancelledError)
    store._vector_search = AsyncMock(return_value=[])
    with pytest.raises(asyncio.CancelledError):
        await store.search(uuid4(), "fixture")
