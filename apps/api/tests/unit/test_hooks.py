import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.agent.hooks import ACTIVE_NODE, HookRegistry
from app.agent.runtime.context import NodeContext
from app.agent.runtime.contracts import ModelReply
from app.agent.runtime.graph import observed
from app.core.config import Settings
from app.infrastructure.knowledge_hooks import register_evidence_ingestion_hook
from app.infrastructure.providers.chat import ProviderError

POINTS = (
    "run_started",
    "run_finished",
    "before_node",
    "after_node",
    "before_model",
    "after_model",
    "before_tool",
    "after_tool",
)


def node_context(hooks=None):
    store = SimpleNamespace(
        run_id=uuid4(),
        context=SimpleNamespace(tenant_id=uuid4()),
        events=SimpleNamespace(
            emit=AsyncMock(),
            start_step=AsyncMock(return_value=uuid4()),
            finish_step=AsyncMock(),
            start_tool=AsyncMock(return_value=uuid4()),
            finish_tool=AsyncMock(),
        ),
        audit=AsyncMock(),
    )
    model = SimpleNamespace(
        generate=AsyncMock(return_value=ModelReply(data={"ok": True}, model="fixture"))
    )
    tools = SimpleNamespace(execute=AsyncMock(return_value=[{"value": "private-output"}]))
    return NodeContext(
        store,
        model,
        tools,
        {"fixture": {"allowed_tools": ["fixture"], "kind": "scenario"}},
        hooks=hooks,
    )


async def test_registry_runs_hooks_serially_in_registration_order_and_only_for_point():
    hooks, calls = HookRegistry(), []

    async def first(ctx):
        calls.append("first_start")
        await asyncio.sleep(0)
        calls.append("first_end")

    async def second(ctx):
        calls.append("second")

    hooks.register("before_node", first)
    hooks.register("before_node", second)
    hooks.register("after_node", second)
    await hooks.emit("before_node", {})
    assert calls == ["first_start", "first_end", "second"]


async def test_context_is_a_detached_deeply_readonly_snapshot():
    hooks, seen = HookRegistry(), []
    payload = {"payload": {"refs": ["original"]}}

    async def observe(ctx):
        with pytest.raises(TypeError):
            ctx["run_id"] = "changed"
        with pytest.raises(TypeError):
            ctx["payload"]["refs"][0] = "changed"
        payload["payload"]["refs"].append("later")
        seen.append(ctx["payload"]["refs"])

    hooks.register("after_node", observe)
    await hooks.emit("after_node", payload)
    assert seen == [("original",)]


@pytest.mark.parametrize("failure", [RuntimeError("private-secret"), asyncio.CancelledError()])
async def test_hook_failure_is_isolated_and_logs_no_exception_payload(failure, caplog):
    hooks, later = HookRegistry(), AsyncMock()

    async def broken(ctx):
        raise failure

    hooks.register("after_node", broken)
    hooks.register("after_node", later)
    await hooks.emit("after_node", {})
    later.assert_awaited_once()
    assert "hook_failed" in caplog.text and "private-secret" not in caplog.text


async def test_hook_timeout_does_not_wait_for_cancellation_suppression(caplog):
    hooks, release, exited = HookRegistry(timeout_seconds=0.01), asyncio.Event(), asyncio.Event()
    later = AsyncMock()

    async def slow(ctx):
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await release.wait()
        finally:
            exited.set()

    hooks.register("after_node", slow)
    hooks.register("after_node", later)
    try:
        async with asyncio.timeout(0.5):
            await hooks.emit("after_node", {})
        later.assert_awaited_once()
        assert not exited.is_set() and "hook_timed_out" in caplog.text
    finally:
        release.set()
        await asyncio.wait_for(exited.wait(), 0.5)


async def test_cancelling_the_run_cancels_active_hook_and_preserves_cancellation():
    hooks, entered, exited = HookRegistry(), asyncio.Event(), asyncio.Event()

    async def slow(ctx):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            exited.set()

    hooks.register("before_node", slow)
    task = asyncio.create_task(hooks.emit("before_node", {}))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.wait_for(exited.wait(), 0.5)


