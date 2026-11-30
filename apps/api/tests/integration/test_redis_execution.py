"""Real Redis admission and notifications, with controlled external HTTP only."""

import asyncio
import json
import time
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from redis.asyncio import Redis

from app.agent.runtime.executor import ResearchRunner
from app.agent.tools.registry import ToolRegistry
from app.application.run_events import stream_run_events
from app.core.config import Settings
from app.infrastructure.database.knowledge import ReportVersion
from app.infrastructure.event_store import EventStore
from app.infrastructure.providers.chat import ProviderError
from app.infrastructure.research_store import ResearchStore
from app.infrastructure.run_notifications import RunEventNotifications, RunEventSubscription
from app.infrastructure.search_admission import RedisSearchAdmission
from tests.integration.test_event_store import prepare
from tests.integration.test_report_gap_research import (
    FEE_STATEMENT,
    FEE_TOPIC,
    FEE_URL,
    FeeModel,
    FeeTools,
)

pytestmark = pytest.mark.integration


@pytest.fixture
async def redis_clients():
    url = Settings().redis_url.get_secret_value()
    namespace = "spyglass-test-execution-" + uuid4().hex
    async with (
        Redis.from_url(url, decode_responses=True) as first,
        Redis.from_url(url, decode_responses=True) as second,
    ):
        await first.ping()
        try:
            yield first, second, namespace
        finally:
            keys = [key async for key in first.scan_iter(match=namespace + ":*")]
            if keys:
                await first.delete(*keys)


async def test_independent_tool_registries_share_account_concurrency_and_start_interval(
    redis_clients,
):
    first, second, namespace = redis_clients
    settings = Settings(_env_file=None, deepseek3_api_key="controlled-account")
    admissions = [
        RedisSearchAdmission(redis, namespace, "controlled-account") for redis in (first, second)
    ]
    active, peak, starts = 0, 0, []

    async def handler(request):
        nonlocal active, peak
        assert await first.zcard(admissions[0].active_key) >= 1
        seconds, micros = await first.time()
        starts.append(seconds + micros / 1_000_000)
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(0.8)
            return httpx.Response(200, json={"results": []})
        finally:
            active -= 1

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        tools = [ToolRegistry(client, settings, search_admission=item) for item in admissions]
        await asyncio.gather(
            *[
                tools[index % 2].execute(
                    "deepseek_search", {"query": f"Alpha query {index}"}, ["deepseek_search"]
                )
                for index in range(8)
            ]
        )
    assert peak == 3
    assert all(right - left >= 0.19 for left, right in zip(starts, starts[1:], strict=False))
    assert await first.zcard(admissions[0].active_key) == 0


async def test_expired_crashed_search_leases_are_reclaimed_and_accounts_are_isolated(redis_clients):
    first, second, namespace = redis_clients
    admission = RedisSearchAdmission(first, namespace, "controlled-account")
    seconds, micros = await first.time()
    now = seconds * 1000 + micros // 1000
    await first.zadd(admission.active_key, {f"crashed-{i}": now - 1 for i in range(3)})
    async with admission.slot():
        assert await second.zcard(admission.active_key) == 1
        other = RedisSearchAdmission(second, namespace, "another-account")
        async with other.slot():
            assert await first.zcard(other.active_key) == 1
    assert await first.zcard(admission.active_key) == 0


async def test_waiting_cancellation_does_not_release_another_search_lease(redis_clients):
    first, second, namespace = redis_clients
    owner = RedisSearchAdmission(first, namespace, "controlled-account")
    seconds, micros = await first.time()
    now = seconds * 1000 + micros // 1000
    await first.zadd(owner.active_key, {f"owner-{i}": now + 31000 for i in range(3)})
    contender = RedisSearchAdmission(second, namespace, "controlled-account")

    async def waiting():
        async with contender.slot():
            pytest.fail("a fourth concurrent search was admitted")

    task = asyncio.create_task(waiting())
    await asyncio.sleep(0.15)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await first.zcard(owner.active_key) == 3


