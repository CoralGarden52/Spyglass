"""Controlled report-question pipeline; no network or paid provider requests."""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.runtime.contracts import ModelReply
from app.agent.tools.registry import ToolRegistry
from app.application.auth import TenantContext
from app.application.question import QuestionService, question_query
from app.application.research import fingerprint
from app.core import dependencies
from app.core.config import Settings
from app.core.security import digest
from app.domain.errors import DomainError
from app.domain.question import QuestionRequest
from app.domain.schemas import Identity, TenantView, UserView
from app.infrastructure.database.workspace import WorkspaceCommand
from app.infrastructure.knowledge_store import KnowledgeStore
from app.infrastructure.providers.chat import ProviderError
from app.main import create_app

PAYLOAD = {"quoted_text": "Orbit 的团队版价格为每月二十美元", "question": "现在的价格是多少"}


@pytest.fixture
def pipeline():
    context = TenantContext(
        session_id=uuid4(),
        csrf_hash=digest("question-csrf"),
        identity=Identity(
            user=UserView(id=uuid4(), email="question@example.com", display_name="测试研究员"),
            tenant=TenantView(id=uuid4(), name="测试空间", role="owner"),
        ),
    )
    thread_id, run_id = uuid4(), uuid4()
    db = MagicMock(spec=AsyncSession)
    db.scalar = AsyncMock(side_effect=[thread_id, None, run_id, thread_id, 4])
    db.execute = AsyncMock(return_value=MagicMock())
    db.commit = AsyncMock()
    tools = MagicMock(spec=ToolRegistry)
    tools.execute = AsyncMock(
        return_value=[
            {
                "url": "https://fixture.example/pricing",
                "title": "Orbit 团队版价格",
                "excerpt": "Orbit 团队版按月计费为 25 USD。",
                "published_at": "2026-11-28T00:00:00Z",
            }
        ]
    )
    tools.knowledge = MagicMock(spec=KnowledgeStore)
    tools.knowledge.search = AsyncMock(return_value=[])

    async def generate(call):
        ids = [row["evidence_id"] for row in call.context["untrusted_evidence"]]
        return ModelReply(
            data={
                "answer_text": "团队版当前价格为 25 USD/月。" + f"[{ids[0]}]"
                if ids
                else "未检索到报价",
                "evidence_ids": ids,
                "limitations": [] if ids else ["未检索到团队版报价"],
            },
            model="controlled-question",
            usage={"total_tokens": 42},
        )

    model = SimpleNamespace(generate=AsyncMock(side_effect=generate))
    service = QuestionService(db, context, model, tools)
    return SimpleNamespace(
        service=service,
        db=db,
        context=context,
        tools=tools,
        model=model,
        thread_id=thread_id,
        run_id=run_id,
    )


@pytest.fixture
def api(pipeline):
    app = create_app(Settings(_env_file=None, app_env="test"))
    app.state.settings = Settings(_env_file=None, app_env="test")
    app.state.executor = SimpleNamespace(runner=pipeline)
    app.dependency_overrides[dependencies.database] = lambda: pipeline.db
    app.dependency_overrides[dependencies.tenant_context] = lambda: pipeline.context
    client = TestClient(app)
    yield client
    client.close()


def headers(**updates):
    return {
        "Origin": "http://127.0.0.1:5173",
        "X-CSRF-Token": "question-csrf",
        "Idempotency-Key": "question-key-01",
        **updates,
    }


def sql(statement):
    return statement.compile(dialect=postgresql.dialect())


