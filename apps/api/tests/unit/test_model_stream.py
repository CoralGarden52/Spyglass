"""Isolated model streams; no external requests or credentials."""

import asyncio
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from app.agent.runtime.context import NodeContext
from app.agent.runtime.contracts import ModelInput, ModelReply
from app.application.run_events import sse_frame
from app.domain.run_schemas import RunEventView
from app.infrastructure.event_store import EventStore
from app.infrastructure.providers.chat import ChatProvider, ProviderError


class MemoryEvents:
    def __init__(self):
        self.rows = []
        self.run_id, self.thread_id = uuid4(), uuid4()
        self.changed = asyncio.Event()

    async def emit(self, kind, payload):
        self.rows.append(
            RunEventView(
                event_id=uuid4(),
                seq=len(self.rows) + 1,
                run_id=self.run_id,
                thread_id=self.thread_id,
                type=kind,
                timestamp=datetime.now(UTC),
                payload=payload,
            )
        )
        self.changed.set()

    async def history(self, after_seq):
        return [row for row in self.rows if row.seq > after_seq]


def node(generate):
    events = MemoryEvents()

    async def audit(**values):
        await events.emit(
            "model.completed",
            {"call_id": str(values["call_id"]), "status": values["status"]},
        )

    store = SimpleNamespace(events=events, audit=AsyncMock(side_effect=audit))
    return NodeContext(store, SimpleNamespace(generate=generate), None, {}), events


async def test_started_precedes_generation_and_completion_uses_same_call_id():
    async def generate(call):
        assert len(events.rows) == 1
        started = events.rows[0]
        assert started.type == "model.started"
        assert started.payload["role"] == "analyst"
        assert started.payload["prompt_version"] == "stream-test-v1"
        assert started.payload["output_schema"] == "Fixture"
        assert started.payload["input_summary"]["item_counts"] == {"items": 2}
        assert started.payload["estimated_max_tokens"] == 6000
        assert "private-context" not in json.dumps(started.payload)
        return ModelReply(data={"ok": True}, model="fixture")

    context, events = node(generate)
    result = await context.call(
        "analyst",
        "JSON",
        {"items": ["private-context", "b"]},
        {"title": "Fixture"},
        version="stream-test-v1",
    )
    assert result == {"ok": True}
    assert [row.type for row in events.rows] == ["model.started", "model.completed"]
    assert events.rows[0].payload["call_id"] == events.rows[-1].payload["call_id"]


async def test_deltas_are_batched_ordered_bounded_and_replayable():
    text = json.dumps({"text": "word " * 2000})

    async def generate(call):
        for offset in range(0, len(text), 4):
            await call.on_delta(text[offset : offset + 4])
        return ModelReply(data=json.loads(text), model="fixture")

    context, events = node(generate)
    await context.call("writer", "JSON", {}, {})
    deltas = [row for row in events.rows if row.type == "model.delta"]
    assert 1 < len(deltas) < len(text) // 80
    assert [row.payload["seq"] for row in deltas] == list(range(1, len(deltas) + 1))
    assert "".join(row.payload["content"] for row in deltas) == text
    assert all(0 < len(row.payload["content"]) <= 4000 for row in deltas)
    assert all(row.payload["finished"] is False for row in deltas)
    assert all(row.payload["role"] == "writer" for row in deltas)
    assert all(row.payload["call_id"] == events.rows[0].payload["call_id"] for row in deltas)
    replay = await events.history(deltas[0].seq)
    assert replay == events.rows[2:]
    assert all(f"id: {row.event_id}\nevent: {row.type}\n" in sse_frame(row) for row in replay)
    assert events.rows[-1].type == "model.completed"


async def test_large_single_delta_is_split_without_losing_content():
    text = json.dumps({"text": "中" * 10000}, ensure_ascii=False)

    async def generate(call):
        await call.on_delta(text)
        return ModelReply(data=json.loads(text), model="fixture")

    context, events = node(generate)
    await context.call("writer", "JSON", {}, {})
    parts = [row.payload["content"] for row in events.rows if row.type == "model.delta"]
    assert len(parts) == 3
    assert max(map(len, parts)) == 4000
    assert "".join(parts) == text


async def test_small_delta_flushes_while_generation_is_still_waiting():
    release = asyncio.Event()

    async def generate(call):
        await call.on_delta('{"text":"正在生成')
        await release.wait()
        await call.on_delta('"}')
        return ModelReply(data={"text": "正在生成"}, model="fixture")

    context, events = node(generate)
    task = asyncio.create_task(context.call("writer", "JSON", {}, {}))
    try:
        async with asyncio.timeout(1):
            while not any(row.type == "model.delta" for row in events.rows):
                events.changed.clear()
                await events.changed.wait()
        assert not task.done()
        assert events.rows[-1].payload["content"] == '{"text":"正在生成'
    finally:
        release.set()
        await task


@pytest.mark.parametrize(
    "secret",
    ["sk-" + "x" * 4500, "Bearer " + "x" * 4500, '"api_key": "' + "x" * 4500 + '"'],
)
async def test_secrets_split_across_frames_and_batches_are_redacted(secret):
    async def generate(call):
        for character in "安全内容 " + secret + " 完成":
            await call.on_delta(character)
            await asyncio.sleep(0)
        return ModelReply(data={}, model="fixture")

    context, events = node(generate)
    await context.call("writer", "JSON", {}, {})
    content = "".join(row.payload["content"] for row in events.rows if row.type == "model.delta")
    assert "[redacted]" in content
    assert "xxx" not in content
    assert "sk-" not in content
    assert "安全内容" in content and "完成" in content