async def test_search_queue_timeout_never_sends_a_request_or_releases_other_owners(
    redis_clients, monkeypatch
):
    first, _, namespace = redis_clients
    admission = RedisSearchAdmission(first, namespace, "controlled-account")
    seconds, micros = await first.time()
    now = seconds * 1000 + micros // 1000
    await first.zadd(admission.active_key, {f"owner-{i}": now + 31000 for i in range(3)})
    monkeypatch.setattr("app.agent.tools.registry.SEARCH_TIMEOUT_SECONDS", 0.15)
    sent = []

    async def handler(request):
        sent.append(request)
        return httpx.Response(200, json={"results": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        tools = ToolRegistry(
            client,
            Settings(_env_file=None, deepseek3_api_key="controlled-account"),
            search_admission=admission,
        )
        with pytest.raises(ProviderError, match="^search_timeout$"):
            await tools.execute("deepseek_search", {"query": "Alpha"}, ["deepseek_search"])
    assert sent == []
    assert await first.zcard(admission.active_key) == 3


@pytest.mark.parametrize("status", [429, 500])
async def test_search_provider_failure_releases_redis_lease_without_retry(redis_clients, status):
    first, _, namespace = redis_clients
    admission = RedisSearchAdmission(first, namespace, "controlled-account")
    sent = []

    async def handler(request):
        sent.append(request)
        assert await first.zcard(admission.active_key) == 1
        return httpx.Response(status, json={"error": "controlled"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        tools = ToolRegistry(
            client,
            Settings(_env_file=None, deepseek3_api_key="controlled-account"),
            search_admission=admission,
        )
        with pytest.raises(ProviderError, match=f"^search_http_{status}$"):
            await tools.execute("deepseek_search", {"query": "Alpha"}, ["deepseek_search"])
    assert len(sent) == 1
    assert await first.zcard(admission.active_key) == 0


def test_run_notifications_follow_commit_ignore_rollback_and_isolate_tenants(api_client):
    _, (context, run_id, _) = prepare(api_client)
    resources = api_client.app.state.resources

    async def exercise():
        events = EventStore(resources.sessions, context, run_id)
        async with (
            resources.run_events.listen(context.tenant_id, run_id) as subscriber,
            resources.run_events.listen(uuid4(), run_id) as other_tenant,
            resources.sessions() as db,
        ):
            run = await events.lock(db)
            await events.append(db, run, "plan.updated", {"private": "controlled-private-report"})
            assert not await subscriber.wait(0.05)
            await db.rollback()
            assert await events.history(0) == []
            assert not await subscriber.wait(0.05)

            run = await events.lock(db)
            await events.append(db, run, "plan.updated", {"private": "controlled-private-report"})
            await db.commit()
            message = await subscriber.pubsub.get_message(timeout=1)
            assert message["data"] == "1"
            assert message["channel"] == resources.run_events.channel(context.tenant_id, run_id)
            assert not await other_tenant.wait(0.05)
            assert [row.seq for row in await events.history(0)] == [1]

    api_client.portal.call(exercise)


def test_notification_failure_cannot_undo_a_committed_event(api_client, monkeypatch):
    _, (context, run_id, _) = prepare(api_client)
    resources = api_client.app.state.resources

    async def exercise():
        async with Redis.from_url(
            "redis://127.0.0.1:1/0", socket_connect_timeout=0.05, socket_timeout=0.05
        ) as unavailable:
            monkeypatch.setattr(resources.run_events, "redis", unavailable)
            events = EventStore(resources.sessions, context, run_id)
            await events.emit("report.updated", {"report_id": "controlled"})
            rows = await events.history(0)
            assert len(rows) == 1 and rows[0].type == "report.updated"

    api_client.portal.call(exercise)


@pytest.mark.parametrize("redis_unavailable", [False, True])
def test_idle_sse_reduces_history_reads_and_recovers_lost_notifications(
    api_client, monkeypatch, redis_unavailable
):
    _, (context, run_id, token) = prepare(api_client)
    resources = api_client.app.state.resources
    original_publish = resources.run_events.publish
    original_history = EventStore.history
    reads = []

    async def history(store, after_seq, limit=500):
        if store.run_id == run_id:
            reads.append(time.monotonic())
        return await original_history(store, after_seq, limit)

    monkeypatch.setattr(EventStore, "history", history)
    monkeypatch.setattr(resources.run_events, "publish", AsyncMock())

    async def exercise():
        async def connected():
            return False

        async with Redis.from_url(
            "redis://127.0.0.1:1/0", socket_connect_timeout=0.05, socket_timeout=0.05
        ) as unavailable:
            if redis_unavailable:
                resources.run_events = RunEventNotifications(unavailable, "controlled-unavailable")
            stream = stream_run_events(
                resources, api_client.app.state.settings, context, token, run_id, 0, connected
            )

            async def next_event():
                async for frame in stream:
                    if frame.startswith("id:"):
                        return frame

            waiting = asyncio.create_task(next_event())
            try:
                await asyncio.sleep(1.3)
                assert len(reads) == 1
                events = EventStore(resources.sessions, context, run_id)
                await events.emit("evidence.added", {"evidence_id": "controlled"})
                frame = await asyncio.wait_for(waiting, timeout=5)
                assert '"type":"evidence.added"' in frame
                assert len(reads) == 2
                if not redis_unavailable:
                    monkeypatch.setattr(resources.run_events, "publish", original_publish)
                    await events.emit("report.updated", {"report_id": "controlled"})
                    frame = await asyncio.wait_for(next_event(), timeout=1)
                    assert '"type":"report.updated"' in frame
            finally:
                if not waiting.done():
                    waiting.cancel()
                    await asyncio.gather(waiting, return_exceptions=True)
                await stream.aclose()

    api_client.portal.call(exercise)


def test_gap_research_passes_redis_admission_and_notifies_report_changes_over_sse(
    api_client, monkeypatch
):
    _, (context, run_id, token) = prepare(api_client)
    resources, settings = api_client.app.state.resources, api_client.app.state.settings
    original_subscribe = RunEventSubscription.subscribe

    async def safe(url):
        return httpx.URL(url), "93.184.216.34"

    monkeypatch.setattr("app.agent.tools.registry.validate_url", safe)

    async def exercise():
        ready = asyncio.Event()
        fixture, model = FeeTools(True), FeeModel()
        admission = RedisSearchAdmission(resources.redis, settings.rate_limit_namespace, "fixture")
        admitted_queries, frames = [], []

        async def subscribed(subscription):
            await original_subscribe(subscription)
            ready.set()

        monkeypatch.setattr(RunEventSubscription, "subscribe", subscribed)

        async def handler(request):
            arguments = json.loads(request.content)
            assert await resources.redis.zcard(admission.active_key) >= 1
            admitted_queries.append(arguments["query"])
            rows = await fixture.execute("deepseek_search", arguments, ["deepseek_search"])
            return httpx.Response(200, json={"results": [row["search_result"] for row in rows]})

        class Tools(ToolRegistry):
            async def execute(self, name, arguments, allowed, evidence=None, **kwargs):
                if name == "web_fetch":
                    return []
                return await super().execute(name, arguments, allowed, evidence, **kwargs)

        async def connected():
            return False

        async def consume():
            async for frame in stream_run_events(
                resources, settings, context, token, run_id, 0, connected
            ):
                if frame.startswith("id:"):
                    frames.append(json.loads(frame.split("data: ", 1)[1]))

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            tools = Tools(
                client,
                Settings(_env_file=None, deepseek3_api_key="fixture"),
                search_admission=admission,
            )
            stream_task = asyncio.create_task(consume())
            try:
                await asyncio.wait_for(ready.wait(), timeout=2)
                result = await ResearchRunner(resources, settings, model, tools).execute(
                    context, run_id
                )
                await asyncio.wait_for(stream_task, timeout=3)
            finally:
                if not stream_task.done():
                    stream_task.cancel()
                    await asyncio.gather(stream_task, return_exceptions=True)

        assert result["status"] == "completed" and result["repair_changed"] is True
        assert len(admitted_queries) == 10
        assert all(FEE_TOPIC not in query for query in admitted_queries[:9])
        assert FEE_TOPIC in admitted_queries[-1]
        assert await resources.redis.zcard(admission.active_key) == 0
        store = ResearchStore(resources.sessions, context, run_id)
        versions = sorted(await store.rows(ReportVersion), key=lambda row: row.version)
        evidence_id = next(row["id"] for row in await store.evidence() if row["url"] == FEE_URL)
        pricing = [
            next(
                row
                for row in version.content_json["sections"]
                if row["skill_id"] == "pricing_analysis"
            )
            for version in versions
        ]
        assert not any(row["statement"] == FEE_STATEMENT for row in pricing[0]["narrative"])
        assert any(
            row["statement"] == FEE_STATEMENT and row["evidence_ids"] == [evidence_id]
            for row in pricing[-1]["narrative"]
        )
        assert any(row["type"] == "evidence.added" for row in frames)
        assert sum(row["type"] == "report.updated" for row in frames) >= 2
        assert frames[-1]["type"] == "run.completed"
        assert [row["seq"] for row in frames] == list(range(1, frames[-1]["seq"] + 1))
        return versions[-1].report_id

    report_id = api_client.portal.call(exercise)
    assert (
        api_client.get(f"/api/v1/reports/{report_id}").json()["data"]["content"]["status"]
        == "complete"
    )