async def test_search_knowledge_and_model_produce_atomic_sequenced_messages(pipeline):
    p = pipeline
    result = await p.service.ask(p.thread_id, QuestionRequest(**PAYLOAD), "question-key-01")
    p.tools.execute.assert_awaited_once_with(
        "deepseek_search",
        {"query": question_query(QuestionRequest(**PAYLOAD)), "count": 8},
        ["deepseek_search"],
    )
    p.tools.knowledge.search.assert_awaited_once_with(
        p.context.tenant_id, question_query(QuestionRequest(**PAYLOAD))
    )
    call = p.model.generate.await_args.args[0]
    assert call.max_tokens == 2000 and call.prompt_version == "question-v1"
    actual_ids = {UUID(row["evidence_id"]) for row in call.context["untrusted_evidence"]}
    assert set(result.answer.evidence_ids) == actual_ids
    assert [c.evidence_id for c in result.answer.citations] == result.answer.evidence_ids
    messages = p.db.add_all.call_args.args[0]
    assert [m.sequence for m in messages] == [5, 6]
    assert [m.role for m in messages] == ["user", "assistant"]
    assert [m.id for m in messages] == [result.message_id, result.answer_message_id]
    assert all(m.thread_id == p.thread_id and m.run_id == p.run_id for m in messages)
    assert all(m.tenant_id == p.context.tenant_id for m in messages)
    assert messages[1].content_json["answer"] == result.answer.model_dump(mode="json")
    assert messages[1].content_json["audit"]["usage"] == {"total_tokens": 42}
    assert messages[1].content_json["retrieved_evidence"][0]["url"].endswith("/pricing")
    assert messages[0].content_json["quoted_text"] == PAYLOAD["quoted_text"]
    datetime.fromisoformat(messages[0].content_json["timestamp"])
    receipt = p.db.add.call_args.args[0]
    assert isinstance(receipt, WorkspaceCommand)
    assert receipt.result_json == result.model_dump(mode="json")
    p.db.commit.assert_awaited_once()
    thread_lock = sql(p.db.scalar.await_args_list[-2].args[0])
    assert "FOR UPDATE" in str(thread_lock)
    assert p.context.tenant_id in thread_lock.params.values()


async def test_replay_returns_identical_ids_without_tools_or_new_messages(pipeline):
    p = pipeline
    result = await p.service.ask(p.thread_id, QuestionRequest(**PAYLOAD), "question-key-01")
    receipt = p.db.add.call_args.args[0]
    p.db.scalar.side_effect = [p.thread_id, receipt]
    p.db.add_all.reset_mock()
    p.tools.knowledge = None  # Completed requests replay even after provider config changes.
    replay = await p.service.ask(p.thread_id, QuestionRequest(**PAYLOAD), "question-key-01")
    assert replay == result
    assert p.tools.execute.await_count == p.model.generate.await_count == 1
    p.db.add_all.assert_not_called()


async def test_same_key_different_payload_is_409_before_search(pipeline):
    p = pipeline
    p.db.scalar.side_effect = [
        p.thread_id,
        WorkspaceCommand(request_hash=fingerprint(QuestionRequest(**PAYLOAD))),
    ]
    with pytest.raises(DomainError) as error:
        await p.service.ask(
            p.thread_id, QuestionRequest(**{**PAYLOAD, "question": "免费版呢"}), "question-key-01"
        )
    assert error.value.status == 409
    p.tools.execute.assert_not_awaited()
    p.db.commit.assert_not_awaited()


@pytest.mark.parametrize("failure", ["invented_id", "invalid_schema", "inline_id", "no_basis"])
async def test_invalid_answer_never_saves_messages_or_receipt(pipeline, failure):
    p = pipeline
    data = {"answer_text": "回答", "evidence_ids": [], "limitations": []}
    if failure == "invented_id":
        data["evidence_ids"] = [str(uuid4())]
    elif failure == "invalid_schema":
        data["answer_text"] = 123
    elif failure == "inline_id":
        data["answer_text"] = f"编造的引用 [{uuid4()}]"
        data["limitations"] = ["缺口"]
    p.model.generate.side_effect = None
    p.model.generate.return_value = ModelReply(data=data, model="controlled")
    with pytest.raises(ProviderError, match="question_(invalid_answer|missing_evidence)"):
        await p.service.ask(p.thread_id, QuestionRequest(**PAYLOAD), "question-key-01")
    p.db.add_all.assert_not_called()
    p.db.add.assert_not_called()
    p.db.commit.assert_not_awaited()


