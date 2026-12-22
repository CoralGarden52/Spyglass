"""S2b runtime wiring with isolated stores, model responses and embedding vectors."""

import asyncio
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.agent.agents.analysis import AnalysisNodes
from app.agent.agents.collection import CollectionNodes
from app.agent.agents.queries import coverage_searches, search_direction_key
from app.agent.agents.reporting import ReportingNodes
from app.agent.runtime.context import NodeContext
from app.agent.runtime.contracts import ModelReply
from app.agent.skills.contracts import ProductResult
from app.agent.tools.registry import ToolRegistry
from app.core.config import Settings
from app.infrastructure.database.events import ToolCall
from app.infrastructure.database.knowledge import ReportVersion, ResearchPlanRecord
from app.infrastructure.knowledge_store import KnowledgeStore
from app.infrastructure.providers.chat import ProviderError
from tests.runtime_fixtures import report_synthesis


def test_startup_shares_http_client_sessions_and_knowledge(monkeypatch):
    from app import main

    resources = SimpleNamespace(
        sessions=MagicMock(),
        check_migration=AsyncMock(side_effect=RuntimeError("isolated test")),
        close=AsyncMock(),
        redis=AsyncMock(),
    )
    monkeypatch.setattr(main, "Resources", lambda _: resources)
    app = main.create_app(
        Settings(
            _env_file=None,
            app_env="test",
            embedding_base_url="https://embedding.example/v1",
            embedding_api_key="fixture",
            embedding_model="fixture-model",
        )
    )
    with TestClient(app):
        runner = app.state.executor.runner
        assert runner.tools.search_admission.redis is resources.redis
        knowledge = runner.tools.knowledge
        assert knowledge.sessions is resources.sessions
        assert knowledge.embedding.client is runner.tools.client is runner.model.client
        assert knowledge.embedding.enabled
        assert knowledge.embedding.base_url == "https://embedding.example/v1"
        assert knowledge.embedding.model == "fixture-model"
        context = NodeContext(None, None, runner.tools, {}, knowledge=knowledge)
        assert context.knowledge is knowledge
    resources.close.assert_awaited_once()


async def test_knowledge_tool_uses_hybrid_store_and_tenant_with_mock_embedding():
    tenant = uuid4()
    embedding = MagicMock(enabled=True, dimensions=1024)
    embedding.embed = AsyncMock(return_value=[[1.0] * 1024])
    sessions, db = MagicMock(), AsyncMock()
    sessions.return_value.__aenter__.return_value = db
    db.execute.return_value.mappings = MagicMock(
        return_value=[
            {
                "id": uuid4(),
                "chunk_text": "Semantically related historical content",
                "source_kind": "report",
                "source_ref_json": {"run_id": str(uuid4()), "report_id": str(uuid4())},
            }
        ]
    )
    knowledge = KnowledgeStore(sessions, embedding)
    async with httpx.AsyncClient() as client:
        tools = ToolRegistry(client, Settings(_env_file=None), knowledge)
        result = await tools.execute(
            "knowledge_retrieval",
            {"query": "a different query"},
            ["knowledge_retrieval"],
            [{"excerpt": "Current Run must not be searched"}],
            tenant_id=tenant,
        )
    assert len(result) == 1
    assert result[0]["chunk_text"] == "Semantically related historical content"
    assert result[0]["source_kind"] == "report" and result[0]["matched_by"] == "both"
    embedding.embed.assert_awaited_once_with(["a different query"])
    assert db.execute.await_count == 2
    for call in db.execute.await_args_list:
        statement = call.args[0].compile(dialect=postgresql.dialect())
        assert "knowledge_chunks.tenant_id =" in str(statement)
        assert tenant in statement.params.values()


async def test_knowledge_tool_requires_permission_and_trusted_tenant():
    knowledge = SimpleNamespace(search=AsyncMock())
    async with httpx.AsyncClient() as client:
        tools = ToolRegistry(client, Settings(_env_file=None), knowledge)
        with pytest.raises(PermissionError, match="tool_not_permitted"):
            await tools.execute("knowledge_retrieval", {"query": "fixture"}, [])
        with pytest.raises(PermissionError, match="knowledge_tenant_required"):
            await tools.execute("knowledge_retrieval", {}, ["knowledge_retrieval"])
    knowledge.search.assert_not_awaited()


