"""Bounded public search coverage, independent of model ordering and availability."""

import hashlib
import re
from datetime import date, timedelta
from typing import Literal

from app.agent.runtime.contracts import CollectionPlan, SearchTask
from app.domain.research_brief import ResearchBrief

CORE_CATEGORIES: tuple[Literal["product", "pricing", "review"], ...] = (
    "product",
    "pricing",
    "review",
)


def search_direction_key(task: SearchTask) -> str:
    if not task.competitor_name:
        raise ValueError("search_direction_requires_competitor")
    identity = " ".join(task.competitor_name.casefold().split())
    value = (identity + "\0" + task.category).encode()
    return "search-direction:" + hashlib.sha256(value).hexdigest()


def scope_query(query: str, category: str, as_of: date, brief: ResearchBrief) -> str:
    query = re.sub(r"\b(?:after|before)\s*:\S+", "", query, flags=re.IGNORECASE)
    context = [brief.domain[:32]]
    if brief.market != "不限":
        context.append(brief.market)
    if brief.target_user != "不限":
        context.append(brief.target_user)
    for value in context:
        if value.casefold() not in query.casefold():
            query += " " + value
    days = {"优先最新（近一月）": 30, "近一年即可": 365, "不限时间": None}[brief.freshness]
    if category in {"review", "market"} and days is not None:
        query += " after:" + (as_of - timedelta(days=days)).isoformat()
    return " ".join(query.split())


def default_query(
    name: str, category: str, scenario: str, as_of: date, brief: ResearchBrief | None = None
) -> str:
    identity = "AI software" if scenario == "ai_llm" else "product"
    terms = {
        "product": "official features documentation",
        "pricing": "official pricing plans billing",
        "review": "user reviews feedback after:" + (as_of - timedelta(days=365)).isoformat(),
        "market": "market competitors news after:" + (as_of - timedelta(days=365)).isoformat(),
    }
    if brief is not None:
        terms["review"] = "user reviews feedback"
        terms["market"] = "market competitors news"
    tail = " " + identity + " " + terms[category]
    if brief is not None:
        tail = " " + scope_query(tail, category, as_of, brief)
    # Reserve the semantic suffix rather than truncating away the category/date.
    label = " ".join(name.replace('"', " ").split())[: 126 - len(tail)]
    return '"' + label + '"' + tail


def coverage_searches(
    names: list[str],
    collection: CollectionPlan | None,
    mode: str,
    scenario: str,
    as_of: date,
    *,
    brief: ResearchBrief | None = None,
) -> list[SearchTask]:
    # Mode changes analysis depth, never the number of searches for one direction.
    names = list({name.strip().casefold(): name.strip() for name in names}.values())
    candidates: list[SearchTask] = []
    for task in collection.searches if collection else []:
        # No authoritative official-domain map exists at this stage. Do not execute
        # model-invented site restrictions; discovery queries find public official pages.
        if re.search(r"\bsite\s*:", task.query, re.IGNORECASE):
            continue
        matched = [
            n
            for n in names
            if re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", task.query, re.IGNORECASE)
        ]
        if len(matched) == 1:
            query = " ".join(task.query.split())
            if scenario == "ai_llm" and "ai software" not in query.casefold():
                query += " AI software"
            if brief is not None:
                query = scope_query(query, task.category, as_of, brief)
            elif task.category in {"review", "market"}:
                query = re.sub(r"\bafter\s*:\S+", "", query, flags=re.IGNORECASE).strip()
                query += " after:" + (as_of - timedelta(days=365)).isoformat()
            if len(query) > 128:
                query = default_query(matched[0], task.category, scenario, as_of, brief)
            candidates.append(
                task.model_copy(update={"query": query, "competitor_name": matched[0]})
            )
    selected: list[SearchTask] = []
    used: set[tuple[str | None, str]] = set()
    for category in CORE_CATEGORIES:
        for name in names:
            candidate = next(
                (t for t in candidates if t.category == category and t.competitor_name == name),
                None,
            )
            task = candidate or SearchTask(
                query=default_query(name, category, scenario, as_of, brief),
                category=category,
                competitor_name=name,
            )
            selected.append(task)
            used.add((task.competitor_name, task.category))
    for task in candidates:
        if len(selected) >= 40:
            break
        direction = (task.competitor_name, task.category)
        if mode != "quick" and task.category == "market" and direction not in used:
            selected.append(task)
            used.add(direction)
    return selected
