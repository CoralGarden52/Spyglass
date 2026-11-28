"""Batch public model output without coupling generation to an SSE subscription."""

import asyncio
import re
from uuid import UUID

from app.agent.runtime.contracts import ModelInput, ModelProvider, ModelReply
from app.infrastructure.desensitize import SECRET_PATTERN
from app.infrastructure.event_store import EventStore, public_model_content

_OPEN_CREDENTIAL = re.compile(
    r"(?i)(?:bearer\s*|(?:api[_-]?key|access[_-]?token|secret|password)"
    r"[\"']?\s*(?:[:=]\s*[\"']?\s*)?)$"
)
_OPEN_WORD = re.compile(r"[A-Za-z0-9_.@+-]+$")
_OPEN_NUMBER = re.compile(r"\+?\d[\d -]*$")
_INTERVAL = 0.25
_BATCH_BYTES = 240  # Approximately 80 tokens, using the context budget's UTF-8 estimate.
_MAX_CONTENT = 4000


async def generate_streamed(
    model: ModelProvider, call: ModelInput, events: EventStore, call_id: UUID
) -> ModelReply:
    queue: asyncio.Queue[str | None] = asyncio.Queue()

    async def on_delta(content: str) -> None:
        queue.put_nowait(content)

    call.on_delta = on_delta
    generation = asyncio.create_task(model.generate(call))
    generation.add_done_callback(lambda _: queue.put_nowait(None))
    buffer, seq = "", 0
    loop = asyncio.get_running_loop()
    last_flush = loop.time()

    async def flush(*, final: bool = False) -> None:
        nonlocal buffer, seq, last_flush
        end = len(buffer)
        if not final:
            # Hold unfinished words/credentials so a secret split across network or
            # batch boundaries is redacted before any of its value is persisted.
            for pattern in (_OPEN_WORD, _OPEN_CREDENTIAL, _OPEN_NUMBER):
                match = pattern.search(buffer)
                if match is not None:
                    end = min(end, match.start())
            for match in SECRET_PATTERN.finditer(buffer):
                if match.end() == len(buffer):
                    end = min(end, match.start())
        public = public_model_content(buffer[:end])
        buffer = buffer[end:]
        last_flush = loop.time()
        for offset in range(0, len(public), _MAX_CONTENT):
            seq += 1
            await events.emit(
                "model.delta",
                {
                    "call_id": str(call_id),
                    "role": call.role,
                    "seq": seq,
                    "content": public[offset : offset + _MAX_CONTENT],
                    "finished": False,
                },
            )

    try:
        while True:
            try:
                delta = await asyncio.wait_for(
                    queue.get(), max(0, _INTERVAL - (loop.time() - last_flush))
                )
            except TimeoutError:
                await flush()
                continue
            if delta is None:
                break
            buffer += delta
            if len(buffer.encode("utf-8")) >= _BATCH_BYTES:
                await flush()
        return await generation
    finally:
        if not generation.done():
            generation.cancel()
        await asyncio.gather(generation, return_exceptions=True)
        await flush(final=True)
