"""Native search metadata in a real migrated, tenant-scoped disposable database."""

import asyncio
from uuid import uuid4

import pytest
from conftest import migrate

from app.application.auth import AuthService
from app.application.run_preparation import RunPreparation, RunRequest
from app.domain.search import SearchResultMetadata
from app.infrastructure.database.knowledge import Evidence, Source
from app.infrastructure.research_store import ResearchStore
from tests.integration.test_skill_snapshots import thread
from tests.integration.test_skills import headers, register

pytestmark = pytest.mark.integration


def test_native_metadata_relevance_recency_and_tenant_readback(api_client):
    register(api_client)
    thread_id = thread(api_client)
    token = api_client.cookies["sg_session"]

    async def exercise():
        async with api_client.app.state.resources.sessions() as db:
            context = await AuthService(db, api_client.app.state.settings).resolve(token)
            prepared = await RunPreparation(db, context, api_client.app.state.skills).prepare(
                thread_id, RunRequest(user_message="Isolated native metadata test"), str(uuid4())
            )
        store = ResearchStore(api_client.app.state.resources.sessions, context, prepared.run_id)
        ids = []
        for score, summary, date in [
            (2.4, "Old model summary", "2023-01-01T00:00:00Z"),
            (2.4, "Recent model summary", "2026-10-19T00:00:00Z"),
            (2.4, "Unknown date summary", None),
            (1.4, "Irrelevant summary", "2026-10-20T00:00:00Z"),
            (2.4, "", "2026-10-20T00:00:00Z"),
        ]:
            native = SearchResultMetadata(
                title="TEST FIXTURE",
                url="https://example.com/pricing",
                summary=summary,
                snippet="UI only, never a fallback",
                content="Content is not model evidence",
                rerank_score=score,
                authority=4,
                date=date,
            )
            page = {
                "url": native.url,
                "title": native.title,
                "excerpt": native.summary,
                "origin": "search_summary",
                "published_at": date,
                "search_query": "Product pricing",
                "search_result": native.model_dump(mode="json"),
            }
            evidence_id = await store.save_source(page, "pricing")
            assert await store.save_source(page, "pricing") == evidence_id
            ids.append(str(evidence_id))
        all_rows = await store.rows(Evidence)
        assert len(all_rows) == 5
        assert sum(row.validity_status == "rejected" for row in all_rows) == 2
        usable = await store.evidence()
        assert [row["excerpt"] for row in usable] == [
            "Recent model summary",
            "Old model summary",
            "Unknown date summary",
        ]
        assert all("search_result" not in row["locator"] for row in usable)
        assert usable[0]["search_scores"]["source_confidence"] == 0.86
        assert "UI only" not in str(usable) and "Content is not" not in str(usable)
        return ids

    ids = api_client.portal.call(exercise)
    saved = api_client.get(f"/api/v1/evidence/{ids[1]}").json()["data"]
    assert saved["search_result"]["date"] == "2026-10-19T00:00:00Z"
    assert saved["search_result"]["summary"] == saved["excerpt"]
    assert saved["search_result"]["source_confidence"] == 0.86
    rejected = api_client.get(f"/api/v1/evidence/{ids[3]}").json()["data"]
    assert rejected["validity_status"] == "rejected"
    assert rejected["locator"]["rejection_reason"] == "low_or_unknown_relevance"
    api_client.post("/api/v1/auth/logout", headers=headers(api_client))
    register(api_client, "other-native@example.com")
    for evidence_id in ids:
        assert api_client.get(f"/api/v1/evidence/{evidence_id}").status_code == 404


