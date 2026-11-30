import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.agent.tools.registry import ToolRegistry
from app.core.config import Settings
from app.infrastructure.providers.chat import ProviderError
from app.infrastructure.run_notifications import RunEventSubscription
from app.infrastructure.search_admission import RedisSearchAdmission


async def test_search_admission_failure_never_sends_a_paid_request_or_exposes_the_key():
    redis = AsyncMock()
    redis.eval.side_effect = RedisConnectionError("redis://private-credentials")
    admission = RedisSearchAdmission(redis, "controlled-test", "private-search-key")
    sent = []

    async def handler(request):
        sent.append(request)
        return httpx.Response(200, json={"results": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        tools = ToolRegistry(
            client,
            Settings(_env_file=None, deepseek3_api_key="private-search-key"),
            search_admission=admission,
        )
        with pytest.raises(ProviderError, match="^search_admission_unavailable$"):
            await tools.execute("deepseek_search", {"query": "Alpha"}, ["deepseek_search"])
    assert sent == []
    assert "private-search-key" not in admission.active_key
    redis.zrem.assert_awaited_once()


@pytest.mark.parametrize("cancel", [False, True])
async def test_search_slot_releases_its_own_lease_on_failure_or_cancellation(cancel):
    redis = AsyncMock()
    redis.eval.return_value = 0
    admission = RedisSearchAdmission(redis, "controlled-test", "controlled-key")
    entered = asyncio.Event()

    async def exercise():
        async with admission.slot():
            entered.set()
            if cancel:
                await asyncio.Event().wait()
            raise ProviderError("search_http_500")

    task = asyncio.create_task(exercise())
    await entered.wait()
    if cancel:
        task.cancel()
    with pytest.raises(asyncio.CancelledError if cancel else ProviderError):
        await task
    redis.zrem.assert_awaited_once()
    assert redis.zrem.call_args.args == (admission.active_key, redis.eval.call_args.args[-2])


async def test_failed_notification_subscription_retries_without_a_busy_loop():
    pubsub = AsyncMock()
    pubsub.subscribe.side_effect = [RedisConnectionError("controlled"), None]
    pubsub.get_message.return_value = {"type": "message", "data": "2"}
    subscription = RunEventSubscription(pubsub, "controlled-test:run")
    await subscription.subscribe()
    assert not subscription.subscribed
    assert await subscription.wait(0.01)
    assert subscription.subscribed
    assert pubsub.subscribe.await_count == 2
