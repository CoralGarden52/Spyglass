import asyncio
import logging
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, unquote, urldefrag, urlencode, urlsplit
from uuid import UUID, uuid5

import tldextract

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
from app.agent.runtime.reviews import admit_review, mentions_product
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
SEARCH_COUNTS = {"quick": 3, "standard": 5, "deep": 8}


_OFFICIAL_TITLE_HINTS = (
    "官网",
    "官方",
    "official",
)
_DOMAIN_EXTRACTOR = tldextract.TLDExtract(
    suffix_list_urls=(), cache_dir=None, include_psl_private_domains=True
)


def _domain_key(url: str) -> str:
    host = (urlsplit(url).hostname or "").rstrip(".").casefold()
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        return ""
    return _DOMAIN_EXTRACTOR(host).top_domain_under_public_suffix or host.removeprefix("www.")


def _search_url_key(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".").casefold()
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        return ""
    if host.startswith("www."):
        host = host[4:]
    if parts.port and parts.port not in {80, 443}:
        host += f":{parts.port}"
    path = parts.path.rstrip("/") or "/"
    query = urlencode(
        sorted(
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if not key.casefold().startswith("utm_")
            and key.casefold() not in {"gclid", "fbclid", "msclkid"}
        )
    )
    return f"{parts.scheme.casefold()}://{host}{path}?{query}"


def _matches_product_candidate(competitor_name: str, text: str) -> bool:
    if mentions_product(competitor_name, text):
        return True
    cleaned = re.sub(r"[（(].*?[)）]", "", competitor_name).strip()
    if cleaned and cleaned != competitor_name and mentions_product(cleaned, text):
        return True
    for suffix in ("文档", "笔记", "表格", "云盘", "助手", "会议"):
        if cleaned.endswith(suffix) and len(cleaned) - len(suffix) >= 2:
            brand = cleaned[: -len(suffix)].strip()
            if mentions_product(brand, text) and any(
                hint in text.casefold()
                for hint in (suffix, "pricing", "plan", "定价", "版本", "付费", "协作", "办公")
            ):
                return True
    return False


def screen_search_pages(
    pages: list[dict[str, Any]], category: str, competitor_name: str
) -> list[dict[str, Any]]:
    """Annotate every candidate for audit; rejected pages never consume domain slots."""
    ranked: list[tuple[float, int, str, str, dict[str, Any]]] = []
    reasons: dict[int, str] = {}
    for index, page in enumerate(pages):
        domain = _domain_key(page["url"])
        url_key = _search_url_key(page["url"])
        if not domain or not url_key:
            continue
        native_data = page.get("search_result")
        relevance = 0.0
        authority = -1
        official = False
        if native_data is not None:
            native = SearchResultMetadata.model_validate(native_data)
            relevance = native.rerank_score if native.rerank_score is not None else 0.0
            authority = native.authority
            if not native.high_quality:
                reasons[index] = "low_or_unknown_relevance"
                continue
            if not _matches_product_candidate(
                competitor_name,
                " ".join([native.title, native.summary, native.content, unquote(page["url"])]),
            ):
                reasons[index] = "product_not_mentioned"
                continue
            official = _looks_official(
                page["url"],
                competitor_name,
                title=native.title,
                site_name=native.site_name or "",
            )
        priority = relevance + max(authority, 0) * 0.12
        if category == "pricing" and official:
            priority += 0.35
        ranked.append((priority, index, domain, url_key, page))

    seen_urls: set[str] = set()
    domain_counts: dict[str, int] = {}
    for _, index, domain, url_key, _ in sorted(ranked, key=lambda item: (-item[0], item[1])):
        if url_key in seen_urls:
            reasons[index] = "duplicate_url"
            continue
        if domain_counts.get(domain, 0) >= 2:
            reasons[index] = "domain_limit"
            continue
        seen_urls.add(url_key)
        domain_counts[domain] = domain_counts.get(domain, 0) + 1
    return [
        {**page, "screening_reason": reasons.get(index), "source_domain": _domain_key(page["url"])}
        for index, page in enumerate(pages)
    ]