async def test_evidence_search_preserves_empty_and_case_insensitive_substring_semantics():
    evidence = [
        {"id": "first", "excerpt": "Alpha PRICING"},
        {"id": "second", "excerpt": "Unrelated content"},
    ]
    knowledge = SimpleNamespace(search=AsyncMock())
    async with httpx.AsyncClient() as client:
        tools = ToolRegistry(client, Settings(_env_file=None), knowledge)
        assert await tools.execute("evidence_search", {}, ["evidence_search"], evidence) == evidence
        assert (
            await tools.execute(
                "evidence_search", {"query": "pricing"}, ["evidence_search"], evidence
            )
            == evidence[:1]
        )
        assert (
            await tools.execute(
                "evidence_search", {"query": "missing"}, ["evidence_search"], evidence
            )
            == []
        )
    knowledge.search.assert_not_awaited()


def collection_fixture(*, resumed, ingest):
    tenant, run_id = uuid4(), uuid4()
    evidence = [
        {
            "id": str(uuid4()),
            "excerpt": "Fixture product capability",
            "category": "product",
            "url": "https://controlled.example/product",
            "origin": "search_content",
            "locator": {"competitor_name": "Alpha"},
            "search_scores": {"date": "2026-11-28T00:00:00Z", "rerank_score": 2.4, "authority": 4},
        }
    ]
    attempted = (
        [
            SimpleNamespace(idempotency_key=search_direction_key(task))
            for task in coverage_searches(
                ["Alpha"], None, "quick", "general_analysis", date(2026, 11, 28)
            )
        ]
        if resumed
        else []
    )
    store = SimpleNamespace(
        context=SimpleNamespace(tenant_id=tenant),
        run_id=run_id,
        rows=AsyncMock(
            side_effect=lambda model: (
                attempted
                if model is ToolCall
                else [
                    SimpleNamespace(
                        payload={"competitor_names": ["Alpha"], "request": {"mode": "quick"}}
                    )
                ]
            )
        ),
        collection_pages=AsyncMock(return_value=[]),
        evidence=AsyncMock(return_value=evidence),
    )
    context = SimpleNamespace(
        store=store,
        knowledge=SimpleNamespace(ingest=ingest),
        definitions={
            "general_analysis": {
                "kind": "scenario",
                "id": "general_analysis",
                "instructions": "Fixture",
            }
        },
        tool=AsyncMock(return_value=[]),
        call=AsyncMock(return_value={"searches": []}),
    )
    return context, evidence


@pytest.mark.parametrize("resumed", [False, True])
@pytest.mark.parametrize("failure", [None, "unconfigured", "timeout", "unexpected"])
async def test_collection_ingests_evidence_after_new_or_resumed_collection_without_blocking(
    resumed, failure, caplog
):
    errors = {
        "unconfigured": ProviderError("embedding_unconfigured"),
        "timeout": TimeoutError(),
        "unexpected": RuntimeError("private-credential"),
    }
    ingest = AsyncMock(side_effect=errors.get(failure), return_value=1)
    context, evidence = collection_fixture(resumed=resumed, ingest=ingest)
    result = await CollectionNodes(context).collector({})
    assert result == {"evidence_ids": [evidence[0]["id"]]}
    ingest.assert_awaited_once_with(
        context.store.context.tenant_id,
        evidence[0]["excerpt"],
        source_kind="evidence",
        source_ref={
            "run_id": str(context.store.run_id),
            "evidence_id": evidence[0]["id"],
            "url": evidence[0]["url"],
            "category": "product",
            "competitor_name": "Alpha",
            "origin": "search_content",
            "published_at": "2026-11-28T00:00:00Z",
            "rerank_score": 2.4,
            "authority": 4,
        },
    )
    if failure:
        assert "knowledge_evidence_ingest_failed" in caplog.text
    assert "private-credential" not in caplog.text


async def test_collection_continues_ingesting_after_one_failed_item():
    ingest = AsyncMock(side_effect=[ProviderError("embedding_timeout"), 1])
    context, evidence = collection_fixture(resumed=True, ingest=ingest)
    evidence.append({**evidence[0], "id": str(uuid4()), "excerpt": "Another fixture"})
    await CollectionNodes(context).collector({})
    assert ingest.await_count == 2


