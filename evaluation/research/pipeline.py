"""Measure the real persisted graph, including paired outputs and checkpoint recovery."""

import asyncio
import json
import re
import time
from collections import Counter
from uuid import uuid4

from app.agent.runtime.executor import LocalRunExecutor, ResearchRunner
from app.application.auth import AuthService
from app.application.research import ResearchService
from app.application.run_preparation import RunPreparation, RunRequest
from app.application.runs import RunService
from app.domain.schemas import ProjectInput, RegisterInput, ThreadInput
from app.infrastructure.database.events import ToolCall
from app.infrastructure.database.knowledge import QualityReview, ReportVersion
from app.infrastructure.research_store import ResearchStore
from app.infrastructure.resources import Resources
from evaluation.research.contracts import digest


class MeasuredModel:
    def __init__(self, provider, capacity=3, fault=None):
        self.provider = provider
        self.gate = asyncio.Semaphore(capacity)
        self.fault = fault
        self.injected = False
        self.successful = Counter()
        self.usages = []
        self.models = set()

    async def generate(self, call):
        stage = call.context.get("skill_id", call.role)
        if self.fault and not self.injected and stage == self.fault["stage"]:
            self.injected = True
            await asyncio.sleep(0.3)  # Allow sibling checkpoint writes to finish.
            errors = {
                "runtime_error": RuntimeError,
                "timeout": TimeoutError,
                "cancelled": asyncio.CancelledError,
            }
            raise errors[self.fault["fault"]]("controlled_benchmark_fault")
        async with self.gate:
            try:
                reply = await self.provider.generate(call)
            except BaseException as exc:
                self.usages.append(getattr(exc, "usage", None))
                raise
        self.successful[digest(call.model_dump(mode="json"))] += 1
        self.usages.append(reply.usage)
        self.models.add(reply.model)
        return reply

    def tokens(self):
        if not self.usages or any(u is None or "total_tokens" not in u for u in self.usages):
            return None
        return sum(u["total_tokens"] for u in self.usages)


class MeasuredTools:
    def __init__(self, provider):
        self.provider = provider
        self.knowledge = provider.knowledge
        self.successful = Counter()

    async def execute(self, name, arguments, allowed, evidence=None, *, tenant_id=None):
        result = await self.provider.execute(
            name, arguments, allowed, evidence, tenant_id=tenant_id
        )
        self.successful[
            (
                name,
                digest(
                    {
                        "name": name,
                        "arguments": arguments,
                        "evidence": evidence,
                        "tenant_id": str(tenant_id),
                    }
                ),
            )
        ] += 1
        return result


class Environment:
    def __init__(self, settings, registry):
        self.settings, self.registry = settings, registry
        self.resources = Resources(settings)

    async def open(self):
        await self.resources.check_postgres()
        await self.resources.check_redis()
        async with self.resources.sessions() as db:
            auth = AuthService(db, self.settings)
            issued = await auth.register(
                RegisterInput(
                    email=f"benchmark-{uuid4().hex}@example.com",
                    password=uuid4().hex + uuid4().hex,
                    display_name="隔离评测",
                )
            )
            self.context = await auth.resolve(issued.token)
            self.project = (
                await ResearchService(db, self.context).create_project(
                    ProjectInput(title="Research benchmark"), str(uuid4())
                )
            ).data.id

    async def prepare(self, message, mode):
        async with self.resources.sessions() as db:
            thread = await ResearchService(db, self.context).create_thread(
                ThreadInput(project_id=self.project, title="Benchmark case"), str(uuid4())
            )
            return await RunPreparation(db, self.context, self.registry).prepare(
                thread.data.id, RunRequest(user_message=message, mode=mode), str(uuid4())
            )


def comparable_report(report, evidence):
    # Preserve citation-to-source identity while removing per-run IDs.
    refs = {
        row["id"]: digest(
            {"url": row["url"], "excerpt": row["excerpt"], "category": row["category"]}
        )
        for row in evidence
    }
    text = json.dumps(report, ensure_ascii=False, sort_keys=True)
    text = re.sub(
        r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}",
        lambda match: refs.get(match.group(), "<id>"),
        text,
    )
    return digest(
        {
            "report": json.loads(text),
            "sources": sorted({(row["url"], row["excerpt"]) for row in evidence}),
        }
    )