@pytest.mark.parametrize("with_hooks", [False, True])
async def test_node_model_and_tool_hooks_preserve_outputs_audits_and_events(with_hooks):
    hooks, seen = HookRegistry(), []

    async def record(ctx):
        seen.append(ctx)

    if with_hooks:
        for point in POINTS:
            hooks.register(point, record)
    context = node_context(hooks)

    async def node(state):
        output = await context.call(
            "analyst", "private-instructions", {"secret": "private-input"}, {}
        )
        assert output == {"ok": True}
        assert await context.tool("fixture", {"api_key": "private-key"}, "fixture") == [
            {"value": "private-output"}
        ]
        return {"product_ref": "saved-artifact"}

    result = await observed(context, "product", node)({})
    assert result == {"product_ref": "saved-artifact"}
    assert context.store.audit.await_count == 2
    context.store.events.start_step.assert_awaited_once_with("product")
    assert context.store.events.finish_step.await_args.args[1:] == (
        "product",
        "completed",
        {"product_ref": "saved-artifact"},
    )
    context.store.events.start_tool.assert_awaited_once_with(
        "fixture", {"api_key": "private-key"}, idempotency_key=None
    )
    context.store.events.finish_tool.assert_awaited_once()
    assert ACTIVE_NODE.get() is None
    assert [ctx["point"] for ctx in seen] == (
        ["before_node", "before_model", "after_model", "before_tool", "after_tool", "after_node"]
        if with_hooks
        else []
    )
    if with_hooks:
        assert all(ctx["node"] == "product" for ctx in seen)
        assert all(ctx["run_id"] == str(context.store.run_id) for ctx in seen)
        assert all(ctx["tenant_id"] == str(context.store.context.tenant_id) for ctx in seen)
        assert seen[1]["role"] == "analyst" and seen[3]["tool"] == "fixture"
        assert not any(
            secret in repr(seen)
            for secret in ("private-instructions", "private-input", "private-key", "private-output")
        )


@pytest.mark.parametrize("boundary", ["node", "model", "tool"])
@pytest.mark.parametrize("cancelled", [False, True])
async def test_after_hooks_report_original_failure_or_cancellation(boundary, cancelled):
    hooks, seen = HookRegistry(), []

    async def record(ctx):
        seen.append(ctx)
        raise RuntimeError("observer failed")

    hooks.register("after_" + boundary, record)
    context = node_context(hooks)
    error = asyncio.CancelledError() if cancelled else ProviderError("original_error")

    async def broken(state):
        raise error

    if boundary == "model":
        context.model.generate.side_effect = error
        operation = context.call("analyst", "fixture", {}, {})
    elif boundary == "tool":
        context.tools.execute.side_effect = error
        operation = context.tool("fixture", {}, "fixture")
    else:
        operation = observed(context, "collector", broken)({})
    with pytest.raises(type(error)):
        await operation
    assert len(seen) == 1
    assert seen[0]["status"] == ("cancelled" if cancelled else "failed")
    assert ACTIVE_NODE.get() is None


async def test_skipped_idempotent_tool_call_has_no_execution_hooks():
    hooks, callback = HookRegistry(), AsyncMock()
    hooks.register("before_tool", callback)
    hooks.register("after_tool", callback)
    context = node_context(hooks)
    context.store.events.start_tool.return_value = None
    assert await context.tool("fixture", {}, "fixture", idempotency_key="existing") == []
    callback.assert_not_awaited()
    context.tools.execute.assert_not_awaited()


