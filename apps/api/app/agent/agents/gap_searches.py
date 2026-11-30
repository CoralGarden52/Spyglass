"""Turn explicit report evidence gaps into bounded, idempotent collection tasks."""

import re
from datetime import UTC, datetime
from typing import Any

from app.agent.agents.prompts import GAP_COLLECTOR, PROMPT_VERSION
from app.agent.agents.queries import gap_search_key, normalize_query, search_budget
from app.agent.runtime.context import NodeContext
from app.agent.runtime.contracts import (
    EvidenceGap,
    GapCollectionPlan,
    Issue,
    ReportDraft,
    SearchTask,
)
from app.domain.report_presentation import item_references
from app.domain.research_brief import ResearchBrief
from app.infrastructure.database.events import ToolCall
from app.infrastructure.providers.chat import ProviderError


def query_identity(query: str) -> str:
    return " ".join(query.casefold().replace('"', "").split())


def unresolved_gap_issues(
    review: dict[str, Any],
    draft: ReportDraft,
    evidence: list[dict[str, Any]],
    calls: list[ToolCall],
) -> list[Issue]:
    queries = {
        call.idempotency_key: call.args_redacted_json["query"]
        for call in calls
        if call.idempotency_key.startswith("search-gap:")
    }
    skills = {
        "product": "product_capability",
        "pricing": "pricing_analysis",
        "review": "user_sentiment",
        "market": "market_landscape",
    }
    unresolved = []
    for payload in review.get("issues", []):
        if payload.get("search_gap") is None:
            continue
        issue = Issue.model_validate(payload)
        gap = EvidenceGap.model_validate(payload["search_gap"])
        query = queries.get(gap_search_key(gap))
        recovered = {
            row["id"]
            for row in evidence
            if query is not None
            and row["category"] == gap.category
            and row.get("locator", {}).get("search_query") == query
        }
        cited: set[str] = set()
        for section in draft.sections:
            if section.skill_id != (issue.skill_id or skills[gap.category]):
                continue
            cited.update(str(ref) for claim in section.claims for ref in claim.evidence_ids)
            cited.update(str(ref) for item in section.narrative for ref in item.evidence_ids)
            cited.update(
                str(ref) for item in section.pricing_comparison for ref in item.evidence_ids
            )
            for observation in section.analysis.get("reviews", []):
                cited.update(str(ref) for ref in item_references(observation))
        if not recovered.intersection(cited):
            unresolved.append(issue)
    return unresolved


async def plan_gap_searches(
    context: NodeContext,
    plan: dict[str, Any],
    review: dict[str, Any],
    calls: list[ToolCall],
) -> list[tuple[SearchTask, str]]:
    mode = plan["request"].get("mode", "standard")
    attempted = {call.idempotency_key for call in calls}
    policy = search_budget(mode, attempted)
    if not policy["remaining_gap_searches"]:
        return []
    names = {name.casefold(): name for name in plan["competitor_names"]}
    gaps: dict[str, EvidenceGap] = {}
    for issue in review["issues"]:
        if (
            issue["target"] != "collector"
            or issue.get("type") not in {"missing_evidence", "outdated_source"}
            or issue.get("search_gap") is None
        ):
            continue
        gap = EvidenceGap.model_validate(issue["search_gap"])
        name = names.get(gap.competitor_name.strip().casefold())
        if name is None:
            continue
        gap = gap.model_copy(update={"competitor_name": name})
        key = gap_search_key(gap)
        if key not in attempted:
            gaps[key] = gap
    if not gaps:
        return []
    history = [
        call.args_redacted_json["query"] for call in calls if call.tool_name == "deepseek_search"
    ]
    scenario = next(d for d in context.definitions.values() if d["kind"] == "scenario")
    try:
        raw = await context.call(
            "collector",
            GAP_COLLECTOR + scenario["instructions"],
            {
                "plan": plan,
                "repair": review["issues"],
                "evidence_gaps": [{"gap_id": key, **gap.model_dump()} for key, gap in gaps.items()],
                "search_history": history,
                "search_policy": policy,
                "untrusted_evidence": await context.store.evidence(),
            },
            GapCollectionPlan,
            version="collector-gap-" + PROMPT_VERSION,
        )
    except ProviderError:
        # A failed gap planner cannot be replaced with unrelated broad queries.
        return []
    collection = GapCollectionPlan.model_validate(raw)
    raw_brief = plan["request"].get("research_brief")
    brief = ResearchBrief.model_validate(raw_brief) if raw_brief is not None else None
    as_of = datetime.now(UTC).date()
    used_queries = {query_identity(query) for query in history}
    selected: dict[str, SearchTask] = {}
    for search in collection.searches:
        candidate = gaps.get(search.gap_id)
        if candidate is None or search.gap_id in selected:
            continue
        if re.search(r"\bsite\s*:", search.query, re.IGNORECASE):
            continue
        matched = [
            name
            for name in names.values()
            if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", search.query, re.IGNORECASE)
        ]
        if matched != [candidate.competitor_name]:
            continue
        query = normalize_query(search.query, candidate.category, scenario["id"], as_of, brief)
        if len(query) > 128 or query_identity(query) in used_queries:
            continue
        selected[search.gap_id] = SearchTask(
            query=query, category=candidate.category, competitor_name=candidate.competitor_name
        )
        used_queries.add(query_identity(query))
        if len(selected) >= policy["remaining_gap_searches"]:
            break
    return [(task, key) for key, task in selected.items()]