def _looks_official(
    url: str, competitor_name: str | None, *, title: str = "", site_name: str = ""
) -> bool:
    if not competitor_name:
        return False
    stripped = competitor_name.strip()
    token = re.sub(r"[^a-z0-9]", "", stripped.casefold())
    if len(token) >= 3:
        host = urlsplit(url).hostname or ""
        root = _DOMAIN_EXTRACTOR(host).domain
        if token == re.sub(r"[^a-z0-9]", "", root.casefold()):
            return True
    if stripped and re.search(r"[\u4e00-\u9fff]", stripped):
        if site_name.strip().casefold() in {
            stripped.casefold(),
            stripped.casefold() + "官网",
            stripped.casefold() + "官方",
            stripped.casefold() + "帮助中心",
        }:
            return True
        if title and stripped.casefold() in title.casefold():
            lowered_title = title.casefold()
            if any(hint in lowered_title for hint in _OFFICIAL_TITLE_HINTS):
                return True
    return False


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

        fetch_budget = max(
            0, 36 - sum(1 for call in calls if getattr(call, "tool_name", None) == "web_fetch")
        )

        async def enrich(page: dict[str, Any], category: str) -> None:
            nonlocal fetch_budget
            if page.get("search_result") is None or page.get("screening_reason"):
                return
            native = SearchResultMetadata.model_validate(page["search_result"])
            content = native.content.strip()
            if content:
                await self.c.store.save_source(
                    {**page, "origin": "search_content", "excerpt": content[:14000]}, category
                )
            # DeepSeek has no completeness flag. Shorter-than-summary bodies, bodies
            # under 1500 characters and explicit truncation markers require a safe fetch.
            incomplete = (
                len(content) < max(1500, len(native.summary.strip()))
                or content == native.summary.strip()
                or content.lower().endswith(("...", "…", "[truncated]", "[截断]"))
            )
            official = _looks_official(
                page["url"],
                page.get("competitor_name"),
                title=native.title,
                site_name=native.site_name or "",
            )
            if not (native.high_quality or official) or (
                not incomplete and not (category == "pricing" and official)
            ):
                return
            url = urldefrag(page["url"])[0]
            key = "web-fetch:" + digest(url)
            async with fetch_locks.setdefault(url, asyncio.Lock()):
                if url not in fetched:
                    if key in attempted or fetch_budget <= 0:
                        return
                    attempted.add(key)
                    fetch_budget -= 1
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

        pending_enrich: list[tuple[dict[str, Any], str]] = []

        async def collect(task: SearchTask, key: str) -> None:
            async with gate:
                try:
                    pages = await self.c.tool(
                        "deepseek_search",
                        {
                            "query": task.query,
                            "count": SEARCH_COUNTS.get(mode, 5),
                            "need_content": True,
                        },
                        scenario["id"],
                        idempotency_key=key,
                    )
                except ProviderError:
                    return
                pages = screen_search_pages(pages, task.category, task.competitor_name or "")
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
                    pending_enrich.append((summary, task.category))

        await asyncio.gather(*(collect(task, key) for task, key in searches))
        # Interleave enrichment across categories (pricing/review/product/market) so
        # product searches do not exhaust web_fetch budget before pricing or review URLs.
        by_category: dict[str, list[tuple[dict[str, Any], str]]] = {
            "pricing": [],
            "review": [],
            "product": [],
            "market": [],
        }
        for item in pending_enrich:
            by_category.setdefault(item[1], []).append(item)
        ordered_enrich: list[tuple[dict[str, Any], str]] = []
        buckets = [
            by_category[cat]
            for cat in ("pricing", "review", "product", "market")
            if by_category.get(cat)
        ]
        max_len = max((len(b) for b in buckets), default=0)
        for idx in range(max_len):
            for bucket in buckets:
                if idx < len(bucket):
                    ordered_enrich.append(bucket[idx])
        for page, category in ordered_enrich:
            await enrich(page, category)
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
        admitted_reviews = 0
        for review in result.reviews:
            source = valid.get(str(review.evidence_id))
            if source is None:
                continue
            payload = admit_review(review, source, plans[0].payload["competitor_names"])
            if payload is None:
                continue
            admitted_reviews += 1
            fingerprint = payload["fingerprint"]
            await self.c.store.put(
                ReviewSample,
                {
                    "id": uuid5(self.c.store.run_id, "review:" + fingerprint),
                    "evidence_id": review.evidence_id,
                    "source_id": UUID(source["source_id"]),
                    "fingerprint": fingerprint,
                    "payload": payload,
                },
            )
        if admitted_reviews == 0:
            review_sources = [
                e
                for e in evidence
                if e.get("category") == "review"
                and e.get("origin") in {"web_fetch", "search_content"}
            ]
            if review_sources:
                try:
                    rev_bundle = NormalizedBundle.model_validate(
                        await self.c.call(
                            "normalizer",
                            NORMALIZER,
                            {"plan": plans[0].payload, "untrusted_evidence": review_sources},
                            NormalizedBundle,
                            version="normalizer-" + PROMPT_VERSION,
                        )
                    )
                    for review in rev_bundle.reviews:
                        source = valid.get(str(review.evidence_id))
                        if source is None:
                            continue
                        payload = admit_review(review, source, plans[0].payload["competitor_names"])
                        if payload is None:
                            continue
                        fingerprint = payload["fingerprint"]
                        await self.c.store.put(
                            ReviewSample,
                            {
                                "id": uuid5(self.c.store.run_id, "review:" + fingerprint),
                                "evidence_id": review.evidence_id,
                                "source_id": UUID(source["source_id"]),
                                "fingerprint": fingerprint,
                                "payload": payload,
                            },
                        )
                except ProviderError:
                    pass
        return {"profile_ids": profiles}