@pytest.mark.parametrize("failure", [False, True])
async def test_after_node_evidence_consumer_uses_persisted_tenant_scoped_evidence(failure):
    hooks = HookRegistry()
    context = node_context(hooks)
    evidence_id = uuid4()
    evidence = SimpleNamespace(
        id=evidence_id,
        excerpt="Persisted fixture evidence",
        category="product",
        locator_json={"competitor_name": "Fixture", "search_result": {"authority": 4}},
    )
    source = SimpleNamespace(canonical_url="https://fixture.example", origin_type="search_content")
    db, sessions = AsyncMock(), MagicMock()
    sessions.return_value.__aenter__.return_value = db
    db.execute.return_value = SimpleNamespace(all=lambda: [(evidence, source)])
    knowledge = SimpleNamespace(
        sessions=sessions,
        ingest=AsyncMock(side_effect=ProviderError("embedding_timeout") if failure else None),
    )
    register_evidence_ingestion_hook(hooks, knowledge)

    async def collector(state):
        knowledge.ingest.assert_not_awaited()
        return {"evidence_ids": [str(evidence_id)]}

    assert await observed(context, "collector", collector)({}) == {
        "evidence_ids": [str(evidence_id)]
    }
    args, kwargs = knowledge.ingest.await_args
    assert args == (context.store.context.tenant_id, evidence.excerpt)
    assert kwargs["source_kind"] == "evidence"
    assert kwargs["source_ref"] == {
        "run_id": str(context.store.run_id),
        "evidence_id": str(evidence_id),
        "url": source.canonical_url,
        "category": "product",
        "competitor_name": "Fixture",
        "origin": "search_content",
        "published_at": None,
        "rerank_score": None,
        "authority": 4,
    }
    statement = db.execute.await_args.args[0].compile(dialect=postgresql.dialect())
    assert "evidence.tenant_id =" in str(statement) and "evidence.run_id =" in str(statement)
    assert "sources.tenant_id = evidence.tenant_id" in str(statement)
    assert context.store.context.tenant_id in statement.params.values()
    assert context.store.run_id in statement.params.values()
    db.execute.reset_mock()
    knowledge.ingest.reset_mock()
    await observed(context, "writer", collector)({})
    db.execute.assert_not_awaited()
    knowledge.ingest.assert_not_awaited()


async def test_empty_registry_schedules_nothing_and_needs_no_store_identity(monkeypatch):
    hooks = HookRegistry()
    schedule = MagicMock(side_effect=AssertionError("unexpected task"))
    monkeypatch.setattr(asyncio, "create_task", schedule)
    context = NodeContext(None, None, None, {})
    for point in POINTS:
        assert not hooks.has_hooks(point)
        await hooks.emit(point, {})
        await context.emit_hook(point)
    schedule.assert_not_called()


async def test_parallel_nodes_keep_their_model_hook_identity_separate():
    hooks, seen = HookRegistry(), []
    context = node_context(hooks)
    both_started = asyncio.Event()
    active = set()

    async def record(ctx):
        seen.append((ctx["node"], ctx["point"]))

    for point in ["before_node", "before_model", "after_model", "after_node"]:
        hooks.register(point, record)

    def node(name):
        async def execute(state):
            active.add(name)
            if len(active) == 2:
                both_started.set()
            await asyncio.wait_for(both_started.wait(), 0.5)
            assert ACTIVE_NODE.get() == name
            await context.call("analyst", "fixture", {}, {})
            assert ACTIVE_NODE.get() == name
            return {}

        return execute

    await asyncio.gather(
        *(observed(context, name, node(name))({}) for name in ["product", "market"])
    )
    for name in ["product", "market"]:
        assert [point for node_name, point in seen if node_name == name] == [
            "before_node",
            "before_model",
            "after_model",
            "after_node",
        ]
    assert ACTIVE_NODE.get() is None


@pytest.mark.parametrize("enabled", [False, True])
def test_startup_shares_registry_and_only_registers_explicit_consumers(monkeypatch, enabled):
    from app import main

    resources = SimpleNamespace(
        sessions=MagicMock(),
        check_migration=AsyncMock(side_effect=RuntimeError("fixture")),
        close=AsyncMock(),
        redis=AsyncMock(),
    )
    monkeypatch.setattr(main, "Resources", lambda _: resources)
    hooks = HookRegistry()
    settings = Settings(
        _env_file=None,
        app_env="test",
        runtime_hooks=(["knowledge_evidence_ingest"] if enabled else []),
    )
    with TestClient(main.create_app(settings, hooks=hooks)) as client:
        assert client.app.state.hooks is client.app.state.executor.runner.hooks is hooks
        assert hooks.has_hooks("after_node") is enabled
        assert all(not hooks.has_hooks(point) for point in POINTS if point != "after_node")


