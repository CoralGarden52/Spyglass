"""Compare pre-Redis Git code with the working tree using disposable infrastructure.

No model or paid search provider is called. PostgreSQL and Redis must be running.
"""

import argparse
import asyncio
import hashlib
import json
import math
import os
import platform
import random
import subprocess
import sys
import time
from collections import Counter
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean
from types import ModuleType, SimpleNamespace
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql
from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/api"))

from app.agent.skills.registry import SkillRegistry  # noqa: E402
from app.agent.tools.registry import ToolRegistry  # noqa: E402
from app.application.auth import AuthService  # noqa: E402
from app.application.research import ResearchService  # noqa: E402
from app.application.run_events import stream_run_events  # noqa: E402
from app.application.run_preparation import RunPreparation, RunRequest  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.core.event_loop import database_event_loop  # noqa: E402
from app.domain.schemas import ProjectInput, RegisterInput, ThreadInput  # noqa: E402
from app.infrastructure.event_store import EventStore  # noqa: E402
from app.infrastructure.providers.chat import ProviderError  # noqa: E402
from app.infrastructure.resources import Resources  # noqa: E402
from app.infrastructure.search_admission import RedisSearchAdmission  # noqa: E402

BEFORE_REF = "59a0539fefa44d3318b7dd055fc9869b28818ec4"
SQL_SAMPLE = ContextVar("benchmark_sql_sample", default=None)
COMMIT_SAMPLE = ContextVar("benchmark_commit_sample", default=None)


def baseline_module(ref, path, name):
    source = subprocess.run(
        ["git", "show", f"{ref}:{path}"], cwd=ROOT, capture_output=True, check=True
    ).stdout
    module = ModuleType(name)
    module.__file__ = f"{ref}:{path}"
    sys.modules[name] = module
    exec(compile(source.decode("utf-8"), module.__file__, "exec"), module.__dict__)
    return module


def distribution(values):
    ordered = sorted(values)
    return {
        "samples": len(values),
        "mean": mean(values),
        "p50": ordered[math.ceil(len(ordered) * 0.5) - 1],
        "p95": ordered[math.ceil(len(ordered) * 0.95) - 1],
        "max": ordered[-1],
    }


async def search_case(registry_class, resources, instances, requests, upstream_seconds, enforce):
    active, peak, rejected = 0, 0, 0
    starts, latencies = [], []
    admission = RedisSearchAdmission(resources.redis, resources.namespace, "controlled-benchmark")

    async def provider(request):
        nonlocal active, peak, rejected
        now = time.perf_counter()
        recent = sum(now - started < 1 for started in starts)
        starts.append(now)
        denied = enforce and (active >= 3 or recent >= 5)
        if denied:
            rejected += 1
            return httpx.Response(429, json={"error": "controlled-benchmark-quota"})
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(upstream_seconds)
            return httpx.Response(200, json={"results": []})
        finally:
            active -= 1

    async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
        settings = Settings(_env_file=None, deepseek3_api_key="controlled-benchmark")
        registries = [
            registry_class(
                client,
                settings,
                **({"search_admission": admission} if registry_class is ToolRegistry else {}),
            )
            for _ in range(instances)
        ]

        async def search(index):
            started = time.perf_counter()
            try:
                await registries[index % instances].execute(
                    "deepseek_search", {"query": f"Controlled query {index}"}, ["deepseek_search"]
                )
            except ProviderError as exc:
                if str(exc) != "search_http_429":
                    raise
            finally:
                latencies.append((time.perf_counter() - started) * 1000)

        started = time.perf_counter()
        await asyncio.gather(*(search(i) for i in range(requests)))
        elapsed = time.perf_counter() - started
    return {
        "instances": instances,
        "requests": requests,
        "elapsed_seconds": elapsed,
        "successful": requests - rejected,
        "quota_rejections": rejected,
        "peak_successful_concurrency": peak,
        "max_request_starts_in_one_second": max(
            sum(start <= other < start + 1 for other in starts) for start in starts
        ),
        "request_latency_ms": distribution(latencies),
    }


async def idle_case(stream, resources, settings, context, token, run_id, clients, seconds):
    counters = Counter()
    sample = {"enabled": False, "counters": counters}
    marker = SQL_SAMPLE.set(sample)
    ready, seen = asyncio.Event(), set()

    async def connected():
        return False

    async def consume(index):
        async for frame in stream(resources, settings, context, token, run_id, 0, connected):
            if frame.startswith("id:"):
                seen.add(index)
                if len(seen) == clients:
                    ready.set()

    tasks = [asyncio.create_task(consume(i)) for i in range(clients)]
    try:
        await asyncio.wait_for(ready.wait(), timeout=15)
        await asyncio.sleep(0.5)
        started, cpu = time.perf_counter(), time.process_time()
        sample["enabled"] = True
        await asyncio.sleep(seconds)
        elapsed, cpu_ms = time.perf_counter() - started, (time.process_time() - cpu) * 1000
        sample["enabled"] = False
        for task in tasks:
            if task.done():
                task.result()
                raise RuntimeError("idle SSE subscription ended unexpectedly")
        return {
            "clients": clients,
            "elapsed_seconds": elapsed,
            "selects": counters["selects"],
            "event_history_selects": counters["history"],
            "selects_per_second": counters["selects"] / elapsed,
            "python_process_cpu_ms": cpu_ms,
        }
    finally:
        sample["enabled"] = False
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        SQL_SAMPLE.reset(marker)