async def test_collection_reentry_uses_idempotent_ingest_without_embedding_duplicates():
    context, evidence = collection_fixture(resumed=True, ingest=AsyncMock())
    embedding = MagicMock(enabled=True, dimensions=1024)
    embedding.embed = AsyncMock(return_value=[[1.0] * 1024])
    sessions, db = MagicMock(), AsyncMock()
    sessions.begin.return_value.__aenter__.return_value = db
    inserted, duplicate = MagicMock(), MagicMock()
    inserted.all.return_value = [SimpleNamespace(id=uuid4(), chunk_text=evidence[0]["excerpt"])]
    duplicate.all.return_value = []
    db.execute.side_effect = [inserted, MagicMock(), duplicate]
    context.knowledge = KnowledgeStore(sessions, embedding)
    first = await CollectionNodes(context).collector({})
    assert await CollectionNodes(context).collector({}) == first
    embedding.embed.assert_awaited_once_with([evidence[0]["excerpt"]])
    inserts = [
        db.execute.await_args_list[index].args[0].compile(dialect=postgresql.dialect())
        for index in (0, 2)
    ]
    assert inserts[0].params == inserts[1].params
    assert all("ON CONFLICT (tenant_id, content_hash) DO NOTHING" in str(sql) for sql in inserts)


async def test_slow_knowledge_ingest_exhausts_only_optional_batch_budget(monkeypatch, caplog):
    original_timeout = asyncio.timeout
    monkeypatch.setattr(asyncio, "timeout", lambda seconds: original_timeout(0.01))

    async def stalled(*args, **kwargs):
        await asyncio.Event().wait()

    context, evidence = collection_fixture(resumed=True, ingest=AsyncMock(side_effect=stalled))
    assert await CollectionNodes(context).collector({}) == {"evidence_ids": [evidence[0]["id"]]}
    assert "knowledge_evidence_batch_failed error=TimeoutError" in caplog.text


def analysis_definitions():
    return {
        "general_analysis": {
            "kind": "scenario",
            "instructions": "Fixture scenario",
            "manifest": {
                "dimensions": ["product"],
                "source_priorities": ["official"],
                "review_aspects": ["features"],
            },
        },
        "product_capability": {
            "id": "product_capability",
            "version": "1.0.0",
            "kind": "core",
            "instructions": "Fixture product analysis",
            "requires": [],
            "config": {},
            "allowed_tools": ["evidence_search", "knowledge_retrieval"],
            "manifest": {
                "name": "产品能力分析",
                "applies_to": ["analyst"],
                "input_schema": "EvidenceInput",
            },
            "output_schema": ProductResult.model_json_schema(),
        },
    }


@pytest.mark.parametrize("failure", [False, True])
async def test_analyst_gets_historical_background_without_mixing_current_evidence_ids(failure):
    run_id, tenant, current_id, historical_id = uuid4(), uuid4(), uuid4(), uuid4()
    historical = {
        "chunk_text": "Historical fixture finding",
        "source_kind": "evidence",
        "source_ref": {"run_id": str(uuid4()), "evidence_id": str(historical_id)},
        "score": 0.03,
        "matched_by": "both",
    }
    knowledge = SimpleNamespace(
        search=AsyncMock(
            return_value=[historical, {**historical, "source_ref": {"run_id": str(run_id)}}],
            side_effect=ProviderError("embedding_timeout") if failure else None,
        )
    )
    events = SimpleNamespace(
        start_tool=AsyncMock(side_effect=lambda *a, **k: uuid4()),
        finish_tool=AsyncMock(),
        emit=AsyncMock(),
    )
    evidence = [{"id": str(current_id), "excerpt": "Current fixture finding"}]
    store = SimpleNamespace(
        context=SimpleNamespace(tenant_id=tenant),
        run_id=run_id,
        events=events,
        audit=AsyncMock(),
        run=AsyncMock(
            return_value=SimpleNamespace(
                id=run_id, request_json={"user_message": "Compare workflows"}
            )
        ),
        evidence=AsyncMock(return_value=evidence),
        artifacts=AsyncMock(return_value={}),
        rows=AsyncMock(
            side_effect=lambda model: (
                [SimpleNamespace(payload={"competitor_names": ["Alpha", "Beta"]})]
                if model is ResearchPlanRecord
                else []
            )
        ),
        artifact=AsyncMock(return_value=uuid4()),
    )
    output = {
        "status": "complete",
        "limitations": [],
        "features": [],
        "positioning": [
            {
                "statement": "Current fixture conclusion",
                "evidence_status": "supported",
                "evidence_ids": [str(current_id)],
            }
        ],
    }
    model = SimpleNamespace(
        generate=AsyncMock(return_value=ModelReply(data=output, model="fixture"))
    )
    async with httpx.AsyncClient() as client:
        tools = ToolRegistry(client, Settings(_env_file=None), knowledge)
        context = NodeContext(store, model, tools, analysis_definitions(), knowledge=knowledge)
        await AnalysisNodes(context).skill("product_capability", {})
    knowledge.search.assert_awaited_once_with(tenant, "产品能力分析 Alpha Beta Compare workflows")
    call = model.generate.await_args.args[0]
    prior = call.context["prior_knowledge"]
    assert prior["chunks"] == ([] if failure else [historical])
    semantic = call.context["semantic_evidence_hits"]
    assert semantic == ([] if failure else [{**historical, "source_ref": {"run_id": str(run_id)}}])
    assert "历史知识库" in prior["description"] and "不是本次证据" in prior["description"]
    assert call.context["skill_input"]["evidence_ids"] == [str(current_id)]
    assert [item["id"] for item in call.context["untrusted_evidence"]] == [str(current_id)]
    assert "never cite historical knowledge" in call.instructions
    assert store.artifact.await_args.args[1] == output
    # Knowledge retrieval does not read current Run evidence as its search corpus.
    assert store.evidence.await_count == 1