async def test_thread_without_run_retains_openable_search_snapshots(pipeline):
    p = pipeline
    p.db.scalar.side_effect = [p.thread_id, None, None, p.thread_id, 0]
    result = await p.service.ask(p.thread_id, QuestionRequest(**PAYLOAD), "question-key-01")
    messages = p.db.add_all.call_args.args[0]
    assert [m.sequence for m in messages] == [1, 2]
    assert all(m.run_id is None for m in messages)
    assert result.answer.citations[0].source_kind == "search"
    snapshot = messages[1].content_json["retrieved_evidence"][0]
    assert snapshot["evidence_id"] == str(result.answer.evidence_ids[0])
    assert snapshot["excerpt"] and snapshot["url"]


async def test_empty_retrieval_keeps_explicit_limitations_and_unknown_usage(pipeline):
    p = pipeline
    p.tools.execute.return_value = []
    p.model.generate.side_effect = None
    p.model.generate.return_value = ModelReply(
        data={
            "answer_text": "未检索到报价",
            "evidence_ids": [],
            "limitations": ["企业版价格未披露"],
        },
        model="controlled",
        usage=None,
    )
    result = await p.service.ask(p.thread_id, QuestionRequest(**PAYLOAD), "question-key-01")
    assert result.answer.citations == result.answer.evidence_ids == []
    assert "企业版价格未披露" in result.answer.text
    assert p.db.add_all.call_args.args[0][1].content_json["audit"]["usage"] is None


async def test_knowledge_references_resolve_under_tenant_and_ignore_unresolvable_ids(pipeline):
    p = pipeline
    evidence_id, foreign_id = uuid4(), uuid4()
    p.tools.knowledge.search.return_value = [
        {"source_ref": {"evidence_id": str(evidence_id)}, "chunk_text": "租户历史知识"},
        {"source_ref": {"evidence_id": str(foreign_id)}, "chunk_text": "其他租户数据"},
        {"source_ref": {"evidence_id": "bad"}, "chunk_text": "错误引用"},
        {"source_ref": {}, "chunk_text": "无引用"},
    ]
    p.db.execute.side_effect = [
        MagicMock(),
        [
            (
                SimpleNamespace(
                    id=evidence_id,
                    excerpt="历史原始证据",
                    created_at=datetime.now(UTC),
                    locator_json={},
                ),
                SimpleNamespace(canonical_url="https://fixture.example/history", title="历史来源"),
            )
        ],
        [],
    ]
    result = await p.service.ask(p.thread_id, QuestionRequest(**PAYLOAD), "question-key-01")
    assert (
        evidence_id in result.answer.evidence_ids and foreign_id not in result.answer.evidence_ids
    )
    cited = next(c for c in result.answer.citations if c.evidence_id == evidence_id)
    assert cited.excerpt == "租户历史知识" and cited.source_kind == "knowledge"
    statement = sql(p.db.execute.await_args_list[1].args[0])
    assert "evidence.tenant_id =" in str(statement)
    assert "sources.tenant_id = evidence.tenant_id" in str(statement)
    assert p.context.tenant_id in statement.params.values()


async def test_related_latest_run_evidence_is_in_context_and_filtered_by_tenant(pipeline):
    p = pipeline
    evidence_id = uuid4()
    p.db.execute.side_effect = [
        MagicMock(),
        [],
        [
            (
                SimpleNamespace(
                    id=evidence_id,
                    excerpt="Orbit 历史定价",
                    created_at=datetime.now(UTC),
                    locator_json={"published_at": "2025-01-01"},
                ),
                SimpleNamespace(canonical_url="https://fixture.example/old", title="历史价格"),
            )
        ],
    ]
    result = await p.service.ask(p.thread_id, QuestionRequest(**PAYLOAD), "question-key-01")
    assert evidence_id in result.answer.evidence_ids
    assert (
        next(c for c in result.answer.citations if c.evidence_id == evidence_id).source_kind
        == "run"
    )
    statement = sql(p.db.execute.await_args_list[2].args[0])
    assert (
        p.run_id in statement.params.values() and p.context.tenant_id in statement.params.values()
    )
    assert "evidence.validity_status =" in str(statement) and "ILIKE" in str(statement)