async def latency_case(stream, store_class, resources, settings, context, token, run_id, count):
    ready = asyncio.Event()
    received, samples, emit_ms = {}, [], []
    prefix = uuid4().hex

    async def connected():
        return False

    async def consume():
        async for frame in stream(resources, settings, context, token, run_id, 0, connected):
            if not frame.startswith("id:"):
                continue
            payload = json.loads(frame.split("data: ", 1)[1])["payload"]
            if payload.get("benchmark_id") == prefix:
                index = payload["index"]
                received[index]["received_at"] = time.perf_counter()
                received[index]["event"].set()
            ready.set()

    task = asyncio.create_task(consume())
    store = store_class(resources.sessions, context, run_id)
    delays = random.Random(20261129)
    try:
        await asyncio.wait_for(ready.wait(), timeout=10)
        for index in range(count):
            await asyncio.sleep(delays.uniform(0.015, 0.285))
            sample = {"event": asyncio.Event()}
            received[index] = sample
            marker = COMMIT_SAMPLE.set(sample)
            started = time.perf_counter()
            try:
                await store.emit("benchmark.tick", {"benchmark_id": prefix, "index": index})
            finally:
                COMMIT_SAMPLE.reset(marker)
            emit_ms.append((time.perf_counter() - started) * 1000)
            await asyncio.wait_for(sample["event"].wait(), timeout=8)
            samples.append((sample["received_at"] - sample["committed_at"]) * 1000)
        return {"commit_to_sse_ms": distribution(samples), "event_write_ms": distribution(emit_ms)}
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def exercise(settings, baseline, args):
    resources = Resources(settings)
    resources.namespace = settings.rate_limit_namespace
    before = SimpleNamespace(
        sessions=async_sessionmaker(resources.engine, expire_on_commit=False),
        redis=resources.redis,
        namespace=resources.namespace,
    )

    def count_sql(connection, cursor, statement, parameters, execution, many):
        sample = SQL_SAMPLE.get()
        if (
            sample is not None
            and sample["enabled"]
            and statement.lstrip().lower().startswith("select")
        ):
            sample["counters"]["selects"] += 1
            if "from run_events" in statement.lower():
                sample["counters"]["history"] += 1

    def committed(session):
        sample = COMMIT_SAMPLE.get()
        if sample is not None:
            sample["committed_at"] = time.perf_counter()

    event.listen(resources.engine.sync_engine, "before_cursor_execute", count_sql)
    event.listen(Session, "after_commit", committed)
    results = []
    try:
        await resources.check_postgres()
        await resources.check_redis()
        async with resources.engine.connect() as connection:
            postgres_version = await connection.scalar(text("SELECT version()"))
        infrastructure = {
            "postgres_version": postgres_version,
            "redis_version": (await resources.redis.info("server"))["redis_version"],
            "python_version": sys.version.split()[0],
            "operating_system": platform.system() + " " + platform.release(),
            "logical_cpu_count": os.cpu_count(),
        }
        async with resources.sessions() as db:
            issued = await AuthService(db, settings).register(
                RegisterInput(
                    email="controlled-benchmark@example.com",
                    password="Controlled-benchmark-passphrase-42",
                    display_name="隔离库性能基准",
                )
            )
            context = await AuthService(db, settings).resolve(issued.token)
            research = ResearchService(db, context)
            project = await research.create_project(
                ProjectInput(title="Controlled benchmark"), str(uuid4())
            )
            thread = await research.create_thread(
                ThreadInput(project_id=project.data.id, title="Controlled benchmark"), str(uuid4())
            )
            run = await RunPreparation(
                db, context, SkillRegistry.from_directory(ROOT / "extensions/skills")
            ).prepare(
                thread.data.id, RunRequest(user_message="Controlled benchmark only"), str(uuid4())
            )
        await baseline.store.EventStore(before.sessions, context, run.run_id).emit(
            "benchmark.ready", {}
        )
        variants = {
            "before": (
                baseline.registry.ToolRegistry,
                baseline.stream.stream_run_events,
                baseline.store.EventStore,
                before,
            ),
            "after": (ToolRegistry, stream_run_events, EventStore, resources),
        }
        for repeat in range(args.repeats):
            order = ["before", "after"] if repeat % 2 == 0 else ["after", "before"]
            for variant in order:
                registry, stream, store, scoped = variants[variant]
                print(f"repeat={repeat + 1} variant={variant} idle", flush=True)
                idle = await idle_case(
                    stream,
                    scoped,
                    settings,
                    context,
                    issued.token,
                    run.run_id,
                    args.clients,
                    args.idle_seconds,
                )
                print(f"repeat={repeat + 1} variant={variant} event latency", flush=True)
                latency = await latency_case(
                    stream, store, scoped, settings, context, issued.token, run.run_id, args.events
                )
                print(f"repeat={repeat + 1} variant={variant} searches", flush=True)
                single = await search_case(registry, scoped, 1, 12, 0.8, False)
                dual = await search_case(registry, scoped, 2, 24, 0.8, True)
                results.append(
                    {
                        "repeat": repeat + 1,
                        "variant": variant,
                        "idle": idle,
                        "events": latency,
                        "single_instance_search": single,
                        "two_instance_search": dual,
                    }
                )
        return {"results": results, "infrastructure": infrastructure}
    finally:
        event.remove(Session, "after_commit", committed)
        event.remove(resources.engine.sync_engine, "before_cursor_execute", count_sql)
        keys = [key async for key in resources.redis.scan_iter(match=resources.namespace + ":*")]
        if keys:
            await resources.redis.delete(*keys)
        await resources.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before-ref", default=BEFORE_REF)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--clients", type=int, default=10)
    parser.add_argument("--idle-seconds", type=float, default=8)
    parser.add_argument("--events", type=int, default=30)
    parser.add_argument(
        "--output", type=Path, default=ROOT / ".artifacts/redis-benchmark/latest.json"
    )
    args = parser.parse_args()
    if min(args.repeats, args.clients, args.events) < 1 or args.idle_seconds <= 0:
        parser.error("sample counts and durations must be positive")
    baseline = SimpleNamespace(
        registry=baseline_module(
            args.before_ref, "apps/api/app/agent/tools/registry.py", "benchmark_before_registry"
        ),
        store=baseline_module(
            args.before_ref, "apps/api/app/infrastructure/event_store.py", "benchmark_before_store"
        ),
        stream=baseline_module(
            args.before_ref, "apps/api/app/application/run_events.py", "benchmark_before_stream"
        ),
    )
    baseline.stream.EventStore = baseline.store.EventStore
    original = Settings()
    url = make_url(original.database_url.get_secret_value())
    name = "spyglass_bench_" + uuid4().hex
    admin = url.set(drivername="postgresql", database="postgres").render_as_string(False)
    with psycopg.connect(admin, autocommit=True, connect_timeout=5) as db:
        db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        isolated = url.set(database=name).render_as_string(False)
        subprocess.run(
            [sys.executable, "-m", "alembic", "-c", "apps/api/alembic.ini", "upgrade", "head"],
            cwd=ROOT,
            env={**os.environ, "DATABASE_URL": isolated, "APP_ENV": "test"},
            check=True,
            capture_output=True,
            timeout=30,
        )
        settings = Settings(
            **{
                **original.model_dump(),
                "database_url": isolated,
                "app_env": "test",
                "rate_limit_namespace": name,
            }
        )
        with asyncio.Runner(loop_factory=database_event_loop) as runner:
            rows = runner.run(exercise(settings, baseline, args))
        output = {
            "kind": "controlled_redis_before_after_benchmark",
            "as_of_utc": datetime.now(UTC).isoformat(),
            "before_ref": args.before_ref,
            "after": "working_tree",
            "after_source_sha256": {
                str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in [
                    ROOT / "apps/api/app/agent/tools/registry.py",
                    ROOT / "apps/api/app/application/run_events.py",
                    ROOT / "apps/api/app/infrastructure/search_admission.py",
                    ROOT / "apps/api/app/infrastructure/run_notifications.py",
                ]
            },
            "config": {
                "repeats": args.repeats,
                "idle_clients": args.clients,
                "idle_seconds": args.idle_seconds,
                "events_per_variant_per_repeat": args.events,
                "mock_search_latency_seconds": 0.8,
                "single_instance_requests": 12,
                "two_instance_requests": 24,
                "two_instance_mock_quota": {"concurrency": 3, "starts_per_second": 5},
            },
            "boundaries": [
                "real PostgreSQL and Redis; disposable database and owned Redis namespace",
                "direct application SSE generator; excludes HTTP proxy, browser render "
                "and paid provider latency",
                "two independent registry instances in one process; not two OS processes",
                "Python process CPU excludes database and Redis server CPU",
                "alternating before/after order; startup and setup excluded from idle window",
            ],
            **rows,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Results: {args.output}", flush=True)
    finally:
        if not name.startswith("spyglass_bench_") or len(name) != len("spyglass_bench_") + 32:
            raise RuntimeError("refusing to remove a database outside this benchmark")
        with psycopg.connect(admin, autocommit=True, connect_timeout=5) as db:
            db.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


if __name__ == "__main__":
    main()