@pytest.mark.parametrize(
    "secret",
    [
        "alice@example.com",
        "+86 138 0013 8000",
        "0086-138-0013-8000",
        "4111 1111 1111 1111",
        "11010519491231002X",
        "AbCd9_" * 12,
    ],
)
async def test_contact_and_identity_parts_are_held_across_flush_boundaries(secret, monkeypatch):
    import app.agent.runtime.model_stream as stream
    from app.infrastructure.desensitize import desensitize

    monkeypatch.setattr(stream, "_BATCH_BYTES", 1)

    async def generate(call):
        for character in "安全内容 " + secret + " 完成":
            await call.on_delta(character)
            await asyncio.sleep(0)
        return ModelReply(data={}, model="fixture")

    context, events = node(generate)
    await context.call("writer", "JSON", {}, {})
    text = "".join(row.payload["content"] for row in events.rows if row.type == "model.delta")
    assert text == "安全内容 " + desensitize(secret) + " 完成"


@pytest.mark.parametrize("cancel", [False, True])
async def test_provider_error_or_cancellation_drains_pending_before_audit_and_stops(cancel):
    entered, stopped = asyncio.Event(), asyncio.Event()

    async def generate(call):
        try:
            await call.on_delta('{"partial":')
            entered.set()
            if cancel:
                await asyncio.Event().wait()
            raise ProviderError("model_timeout")
        finally:
            stopped.set()

    context, events = node(generate)
    task = asyncio.create_task(context.call("writer", "JSON", {}, {}))
    await entered.wait()
    if cancel:
        task.cancel()
    with pytest.raises(asyncio.CancelledError if cancel else ProviderError):
        await task
    assert stopped.is_set()
    assert [row.type for row in events.rows] == ["model.started", "model.delta", "model.completed"]
    assert events.rows[-1].payload["status"] == "failed"
    snapshot = list(events.rows)
    await asyncio.sleep(0)
    assert events.rows == snapshot


@pytest.mark.parametrize("status", ["completed", "cancelled", "failed", "needs_review"])
async def test_event_store_suppresses_model_events_after_terminal_status(status):
    db = SimpleNamespace(commit=AsyncMock())
    session = AsyncMock()
    session.__aenter__.return_value = db
    store = EventStore(lambda: session, uuid4(), uuid4())
    store.lock = AsyncMock(return_value=SimpleNamespace(status=status))
    store.append = AsyncMock()
    await store.emit("model.started", {})
    await store.emit("model.delta", {"seq": 1, "content": "late", "finished": False})
    store.append.assert_not_awaited()


@pytest.mark.parametrize("content_type", ["text/event-stream", "application/octet-stream"])
@pytest.mark.parametrize("newline", ["\n", "\r", "\r\n"])
async def test_provider_calls_back_during_network_read_and_ignores_hidden_reasoning(
    content_type, newline
):
    seen = []

    async def on_delta(content):
        seen.append(content)

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            frame = {
                "choices": [{"delta": {"content": '{"text":"中', "reasoning_content": "hidden"}}]
            }
            encoded = ("data: " + json.dumps(frame, ensure_ascii=False) + newline * 2).encode()
            for offset in range(0, len(encoded), 2):
                yield encoded[offset : offset + 2]
            assert seen == ['{"text":"中']
            yield b'data: {"choices":[{"delta":{"content":"\\"}"}}]}\n\n'
            yield b'data: {"choices":[],"usage":{"total_tokens":9}}\n\ndata: [DONE]\n'

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, headers={"content-type": content_type}, stream=Stream())
        )
    ) as client:
        reply = await ChatProvider(
            client, "https://fixture.example", "fixture", "model", 1, 1
        ).generate(
            ModelInput(
                role="writer", instructions="JSON", context={}, output_schema={}, on_delta=on_delta
            )
        )
    assert seen == ['{"text":"中', '"}']
    assert reply.data == {"text": "中"}
    assert reply.usage == {"total_tokens": 9}


@pytest.mark.parametrize("oversize", [False, True])
async def test_stream_keeps_response_size_and_deadline_limits(oversize):
    seen = []

    async def on_delta(content):
        seen.append(content)

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"{"}}]}\n\n'
            if oversize:
                yield b"x" * 2_000_000
            else:
                await asyncio.Event().wait()

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, headers={"content-type": "text/event-stream"}, stream=Stream()
            )
        )
    ) as client:
        provider = ChatProvider(client, "https://fixture.example", "fixture", "model", 1, 0.05)
        with pytest.raises(
            ProviderError, match="^response_too_large$" if oversize else "^model_timeout$"
        ):
            await provider.generate(
                ModelInput(
                    role="writer",
                    instructions="JSON",
                    context={},
                    output_schema={},
                    on_delta=on_delta,
                )
            )
    assert seen == ["{"]


def test_callback_is_optional_and_excluded_from_serialization_and_schema():
    call = ModelInput(role="writer", instructions="JSON", context={}, output_schema={})
    assert call.on_delta is None
    call.on_delta = AsyncMock()
    assert "on_delta" not in call.model_dump()
    assert "on_delta" not in call.model_dump_json()
    assert "on_delta" not in ModelInput.model_json_schema()["properties"]