def test_question_endpoint_returns_contract(api, pipeline):
    response = api.post(
        f"/api/v1/threads/{pipeline.thread_id}/questions", json=PAYLOAD, headers=headers()
    )
    assert response.status_code == 200, response.text
    assert set(response.json()) == {"schema_version", "answer", "message_id", "answer_message_id"}
    assert response.json()["answer"]["citations"]


def test_cross_tenant_or_missing_thread_is_404_before_any_provider_call(api, pipeline):
    pipeline.db.scalar.side_effect = [None]
    response = api.post(f"/api/v1/threads/{uuid4()}/questions", json=PAYLOAD, headers=headers())
    assert response.status_code == 404
    pipeline.tools.execute.assert_not_awaited()
    statement = sql(pipeline.db.scalar.await_args.args[0])
    assert pipeline.context.tenant_id in statement.params.values()


@pytest.mark.parametrize("guard", ["origin", "missing_origin", "csrf", "key", "auth"])
def test_question_endpoint_enforces_existing_write_guards(api, pipeline, guard):
    request_headers = headers()
    if guard == "origin":
        request_headers["Origin"] = "https://untrusted.example"
    elif guard == "missing_origin":
        del request_headers["Origin"]
    elif guard == "csrf":
        request_headers["X-CSRF-Token"] = "bad"
    elif guard == "key":
        del request_headers["Idempotency-Key"]
    else:

        def unauthorized():
            raise DomainError(401, "unauthorized", "请登录")

        api.app.dependency_overrides[dependencies.tenant_context] = unauthorized
    response = api.post(
        f"/api/v1/threads/{pipeline.thread_id}/questions", json=PAYLOAD, headers=request_headers
    )
    assert response.status_code == (401 if guard == "auth" else 422 if guard == "key" else 403)
    pipeline.tools.execute.assert_not_awaited()


def test_missing_real_search_key_returns_explicit_503(api, pipeline):
    # Exercise the real registry configuration check, with transport forbidden.
    async def forbidden(request):
        raise AssertionError("Missing configuration must not issue HTTP requests")

    client = httpx.AsyncClient(transport=httpx.MockTransport(forbidden))
    pipeline.tools = ToolRegistry(
        client, Settings(_env_file=None, deepseek3_api_key=""), pipeline.tools.knowledge
    )
    response = api.post(
        f"/api/v1/threads/{pipeline.thread_id}/questions", json=PAYLOAD, headers=headers()
    )
    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "search_unconfigured"
    assert "DEEPSEEK3_API_KEY" in response.json()["error"]["message"]
    pipeline.db.add_all.assert_not_called()
    asyncio.run(client.aclose())


def test_endpoint_timeout_is_bounded_and_does_not_persist_partial_messages(
    api, pipeline, monkeypatch
):
    async def slow(*args, **kwargs):
        await asyncio.sleep(10)

    pipeline.tools.execute.side_effect = slow
    monkeypatch.setattr("app.api.research.QUESTION_TIMEOUT_SECONDS", 0.01)
    response = api.post(
        f"/api/v1/threads/{pipeline.thread_id}/questions", json=PAYLOAD, headers=headers()
    )
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "question_timeout"
    pipeline.db.add_all.assert_not_called()
    pipeline.db.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "updates",
    [
        {"quoted_text": ""},
        {"question": " "},
        {"quoted_text": "x" * 4001},
        {"question": "x" * 1001},
        {"tenant_id": str(uuid4())},
    ],
)
def test_request_limits_and_extra_fields_are_rejected(updates):
    with pytest.raises(ValidationError):
        QuestionRequest.model_validate({**PAYLOAD, **updates})


def test_long_queries_reserve_quote_keywords_within_tool_budget():
    query = question_query(
        QuestionRequest(question="pricing " * 120, quoted_text="Orbit Team plan")
    )
    assert len(query) <= 128 and "Orbit" in query and "pricing" in query
