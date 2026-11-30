import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from uuid import UUID

from app.application.auth import AuthService, TenantContext
from app.core.config import Settings
from app.domain.errors import DomainError
from app.domain.run_schemas import RunEventView
from app.infrastructure.desensitize import desensitize_data
from app.infrastructure.event_store import TERMINAL, EventStore
from app.infrastructure.resources import Resources
from app.infrastructure.run_read_repository import RunReadRepository


def sse_frame(event: RunEventView) -> str:
    event = event.model_copy(update={"payload": desensitize_data(event.payload)})
    return f"id: {event.event_id}\nevent: {event.type}\ndata: {event.model_dump_json()}\n\n"


async def stream_run_events(
    resources: Resources,
    settings: Settings,
    context: TenantContext,
    token: str | None,
    run_id: UUID,
    after_seq: int,
    disconnected: Callable[[], Awaitable[bool]],
) -> AsyncIterator[str]:
    store = EventStore(resources.sessions, context, run_id)
    loop = asyncio.get_running_loop()
    cursor, refresh = after_seq, True
    next_refresh, next_heartbeat = loop.time(), loop.time() + 5
    async with resources.run_events.listen(context.tenant_id, run_id) as subscription:
        while not await disconnected():
            # Session revocation is still checked at least once per second while idle.
            async with resources.sessions() as db:
                try:
                    current = await AuthService(db, settings).resolve(token)
                except DomainError:
                    return
                if current.tenant_id != context.tenant_id:
                    return
            if refresh or loop.time() >= next_refresh:
                page = await store.history(cursor)
                for event in page:
                    cursor = event.seq
                    yield sse_frame(event)
                async with resources.sessions() as db:
                    status = (await RunReadRepository(db, context).get(run_id)).data.status
                if status in TERMINAL:
                    # Terminal transition and its last event are atomic. Drain remaining pages.
                    while tail := await store.history(cursor):
                        for event in tail:
                            cursor = event.seq
                            yield sse_frame(event)
                    return
                next_refresh = loop.time() + 5
                if len(page) == 500:
                    refresh = True
                    continue
            if loop.time() >= next_heartbeat:
                next_heartbeat = loop.time() + 5
                yield ": keep-alive\n\n"
            # Redis is only a wakeup: reconcile the database every five seconds as well.
            refresh = await subscription.wait(min(1, max(0, next_refresh - loop.time())))
