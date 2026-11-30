import asyncio
import logging
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urldefrag
from uuid import UUID, uuid5

from app.agent.agents.gap_searches import plan_gap_searches
from app.agent.agents.prompts import COLLECTOR, NORMALIZER, PLANNER, PROMPT_VERSION
from app.agent.agents.queries import (
    SEARCHES_PER_DIRECTION,
    coverage_searches,
    search_budget,
    search_direction_key,
)
from app.agent.runtime.context import NodeContext
from app.agent.runtime.contracts import CollectionPlan, NormalizedBundle, ResearchPlan, SearchTask
from app.agent.runtime.state import ResearchState
from app.domain.research_brief import ResearchBrief
from app.domain.search import SearchResultMetadata
from app.infrastructure.database.events import ToolCall
from app.infrastructure.database.knowledge import (
    CompetitorProfile,
    ResearchPlanRecord,
    ReviewSample,
)
from app.infrastructure.providers.chat import ProviderError
from app.infrastructure.research_store import digest

logger = logging.getLogger(__name__)


class CollectionNodes:
    def __init__(self, context: NodeContext):
        self.c = context

    async def ingest_evidence(self, evidence: list[dict[str, Any]]) -> None:
        knowledge = getattr(self.c, "knowledge", None)
        if knowledge is None:
            return
        try:
            # Bound the whole optional batch, so an outage cannot exhaust the Run budget.
            async with asyncio.timeout(5):
                for item in evidence:
                    scores = item["search_scores"]
                    try:
                        await knowledge.ingest(
                            self.c.store.context.tenant_id,
                            item["excerpt"],
                            source_kind="evidence",
                            source_ref={
                                "run_id": str(self.c.store.run_id),
                                "evidence_id": item["id"],
                                "url": item["url"],
                                "category": item["category"],
                                "competitor_name": item["locator"].get("competitor_name"),
                                "origin": item["origin"],
                                "published_at": scores.get("date"),
                                "rerank_score": scores.get("rerank_score"),
                                "authority": scores.get("authority"),
                            },
                        )
                    except Exception as exc:
                        logger.warning(
                            "knowledge_evidence_ingest_failed error=%s", type(exc).__name__
                        )
        except Exception as exc:
            logger.warning("knowledge_evidence_batch_failed error=%s", type(exc).__name__)

    async def planner(self, state: ResearchState) -> ResearchState:
        run = await self.c.store.run()
        request = run.request_json or {}
        scenario = next(d for d in self.c.definitions.values() if d["kind"] == "scenario")
        if request.get("research_brief") is not None:
            brief = ResearchBrief.model_validate(request["research_brief"])
            subject_label = "目标产品" if brief.scope_type == "product" else "研究主题"
            plan = ResearchPlan(
                competitor_names=brief.competitor_names,
                scope=(
                    f"{subject_label}：{brief.subject} · {brief.domain}；"
                    f"重点：{'、'.join(brief.dimensions)}"
                ),
            ).model_dump(mode="json")
            plan_id = await self.c.store.save_plan({**plan, "request": request})
            return {"plan_id": str(plan_id), "status": "running"}
        try:
            plan = await self.c.call(
                "planner",
                PLANNER + scenario["instructions"],
                {"request": request, "scenario_dimensions": scenario["manifest"]["dimensions"]},
                ResearchPlan,
                version="planner-" + PROMPT_VERSION,
            )
        except ProviderError:
            # No trustworthy scope means there is no valid collection task to execute.
            raise
        if plan.get("intent") == "greeting":
            return {"assistant_reply": plan["reply"], "status": "completed"}
        plan_id = await self.c.store.save_plan({**plan, "request": request})
        return {"plan_id": str(plan_id), "status": "running"}

    async def resolver(self, state: ResearchState) -> ResearchState:
        # Frozen database definitions were integrity-checked before compilation.
        required = {
            "product_capability",
            "pricing_analysis",
            "user_sentiment",
            "market_landscape",
            "swot_analysis",
        }
        scenarios = [d for d in self.c.definitions.values() if d["kind"] == "scenario"]
        if len(scenarios) != 1:
            raise ValueError("invalid_frozen_skills")
        # Pre-S3b Runs keep their original optional market selection when resumed.
        if tuple(map(int, scenarios[0]["version"].split("."))) < (0, 6, 0):
            required.remove("market_landscape")
        if not required <= self.c.definitions.keys():
            raise ValueError("invalid_frozen_skills")
        return {"status": "running"}

    async def collector(self, state: ResearchState) -> ResearchState:
        plans = await self.c.store.rows(ResearchPlanRecord)
        plan = plans[0].payload
        scenario = next(d for d in self.c.definitions.values() if d["kind"] == "scenario")
        previous = state.get("review_result") or {}
        as_of = datetime.now(UTC).date()
        mode = (plan.get("request") or {}).get("mode", "standard")
        raw_brief = (plan.get("request") or {}).get("research_brief")
        brief = ResearchBrief.model_validate(raw_brief) if raw_brief is not None else None
        calls = await self.c.store.rows(ToolCall)
        attempted = {call.idempotency_key for call in calls}
        policy = search_budget(mode, attempted)
        budget_left = min(policy["remaining_search_budget"], policy["remaining_initial_searches"])
        saved_pages = await self.c.store.collection_pages()
        fetched = {
            page["fetch_url"]: [{"url": page["url"], "text": page["excerpt"]}]
            for page in saved_pages
            if page["origin"] == "web_fetch"
        }
        fetch_locks: dict[str, asyncio.Lock] = {}

        async def enrich(page: dict[str, Any], category: str) -> None:
            if page.get("search_result") is None:
                return
            native = SearchResultMetadata.model_validate(page["search_result"])
            content = native.content.strip()
            if content:
                await self.c.store.save_source(
                    {**page, "origin": "search_content", "excerpt": content[:14000]}, category
                )
            # DeepSeek has no completeness flag. Shorter-than-summary bodies, bodies
            # under 200 characters and explicit truncation markers require a safe fetch.
            incomplete = (
                len(content) < max(200, len(native.summary.strip()))
                or content == native.summary.strip()
                or content.lower().endswith(("...", "…", "[truncated]", "[截断]"))
            )
            if not native.high_quality or not incomplete:
                return
            url = urldefrag(page["url"])[0]
            key = "web-fetch:" + digest(url)
            async with fetch_locks.setdefault(url, asyncio.Lock()):
                if url not in fetched:
                    if key in attempted:
                        return
                    attempted.add(key)
                    try:
                        fetched[url] = await self.c.tool(
                            "web_fetch", {"url": url}, scenario["id"], idempotency_key=key
                        )
                    except ProviderError:
                        # A rejected/failed fetch consumes its slot; keep the search evidence.
                        fetched[url] = []
                for result in fetched[url]:
                    if result["text"].strip():
                        await self.c.store.save_source(
                            {
                                **page,
                                "url": result["url"],
                                "excerpt": result["text"][:14000],
                                "origin": "web_fetch",
                                "fetch_url": url,
                            },
                            category,
                        )

        # A pause after saving a search hit must still allow its unattempted fetch.
        for page in saved_pages:
            if page["origin"] in {"search_summary", "search_snippet"}:
                await enrich(page, page["category"])
        if previous.get("issues"):
            searches = await plan_gap_searches(self.c, plan, previous, calls)
        else:
            remaining = [
                task
                for task in coverage_searches(
                    plan["competitor_names"], None, mode, scenario["id"], as_of, brief=brief
                )[: policy["max_initial_searches"]]
                if search_direction_key(task) not in attempted
            ][:budget_left]
            if not remaining:
                evidence = await self.c.store.evidence()
                if not evidence:
                    raise ProviderError("collection_unavailable")
                await self.ingest_evidence(evidence)
                return {"evidence_ids": [e["id"] for e in evidence]}
            try:
                raw = await self.c.call(
                    "collector",
                    COLLECTOR + scenario["instructions"],
                    {
                        "plan": plan,
                        "repair": [],
                        "as_of_utc": as_of.isoformat(),
                        "search_policy": {
                            **policy,
                            "max_per_product_direction": SEARCHES_PER_DIRECTION[mode],
                            "retry_empty_results": False,
                            "remaining_core_directions": [
                                {
                                    "competitor_name": t.competitor_name,
                                    "category": t.category,
                                    "search_index": t.search_index,
                                }
                                for t in remaining
                            ],
                            "allow_market": mode != "quick",
                        },
                    },
                    CollectionPlan,
                    version="collector-evidence-s1-" + PROMPT_VERSION,
                )
                collection = CollectionPlan.model_validate(raw)
            except ProviderError:
                # Query planning is optional; trusted scope still allows bounded real searches.
                collection = None
            searches = [
                (task, search_direction_key(task))
                for task in coverage_searches(
                    plan["competitor_names"], collection, mode, scenario["id"], as_of, brief=brief
                )[: policy["max_initial_searches"]]
                if search_direction_key(task) not in attempted
            ][:budget_left]
        gate = asyncio.Semaphore(3)

        async def collect(task: SearchTask, key: str) -> None:
            async with gate:
                try:
                    pages = await self.c.tool(
                        "deepseek_search",
                        {"query": task.query, "count": 3, "need_content": True},
                        scenario["id"],
                        idempotency_key=key,
                    )
                except ProviderError:
                    return
                summaries = []
                for page in pages:
                    native = page.get("search_result")
                    summary = {
                        **page,
                        "competitor_name": task.competitor_name,
                        **(
                            {"excerpt": native["summary"][:6000], "origin": "search_summary"}
                            if native is not None
                            else {}
                        ),
                    }
                    await self.c.store.save_source(summary, task.category)
                    summaries.append(summary)
                # Save the whole search batch before a slow fetch can be interrupted.
                for summary in summaries:
                    await enrich(summary, task.category)

        await asyncio.gather(*(collect(task, key) for task, key in searches))
        evidence = await self.c.store.evidence()
        if not evidence:
            raise ProviderError("collection_unavailable")
        await self.ingest_evidence(evidence)
        return {"evidence_ids": [e["id"] for e in evidence]}

    async def normalizer(self, state: ResearchState) -> ResearchState:
        evidence = await self.c.store.evidence()
        plans = await self.c.store.rows(ResearchPlanRecord)
        try:
            result = NormalizedBundle.model_validate(
                await self.c.call(
                    "normalizer",
                    NORMALIZER,
                    {"plan": plans[0].payload, "untrusted_evidence": evidence},
                    NormalizedBundle,
                    version="normalizer-" + PROMPT_VERSION,
                )
            )
        except ProviderError:
            return {"profile_ids": []}
        valid = {e["id"]: e for e in evidence}
        profiles = []
        for profile in result.profiles:
            if profile.name not in plans[0].payload["competitor_names"]:
                continue
            if any(str(i) not in valid for i in profile.evidence_ids):
                continue
            if profile.website not in {valid[str(i)]["url"] for i in profile.evidence_ids}:
                profile.website = None
            profile_id = uuid5(self.c.store.run_id, "profile:" + profile.name.casefold())
            await self.c.store.put(
                CompetitorProfile,
                {
                    "id": profile_id,
                    "canonical_name": profile.name,
                    "profile_json": profile.model_dump(mode="json"),
                },
            )
            profiles.append(str(profile_id))
        for review in result.reviews:
            source = valid.get(str(review.evidence_id))
            if (
                not source
                or source["category"] != "review"
                or review.quote not in source["excerpt"]
                or review.competitor_name not in plans[0].payload["competitor_names"]
            ):
                continue
            fingerprint = digest(
                [review.competitor_name.casefold(), " ".join(review.quote.casefold().split())]
            )
            await self.c.store.put(
                ReviewSample,
                {
                    "id": uuid5(self.c.store.run_id, "review:" + fingerprint),
                    "evidence_id": review.evidence_id,
                    "source_id": UUID(source["source_id"]),
                    "fingerprint": fingerprint,
                    "payload": {**review.model_dump(mode="json"), "fingerprint": fingerprint},
                },
            )
        return {"profile_ids": profiles}
