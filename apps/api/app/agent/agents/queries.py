"""Bounded public search coverage, independent of model ordering and availability."""

import hashlib
import re
from datetime import date, timedelta
from typing import Literal

from app.agent.runtime.contracts import CollectionPlan, EvidenceGap, SearchTask
from app.domain.research_brief import ResearchBrief

CORE_CATEGORIES: tuple[Literal["product", "pricing", "review"], ...] = (
    "product",
    "pricing",
    "review",
)
MAX_SEARCHES = 120
SEARCHES_PER_DIRECTION = {"quick": 1, "standard": 3, "deep": 5}


def search_budget(mode: str, attempted: set[str]) -> dict[str, int]:
    gap_limit = SEARCHES_PER_DIRECTION[mode]
    initial = sum(key.startswith("search-direction:") for key in attempted)
    gaps = sum(key.startswith("search-gap:") for key in attempted)
    remaining = max(0, MAX_SEARCHES - initial - gaps)
    return {
        "max_total_searches": MAX_SEARCHES,
        "max_initial_searches": MAX_SEARCHES - gap_limit,
        "remaining_initial_searches": max(0, MAX_SEARCHES - gap_limit - initial),
        "max_gap_searches": gap_limit,
        "remaining_gap_searches": min(remaining, max(0, gap_limit - gaps)),
        "remaining_search_budget": remaining,
    }


def gap_search_key(gap: EvidenceGap) -> str:
    identity = "\0".join(
        " ".join(value.casefold().split())
        for value in (gap.competitor_name, gap.category, gap.missing_information)
    )
    # Replanning the same gap cannot repeat its paid search, even with different wording.
    return "search-gap:" + hashlib.sha256(identity.encode()).hexdigest()


def search_direction_key(task: SearchTask) -> str:
    if not task.competitor_name:
        raise ValueError("search_direction_requires_competitor")
    identity = " ".join(task.competitor_name.casefold().split())
    value = (identity + "\0" + task.category).encode()
    key = "search-direction:" + hashlib.sha256(value).hexdigest()
    # Slot zero retains the key used by existing Runs; wording never resets a slot.
    return key if task.search_index == 0 else key + ":" + str(task.search_index)


def scope_query(query: str, category: str, as_of: date, brief: ResearchBrief) -> str:
    query = re.sub(r"\b(?:after|before)\s*:\S+", "", query, flags=re.IGNORECASE)
    context: list[str] = []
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


def normalize_query(
    query: str, category: str, scenario: str, as_of: date, brief: ResearchBrief | None
) -> str:
    query = " ".join(query.split())
    if brief is None and scenario == "ai_llm" and "ai software" not in query.casefold():
        query += " AI software"
    if brief is not None:
        return scope_query(query, category, as_of, brief)
    if category in {"review", "market"}:
        query = re.sub(r"\bafter\s*:\S+", "", query, flags=re.IGNORECASE).strip()
        query += " after:" + (as_of - timedelta(days=365)).isoformat()
    return query


def _has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text))


def default_query(
    name: str,
    category: str,
    scenario: str,
    as_of: date,
    brief: ResearchBrief | None = None,
    *,
    search_index: int = 0,
) -> str:
    is_cjk = _has_cjk(name)
    identity = (
        (
            ("AI 软件" if is_cjk else "AI software")
            if scenario == "ai_llm"
            else ("产品" if is_cjk else "product")
        )
        if brief is None
        else ""
    )
    if is_cjk:
        terms = {
            "product": "官网 功能 介绍",
            "pricing": "官网 定价 收费",
            "review": "用户 评价 口碑 after:" + (as_of - timedelta(days=365)).isoformat(),
            "market": "市场 竞争 格局 after:" + (as_of - timedelta(days=365)).isoformat(),
        }
        variants = {
            "product": (
                "API 集成 限制",
                "更新日志 技术文档",
                "目标用户 核心定位",
                "用户体验 优缺点",
            ),
            "pricing": (
                "企业版 定价 额度",
                "付费 计费 规则",
                "免费版 权益 对比",
                "商业模式 变现",
            ),
            "review": (
                "知乎 B站 用户 使用体验 优缺点",
                "小红书 微博 用户 吐槽 稳定性",
                "用户评分 口碑",
                "痛点 需求 反馈",
            ),
            "market": (
                "市场定位 竞品",
                "行业 合作 动态",
                "市场规模 行业趋势",
                "竞争格局 主要玩家",
            ),
        }
    else:
        terms = {
            "product": "official features documentation",
            "pricing": "official pricing plans billing",
            "review": "user reviews feedback after:" + (as_of - timedelta(days=365)).isoformat(),
            "market": "market competitors news after:" + (as_of - timedelta(days=365)).isoformat(),
        }
        variants = {
            "product": (
                "integrations API limitations",
                "release notes technical documentation",
                "target users value proposition positioning",
                "user experience usability comparisons",
            ),
            "pricing": (
                "enterprise pricing usage limits",
                "billing overages regional pricing",
                "free tier pricing plans comparison",
                "business model monetization revenue",
            ),
            "review": (
                "Reddit Hacker News user experiences pros cons",
                "user complaints reliability support community",
                "user reviews ratings G2 Capterra",
                "pain points feature requests needs",
            ),
            "market": (
                "market positioning competitors",
                "industry partnerships news",
                "market size share industry trends",
                "competitive landscape major players",
            ),
        }
    if brief is not None:
        terms["review"] = "用户 评价 口碑" if is_cjk else "user reviews feedback"
        terms["market"] = "市场 竞争 格局" if is_cjk else "market competitors news"
    if search_index:
        # Report-content search terms: each slot covers a distinct section of the
        # report (positioning, features/UX, pricing/business model, reviews/needs,
        # market landscape). Count stays small; coverage comes from term diversity.
        term = variants[category][search_index - 1]
        if brief is None and category in {"review", "market"}:
            term += " after:" + (as_of - timedelta(days=365)).isoformat()
    else:
        term = terms[category]
    tail = (" " + identity if identity else "") + " " + term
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
    per_direction = SEARCHES_PER_DIRECTION[mode]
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
            query = normalize_query(task.query, task.category, scenario, as_of, brief)
            if len(query) > 128:
                query = default_query(matched[0], task.category, scenario, as_of, brief)
            candidates.append(
                task.model_copy(update={"query": query, "competitor_name": matched[0]})
            )
    selected: list[SearchTask] = []
    used_queries: dict[tuple[str, str], set[str]] = {}
    # Fix the allowed slots before reading optional model queries, so replanning
    # cannot shift the 80-search window and admit a different set of extra slots.
    slots: list[tuple[int, Literal["product", "pricing", "review", "market"], str]] = [
        (index, category, name)
        for index in range(per_direction)
        for category in CORE_CATEGORIES
        for name in names
    ]
    if mode != "quick":
        slots.extend((index, "market", name) for index in range(per_direction) for name in names)
    for search_index, category, name in slots[:MAX_SEARCHES]:
        used = used_queries.setdefault((name, category), set())
        candidate = next(
            (
                t
                for t in candidates
                if t.category == category
                and t.competitor_name == name
                and t.query.casefold() not in used
            ),
            None,
        )
        query = (
            candidate.query
            if candidate
            else next(
                query
                for index in range(per_direction)
                if (
                    query := default_query(
                        name, category, scenario, as_of, brief, search_index=index
                    )
                ).casefold()
                not in used
            )
        )
        selected.append(
            SearchTask(
                query=query, category=category, competitor_name=name, search_index=search_index
            )
        )
        used.add(query.casefold())
    return selected