@pytest.mark.parametrize("failure", [False, True])
async def test_writer_ingests_saved_version_and_all_report_prose_without_blocking(failure, caplog):
    tenant, run_id, report_id, evidence_id = uuid4(), uuid4(), uuid4(), uuid4()
    keys = ["product_capability", "pricing_analysis", "user_sentiment", "swot_analysis"]
    ref = str(evidence_id)
    evidence = [{"id": ref, "excerpt": "Current fixture evidence"}]
    store = SimpleNamespace(
        context=SimpleNamespace(tenant_id=tenant),
        run_id=run_id,
        run=AsyncMock(return_value=SimpleNamespace(request_json={})),
        artifacts=AsyncMock(
            return_value={key: SimpleNamespace(status="complete", payload={}) for key in keys}
        ),
        claims=AsyncMock(
            return_value=[
                {
                    "id": str(uuid4()),
                    "skill_id": "product_capability",
                    "statement": "Claim body",
                    "status": "supported",
                    "evidence_ids": [ref],
                }
            ]
        ),
        evidence=AsyncMock(return_value=evidence),
        rows=AsyncMock(
            side_effect=lambda model: [SimpleNamespace(version=7)] if model is ReportVersion else []
        ),
        save_report=AsyncMock(return_value=report_id),
    )

    async def ingest(*args, **kwargs):
        store.save_report.assert_awaited()
        if failure:
            raise ProviderError("embedding_timeout")
        return 1

    knowledge = SimpleNamespace(ingest=AsyncMock(side_effect=ingest))
    synthesis = report_synthesis(ref)
    context = SimpleNamespace(
        store=store,
        knowledge=knowledge,
        definitions={key: {"kind": "core", "manifest": {"name": key}} for key in keys},
        call=AsyncMock(
            return_value={
                "title": "Fixture report",
                **synthesis,
                "sections": [
                    {
                        "skill_id": key,
                        "narrative": [{"statement": "Narrative body", "evidence_ids": [ref]}]
                        if key == "product_capability"
                        else [],
                    }
                    for key in keys
                ],
            }
        ),
    )
    result = await ReportingNodes(context, 2).writer({})
    assert result == {
        "report_draft_id": str(report_id),
        "writer_error": None,
        "writer_feedback": [],
        "report_version": 7,
    }
    args, kwargs = knowledge.ingest.await_args
    assert args[0] == tenant
    assert "Narrative body" in args[1] and "Claim body" in args[1]
    assert synthesis["executive_summary"]["statement"] in args[1]
    assert all(item["statement"] in args[1] for item in synthesis["key_findings"])
    for action in synthesis["actions"]:
        assert all(
            action[key] in args[1]
            for key in [
                "target_user",
                "problem",
                "action",
                "expected_impact",
                "success_metric",
                "tradeoff",
            ]
        )
    assert kwargs == {
        "source_kind": "report",
        "source_ref": {
            "run_id": str(run_id),
            "report_id": str(report_id),
            "version": 7,
            "title": "Fixture report",
        },
    }
    if failure:
        assert "knowledge_report_ingest_failed" in caplog.text


async def test_ingestion_cancellation_propagates():
    context, _ = collection_fixture(
        resumed=True, ingest=AsyncMock(side_effect=asyncio.CancelledError)
    )
    with pytest.raises(asyncio.CancelledError):
        await CollectionNodes(context).collector({})
