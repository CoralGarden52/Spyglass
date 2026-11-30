import asyncio
import json
from uuid import uuid4

import httpx
import pytest
from conftest import migrate
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.event_loop import database_event_loop
from app.infrastructure.database.accounts import Tenant, User
from app.infrastructure.database.knowledge import KnowledgeChunk
from app.infrastructure.knowledge_store import KnowledgeStore
from app.infrastructure.providers.embeddings import EmbeddingProvider

pytestmark = pytest.mark.integration


def test_knowledge_migration_roundtrip_indexes_and_constraints(empty_database):
    migrate(empty_database, "upgrade", "head")
    engine = create_engine(empty_database)
    try:
        with engine.begin() as db:
            assert (
                db.scalar(text("SELECT version_num FROM alembic_version"))
                == "0011_source_origin_dedup"
            )
            columns = {column["name"] for column in inspect(db).get_columns("knowledge_chunks")}
            assert columns == {
                "id",
                "tenant_id",
                "chunk_index",
                "chunk_text",
                "search_text",
                "embedding",
                "source_kind",
                "source_ref_json",
                "content_hash",
                "created_at",
            }
            assert "run_id" not in columns
            definitions = dict(
                db.execute(
                    text(
                        "SELECT indexname, indexdef FROM pg_indexes "
                        "WHERE tablename = 'knowledge_chunks'"
                    )
                ).all()
            )
            assert "USING gin (search_text)" in definitions["ix_knowledge_chunks_search_text"]
            assert (
                "USING hnsw (embedding vector_cosine_ops)"
                in definitions["ix_knowledge_chunks_embedding"]
            )
            assert "UNIQUE" in definitions["uq_knowledge_chunks_tenant_content"]
            assert "(tenant_id, content_hash)" in definitions["uq_knowledge_chunks_tenant_content"]
            assert (
                inspect(db).get_foreign_keys("knowledge_chunks")[0]["referred_table"] == "tenants"
            )
            for definition in (
                definitions["ix_knowledge_chunks_search_text"],
                definitions["ix_knowledge_chunks_embedding"],
            ):
                db.execute(text(definition.replace("CREATE INDEX ", "CREATE INDEX IF NOT EXISTS ")))
        migrate(empty_database, "downgrade", "0009_competitor_overview")
        with engine.connect() as db:
            assert not inspect(db).has_table("knowledge_chunks")
        migrate(empty_database, "upgrade", "head")
        with engine.connect() as db:
            assert inspect(db).has_table("knowledge_chunks")
        migrate(empty_database, "downgrade", "base")
        migrate(empty_database, "upgrade", "head")
    finally:
        engine.dispose()


@pytest.fixture
def knowledge_database(empty_database):
    migrate(empty_database, "upgrade", "head")
    engine = create_engine(empty_database)
    tenants = [uuid4(), uuid4()]
    try:
        with engine.begin() as db:
            for index, tenant_id in enumerate(tenants):
                user_id = uuid4()
                db.execute(
                    User.__table__.insert().values(
                        id=user_id,
                        email=f"knowledge-{index}@example.test",
                        display_name="Fixture user",
                        password_hash="isolated-test-fixture",
                    )
                )
                db.execute(
                    Tenant.__table__.insert().values(
                        id=tenant_id,
                        name="Fixture tenant",
                        created_by=user_id,
                    )
                )
    finally:
        engine.dispose()
    return empty_database, tenants