def test_origin_migration_preserves_existing_summary_and_evidence(api_client):
    register(api_client)
    thread_id = thread(api_client)
    token = api_client.cookies["sg_session"]

    async def prepare():
        async with api_client.app.state.resources.sessions() as db:
            context = await AuthService(db, api_client.app.state.settings).resolve(token)
            run = await RunPreparation(db, context, api_client.app.state.skills).prepare(
                thread_id, RunRequest(user_message="Legacy source migration fixture"), str(uuid4())
            )
        return ResearchStore(api_client.app.state.resources.sessions, context, run.run_id)

    store = api_client.portal.call(prepare)
    url = api_client.app.state.settings.database_url.get_secret_value()
    migrate(url, "downgrade", "0010_knowledge_chunks")
    page = {
        "url": "https://example.com/legacy",
        "excerpt": "Identical legacy summary and body",
        "origin": "search_summary",
    }
    evidence_id = api_client.portal.call(store.save_source, page, "product")
    before = api_client.portal.call(store.rows, Source)[0]

    migrate(url, "upgrade", "head")

    assert api_client.portal.call(store.save_source, page, "product") == evidence_id
    after = api_client.portal.call(store.rows, Source)[0]
    assert (after.id, after.content_hash, after.created_at) == (
        before.id,
        before.content_hash,
        before.created_at,
    )
    body_id = api_client.portal.call(
        store.save_source, {**page, "origin": "search_content"}, "product"
    )
    evidence = api_client.portal.call(store.evidence)
    assert {row["id"] for row in evidence} == {str(evidence_id), str(body_id)}
    legacy = next(row for row in evidence if row["id"] == str(evidence_id))
    assert legacy["source_id"] == str(before.id)
    for saved_id in (evidence_id, body_id):
        assert api_client.get(f"/api/v1/evidence/{saved_id}").status_code == 200


@pytest.mark.parametrize("concurrent", [False, True], ids=["sequential", "concurrent"])
def test_full_text_is_additional_traceable_tenant_scoped_evidence(api_client, concurrent):
    register(api_client)
    thread_id = thread(api_client)
    token = api_client.cookies["sg_session"]

    async def exercise():
        async with api_client.app.state.resources.sessions() as db:
            context = await AuthService(db, api_client.app.state.settings).resolve(token)
            prepared = await RunPreparation(db, context, api_client.app.state.skills).prepare(
                thread_id, RunRequest(user_message="Controlled full-text fixture"), str(uuid4())
            )
        store = ResearchStore(api_client.app.state.resources.sessions, context, prepared.run_id)
        native = SearchResultMetadata(
            title="CONTROLLED FIXTURE",
            url="https://example.com/pricing",
            summary="Identical summary and body",
            content="Identical summary and body",
            rerank_score=2.4,
            authority=4,
        )

        async def save(origin):
            page = {
                "url": native.url,
                "title": native.title,
                "excerpt": native.summary,
                "origin": origin,
                "fetch_url": native.url,
                "search_query": "Fixture pricing",
                "competitor_name": "Fixture",
                "search_result": native.model_dump(mode="json"),
            }
            evidence_id = await store.save_source(page, "pricing")
            assert await store.save_source(page, "pricing") == evidence_id
            return str(evidence_id)

        origins = ["search_summary", "search_content", "web_fetch"]
        if concurrent:
            results = await asyncio.gather(*(save(origin) for origin in origins * 2))
            assert results[:3] == results[3:]
            ids = results[:3]
        else:
            ids = [await save(origin) for origin in origins]
        sources = await store.rows(Source)
        assert len(sources) == 3
        assert len({source.content_hash for source in sources}) == 1
        assert {row.source_id for row in await store.rows(Evidence)} == {
            source.id for source in sources
        }
        evidence = await store.evidence()
        assert len(set(ids)) == len(evidence) == 3
        assert [row["origin"] for row in evidence] == [
            "web_fetch",
            "search_content",
            "search_summary",
        ]
        assert all(row["search_scores"]["rerank_score"] == 2.4 for row in evidence)
        assert all(row["url"] == native.url for row in evidence)
        assert {page["origin"] for page in await store.collection_pages()} == {
            "search_summary",
            "web_fetch",
        }
        return ids

    ids = api_client.portal.call(exercise)
    for evidence_id in ids:
        assert api_client.get(f"/api/v1/evidence/{evidence_id}").status_code == 200
    api_client.post("/api/v1/auth/logout", headers=headers(api_client))
    register(api_client, "other-body@example.com")
    for evidence_id in ids:
        assert api_client.get(f"/api/v1/evidence/{evidence_id}").status_code == 404