@pytest.mark.parametrize("outcome", ["completed", "failed", "cancelled", "timeout"])
@pytest.mark.parametrize("broken_hooks", [False, True])
async def test_run_hooks_bracket_real_execution_and_terminal_persistence(
    monkeypatch, outcome, broken_hooks
):
    from app.agent.runtime import executor

    hooks, seen = HookRegistry(), []
    context = node_context(hooks)
    store = context.store
    tenant = SimpleNamespace(tenant_id=store.context.tenant_id, user_id=uuid4())
    run = SimpleNamespace(
        id=store.run_id, project_id=uuid4(), thread_id=uuid4(), request_json={}, status="pending"
    )
    store.run = AsyncMock(return_value=run)
    store.definitions = AsyncMock(return_value=context.definitions)
    store.status = AsyncMock()
    store.artifacts = AsyncMock(return_value={})
    store.rows = AsyncMock(return_value=[])
    store.evidence = AsyncMock(return_value=[{"id": str(uuid4())}])
    store.save_report = AsyncMock(return_value=uuid4())
    draft = SimpleNamespace(status="partial", limitations=[])
    monkeypatch.setattr(executor, "ResearchStore", lambda *args: store)
    monkeypatch.setattr(
        executor,
        "ReportingNodes",
        lambda *args: SimpleNamespace(build_draft=AsyncMock(return_value=draft)),
    )
    monkeypatch.setattr(executor, "find_run_checkpoint", AsyncMock(return_value=None))

    @asynccontextmanager
    async def checkpoint(settings):
        yield object()

    monkeypatch.setattr(executor, "postgres_checkpoint", checkpoint)

    async def record(ctx):
        seen.append(ctx)
        if ctx["point"] == "run_finished":
            store.status.assert_awaited_once()
        if broken_hooks:
            raise RuntimeError("optional observer")

    for point in POINTS:
        hooks.register(point, record)

    def graph(node_ctx, *args):
        assert node_ctx.hooks is hooks

        async def invoke(state, *args, **kwargs):
            if outcome == "failed":
                raise ProviderError("fixture_failure")
            if outcome == "cancelled":
                raise asyncio.CancelledError()
            if outcome == "timeout":
                raise TimeoutError()

            async def node(state):
                await node_ctx.call("analyst", "fixture", {}, {})
                await node_ctx.tool("fixture", {}, "fixture")
                return {"status": "completed"}

            return {**state, **await observed(node_ctx, "product", node)(state)}

        return SimpleNamespace(ainvoke=invoke)

    monkeypatch.setattr(executor, "build_graph", graph)
    context.tools.knowledge = None
    runner = executor.ResearchRunner(
        SimpleNamespace(sessions=MagicMock()),
        Settings(_env_file=None),
        context.model,
        context.tools,
        hooks=hooks,
    )
    runner.claim = AsyncMock(return_value=True)
    result = await runner.execute(tenant, store.run_id)
    expected = {
        "completed": "completed",
        "failed": "needs_review",
        "timeout": "needs_review",
        "cancelled": "cancelled",
    }[outcome]
    assert result["status"] == expected
    assert seen[0]["point"] == "run_started" and seen[-1]["point"] == "run_finished"
    assert seen[-1]["status"] == expected
    assert all(item["run_id"] == str(store.run_id) for item in seen)
    assert all(item["tenant_id"] == str(tenant.tenant_id) for item in seen)
    assert [item["point"] for item in seen] == (
        [
            "run_started",
            "before_node",
            "before_model",
            "after_model",
            "before_tool",
            "after_tool",
            "after_node",
            "run_finished",
        ]
        if outcome == "completed"
        else ["run_started", "run_finished"]
    )
    seen.clear()
    store.status.reset_mock()
    runner.claim.return_value = False
    assert await runner.execute(tenant, store.run_id) == {
        "run_id": str(store.run_id),
        "status": "pending",
    }
    assert seen == []
    store.status.assert_not_awaited()