def test_ingest_concurrent_idempotence_keyword_search_and_tenant_isolation(knowledge_database):
    url, (tenant, other) = knowledge_database

    async def check():
        engine = create_async_engine(url)
        try:
            sessions = async_sessionmaker(engine)
            async with httpx.AsyncClient() as client:
                store = KnowledgeStore(sessions, EmbeddingProvider(client, "", "", ""))
                arguments = {"source_kind": "source", "source_ref": {"source_id": "first-run"}}
                counts = await asyncio.gather(
                    store.ingest(tenant, "Orbit X200 pricing USD 49", **arguments),
                    store.ingest(tenant, "Orbit X200 pricing USD 49", **arguments),
                )
                assert sorted(counts) == [0, 1]
                assert (
                    await store.ingest(
                        tenant,
                        "Orbit X200 pricing USD 49",
                        source_kind="report",
                        source_ref={"report_id": "another-run"},
                    )
                    == 0
                )
                assert (
                    await store.ingest(
                        other,
                        "Orbit X200 pricing USD 49",
                        source_kind="source",
                        source_ref={"source_id": "other-tenant"},
                    )
                    == 1
                )
                assert (
                    await store.ingest(
                        other,
                        "PRIVATESECRET",
                        source_kind="source",
                        source_ref={},
                    )
                    == 1
                )
                for query in ("Orbit", "X200", "49", "Orbit X200"):
                    rows = await store.search(tenant, query)
                    assert len(rows) == 1
                    assert rows[0]["matched_by"] == "keyword"
                    assert rows[0]["source_ref"] == {"source_id": "first-run"}
                assert await store.search(tenant, "PRIVATESECRET") == []
                other_rows = await store.search(other, "X200")
                assert other_rows[0]["source_ref"] == {"source_id": "other-tenant"}
                async with sessions() as db:
                    assert (
                        await db.scalar(
                            select(func.count())
                            .select_from(KnowledgeChunk)
                            .where(
                                KnowledgeChunk.tenant_id == tenant,
                                KnowledgeChunk.embedding.is_(None),
                            )
                        )
                        == 1
                    )
        finally:
            await engine.dispose()

    with asyncio.Runner(loop_factory=database_event_loop) as runner:
        runner.run(check())


def test_hybrid_retrieval_uses_persisted_vectors_and_never_returns_other_tenants(
    knowledge_database,
):
    url, (tenant, other) = knowledge_database

    def handler(request):
        texts = json.loads(request.content)["input"]
        # Deterministic orthogonal vectors, isolated from all real embedding endpoints.
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "index": index,
                        "embedding": ([1.0, 0.0] if "Orbit" in value else [0.0, 1.0])
                        + [0.0] * 1022,
                    }
                    for index, value in enumerate(texts)
                ]
            },
        )

    async def check():
        engine = create_async_engine(url)
        try:
            sessions = async_sessionmaker(engine)
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                embedding = EmbeddingProvider(
                    client, "https://embedding.example/v1", "test", "test"
                )
                store = KnowledgeStore(sessions, embedding)
                for value in ("Orbit X200 pricing USD 49", "轨道产品采用每月订阅模式。"):
                    assert (
                        await store.ingest(
                            tenant, value, source_kind="source", source_ref={"owner": "self"}
                        )
                        == 1
                    )
                assert (
                    await store.ingest(
                        other,
                        "Orbit 租户私有资料",
                        source_kind="report",
                        source_ref={"owner": "other"},
                    )
                    == 1
                )
                rows = await store.search(tenant, "Orbit X200")
                assert rows[0]["chunk_text"] == "Orbit X200 pricing USD 49"
                assert rows[0]["matched_by"] == "both"
                assert all(row["source_ref"] == {"owner": "self"} for row in rows)
                rows = await store.search(tenant, "中文语义提问", limit=1)
                assert rows[0]["chunk_text"] == "轨道产品采用每月订阅模式。"
                assert rows[0]["matched_by"] == "vector"
                async with sessions() as db:
                    assert (
                        await db.scalar(
                            select(func.count())
                            .select_from(KnowledgeChunk)
                            .where(
                                KnowledgeChunk.tenant_id == tenant,
                                KnowledgeChunk.embedding.is_not(None),
                            )
                        )
                        == 2
                    )
        finally:
            await engine.dispose()

    with asyncio.Runner(loop_factory=database_event_loop) as runner:
        runner.run(check())