def fee_fixture_check(report, evidence, searches, statement):
    section = next(row for row in report["sections"] if row["skill_id"] == "pricing_analysis")
    refs = {row["id"] for row in evidence if statement in row["excerpt"]}
    cited = any(
        row["statement"] == statement and bool(set(row["evidence_ids"]) & refs)
        for row in section["narrative"]
    )
    return {
        "pricing_contains_cited_fee": cited,
        "gap_search_executed": any(
            row["key"].startswith("search-gap:") and row["status"] == "completed"
            for row in searches
        ),
        "fee_evidence_count": len(refs),
    }


async def persisted_prediction(store):
    versions = sorted(await store.rows(ReportVersion), key=lambda row: row.version)
    evidence = await store.evidence()
    reviews = await store.rows(QualityReview)
    calls = await store.rows(ToolCall)
    run = await store.run()
    return versions, {
        "run_status": run.status,
        "run_error_code": run.error_code,
        "report_versions": [
            {"version": row.version, "content": row.content_json, "document": row.document_json}
            for row in versions
        ],
        "evidence": evidence,
        "reviews": [row.payload for row in reviews],
        "search_calls": [
            {"arguments": row.args_redacted_json, "status": row.status, "key": row.idempotency_key}
            for row in calls
            if row.tool_name == "deepseek_search"
        ],
    }


async def execute_pipeline(case, env, model, tools, controlled, variant="default"):
    message = "CONTROLLED Alpha pricing comparison" if controlled else case.input["user_message"]
    # The controlled graph always uses one frozen task, not the case's real-world products.
    mode = "standard" if controlled else case.input.get("mode", "quick")
    prepared = await env.prepare(message, mode)
    settings = (
        env.settings.model_copy(update={"research_max_repairs": 0})
        if (case.module == "reviewer" and variant == "repair_disabled")
        else env.settings
    )
    measured_tools = MeasuredTools(tools)
    runner = ResearchRunner(env.resources, settings, model, measured_tools)
    store = ResearchStore(env.resources.sessions, env.context, prepared.run_id)
    started = time.perf_counter()
    await runner.execute(env.context, prepared.run_id)
    recovery = {}
    if case.module == "recovery":
        snapshot = await runner.resume_snapshot(env.context, prepared.run_id)
        before = model.successful.copy()
        tools_before = measured_tools.successful.copy()
        executor = LocalRunExecutor(runner, 1)
        try:
            async with env.resources.sessions() as db:
                await RunService(db, env.context, executor).resume(
                    prepared.run_id, str(uuid4()), env.settings
                )
            task = executor.tasks.get(prepared.run_id)
            if task is None:
                raise RuntimeError("resume_task_missing")
            await task
        finally:
            await executor.close()
        recovery = {
            "fault_injected": model.injected,
            "checkpoint_found": snapshot is not None,
            "recovered": (await store.run()).status == "completed",
            "model_successful_calls_before": sum(before.values()),
            "tool_successful_calls_before": sum(tools_before.values()),
            "repeated_model_calls": sum(
                model.successful[key] - count for key, count in before.items()
            ),
            "external_search_calls_before": sum(
                count
                for (name, _), count in tools_before.items()
                if name in {"deepseek_search", "bocha_search"}
            ),
            "repeated_external_search_calls": sum(
                measured_tools.successful[key] - count
                for key, count in tools_before.items()
                if key[0] in {"deepseek_search", "bocha_search"}
            ),
            "repeated_tool_calls_by_name": {
                name: sum(
                    measured_tools.successful[key] - count
                    for key, count in tools_before.items()
                    if key[0] == name
                )
                for name in {key[0] for key in tools_before}
            },
            "successful_calls_before": sum(before.values()) + sum(tools_before.values()),
            "repeated_successful_calls": sum(
                model.successful[key] - count for key, count in before.items()
            )
            + sum(measured_tools.successful[key] - count for key, count in tools_before.items()),
            "initial_pending_nodes": list(snapshot.next) if snapshot else [],
        }
    elapsed = (time.perf_counter() - started) * 1000
    versions, prediction = await persisted_prediction(store)
    prediction.update(recovery)
    prediction.update(
        {
            "executed_user_message": message,
            "executed_mode": mode,
            "fixture": "Alpha implementation fee" if controlled else None,
            "annotation_status": "pending_semantic_rubric",
        }
    )
    if not versions:
        raise ValueError("pipeline_report_missing")
    prediction["output_digest"] = comparable_report(
        versions[-1].content_json, prediction["evidence"]
    )
    return prediction, elapsed, str(prepared.run_id)
