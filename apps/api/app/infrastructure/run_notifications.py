"""Redis wakeups for durable Run events; payloads never carry report content."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import cast
from uuid import UUID

from redis.asyncio import Redis
from redis.asyncio.client import PubSub
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

PENDING_NOTIFICATIONS = "run_event_pending_notifications"
NOTIFIER = "run_event_notifier"
logger = logging.getLogger(__name__)


class RunEventSubscription:
    def __init__(self, pubsub: PubSub, channel: str):
        self.pubsub, self.channel = pubsub, channel
        self.subscribed = False

    async def subscribe(self) -> None:
        try:
            async with asyncio.timeout(0.25):
                await self.pubsub.subscribe(self.channel)
                # Read the subscription acknowledgement before querying durable history.
                await self.pubsub.get_message(timeout=0.2)
            self.subscribed = True
        except (RedisError, TimeoutError):
            logger.warning("run_event_subscription_unavailable")

    async def wait(self, wait_seconds: float) -> bool:
        if not self.subscribed:
            await self.subscribe()
        if self.subscribed:
            try:
                async with asyncio.timeout(wait_seconds + 0.25):
                    message = await self.pubsub.get_message(timeout=wait_seconds)
                return message is not None
            except (RedisError, TimeoutError):
                self.subscribed = False
                logger.warning("run_event_subscription_unavailable")
        await asyncio.sleep(wait_seconds)
        return False


class RunEventNotifications:
    def __init__(self, redis: Redis, namespace: str):
        self.redis, self.namespace = redis, namespace

    def channel(self, tenant_id: UUID, run_id: UUID) -> str:
        return f"{self.namespace}:run-events:{tenant_id}:{run_id}"

    async def publish(self, pending: dict[tuple[UUID, UUID], int]) -> None:
        try:
            async with asyncio.timeout(0.25):
                async with self.redis.pipeline(transaction=False) as pipeline:
                    for (tenant_id, run_id), seq in pending.items():
                        pipeline.publish(self.channel(tenant_id, run_id), str(seq))
                    await pipeline.execute()
        except (RedisError, TimeoutError):
            # Committed events remain replayable even if their wakeup cannot be delivered.
            logger.warning("run_event_publish_unavailable")

    @asynccontextmanager
    async def listen(self, tenant_id: UUID, run_id: UUID) -> AsyncIterator[RunEventSubscription]:
        async with self.redis.pubsub(ignore_subscribe_messages=True) as pubsub:
            subscription = RunEventSubscription(pubsub, self.channel(tenant_id, run_id))
            await subscription.subscribe()
            yield subscription


class NotifyingAsyncSession(AsyncSession):
    async def commit(self) -> None:
        await super().commit()
        pending = self.info.pop(PENDING_NOTIFICATIONS, {})
        if pending:
            await cast(RunEventNotifications, self.info[NOTIFIER]).publish(pending)

    async def rollback(self) -> None:
        await super().rollback()
        self.info.pop(PENDING_NOTIFICATIONS, None)
