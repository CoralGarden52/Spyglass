"""Account-scoped search admission shared by API processes through Redis."""

import asyncio
import hashlib
import logging
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from typing import cast
from uuid import uuid4

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.infrastructure.providers.chat import ProviderError

SEARCH_TIMEOUT_SECONDS = 30
# Every admitted request is bounded by SEARCH_TIMEOUT_SECONDS, including queue time.
LEASE_MILLISECONDS = (SEARCH_TIMEOUT_SECONDS + 1) * 1000
logger = logging.getLogger(__name__)

ADMIT_SEARCH = """
local clock = redis.call('TIME')
local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
if redis.call('ZCARD', KEYS[1]) >= 3 then return 100 end
local next_start = tonumber(redis.call('GET', KEYS[2]) or '0')
if next_start > now then return next_start - now end
redis.call('ZADD', KEYS[1], now + tonumber(ARGV[2]), ARGV[1])
redis.call('PEXPIRE', KEYS[1], ARGV[2])
redis.call('SET', KEYS[2], now + 210, 'PX', 210)
return 0
"""


class RedisSearchAdmission:
    def __init__(self, redis: Redis, namespace: str, account_key: str):
        self.redis = redis
        account = hashlib.sha256(account_key.encode()).hexdigest()
        # The hash tag keeps both Lua keys together if Redis Cluster is introduced.
        prefix = f"{namespace}:search:{{{account}}}"
        self.active_key, self.clock_key = prefix + ":active", prefix + ":clock"

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[None]:
        token = uuid4().hex
        try:
            try:
                while True:
                    delay = int(
                        await cast(
                            Awaitable[int],
                            self.redis.eval(
                                ADMIT_SEARCH,
                                2,
                                self.active_key,
                                self.clock_key,
                                token,
                                str(LEASE_MILLISECONDS),
                            ),
                        )
                    )
                    if not delay:
                        break
                    await asyncio.sleep(delay / 1000)
            except RedisError:
                raise ProviderError("search_admission_unavailable") from None
            yield
        finally:
            try:
                async with asyncio.timeout(0.25):
                    await self.redis.zrem(self.active_key, token)
            except (RedisError, TimeoutError):
                # A bounded lease releases a crashed or disconnected request as well.
                logger.warning("search_admission_release_unavailable")
