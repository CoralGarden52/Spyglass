"""Controlled synthetic contracts for disposable DB tests; never imported by production."""

import asyncio
import re
from collections import Counter
from typing import Any
from uuid import UUID

from app.agent.runtime.contracts import ModelInput, ModelReply
from app.agent.tools.registry import ToolRegistry
from app.domain.search import SearchResultMetadata

QUOTE = "Alpha is fast and easy but expensive."
SECOND_QUOTE = "Another user says Alpha is reliable."


def decision_frame(names: list[str], ref: str, scope: dict[str, Any]) -> dict[str, Any]:
    return {
        "research_question": "Which workflow should the team validate before product investment?",
        "comparison_basis": "Compare the same synthetic collaboration task and monthly plan.",
        "competitor_selection": [
            {
                "competitor_name": name,
                "relationship": "focal"
                if scope["scope_type"] == "product" and name == scope["subject"]
                else "direct",
                "rationale": "Controlled source covers this product's shared user task",
                "evidence_ids": [ref],
            }
            for name in names
        ],
        "scenario_decisions": [
            {
                "scenario": "Validate shared editing",
                "target_user": "Small development teams",
                "preferred_products": names[:1],
                "rationale": "Controlled workflow evidence supports testing this option",
                "tradeoff": "Postpone advanced deployment until the pilot completes",
                "evidence_ids": [ref],
            }
        ],
    }


def report_synthesis(ref: str | None) -> dict[str, Any]:
    if ref is None:
        return {"executive_summary": None, "key_findings": [], "actions": []}
    return {
        "executive_summary": {
            "statement": "Competitive landscape summary: compare basic and advanced "
            "capability coverage, then prioritize the smallest paid pilot.",
            "evidence_ids": [ref],
        },
        "key_findings": [
            {"statement": statement, "evidence_ids": [ref]}
            for statement in [
                "Capability coverage includes both basic and advanced workflows.",
                "Paid access starts at USD 10 per month in the synthetic source.",
                "User feedback links perceived value to reliability and price.",
            ]
        ],
        "actions": [
            {
                "priority": priority,
                "target_user": "Small development teams",
                "problem": problem,
                "action": action,
                "expected_impact": impact,
                "success_metric": metric,
                "tradeoff": tradeoff,
                "evidence_ids": [ref],
                "owner_role": "Product manager",
                "time_horizon": "Proposed discovery stage",
                "validation_plan": "Pilot one real task; proceed only if it can be completed "
                "without a blocking workflow defect, otherwise revise the hypothesis",
            }
            for priority, problem, action, impact, metric, tradeoff in [
                (
                    "P0",
                    "Unclear workflow fit",
                    "Pilot the basic workflow before buying advanced seats",
                    "Reduce unused paid seats",
                    "Weekly active seats and cost per completed workflow",
                    "Defer a company-wide advanced rollout until the pilot completes",
                ),
                (
                    "P1",
                    "Inconsistent cost assumptions",
                    "Compare paid options using one workload",
                    "Clarify cost per task",
                    "Monthly cost per completed task",
                    "Defer plans without comparable billing terms",
                ),
                (
                    "P2",
                    "Unclear advanced capability value",
                    "Expand after reviewing weekly adoption",
                    "Improve seat utilization",
                    "Share of active advanced seats",
                    "Defer low-use advanced features",
                ),
            ]
        ],
    }


def competitive_assessment(names: list[str], ref: str | None) -> dict[str, Any]:
    """Synthetic ratings for contract tests only; not research results."""
    return {
        "dimensions": ["产品能力", "定价"],
        "scores": {
            dimension: {
                name: {
                    "score": 3 if ref else None,
                    "evidence_ids": [ref] if ref else [],
                    "explanation": f"{name} synthetic fixture supports this rating"
                    if ref
                    else f"{name} 证据不足，未检索到可比资料",
                }
                for name in names
            }
            for dimension in ["产品能力", "定价"]
        },
        "weights": {"产品能力": 0.6, "定价": 0.4},
        "methodology": "CONTROLLED SYNTHETIC FIXTURE. 0-5, higher is better: 0 no supported "
        "capability, 3 meets the fixture task, 5 fully meets advanced tasks. Product/pricing "
        "weights 0.6/0.4 reflect workflow priority. Compare the fixture edition at source "
        "observation time. Missing evidence leaves null scores; no overall rank is computed.",
    }


class ControlledTools(ToolRegistry):
    def __init__(self) -> None:
        self.search_count = 0

    async def execute(
        self,
        name: str,
        arguments: dict[str, Any],
        allowed: list[str],
        evidence: list[dict[str, Any]] | None = None,
        *,
        tenant_id: UUID | None = None,
    ) -> list[dict[str, Any]]:
        if name not in allowed:
            raise PermissionError("tool_not_permitted")
        if name == "knowledge_retrieval":
            return []
        if name == "evidence_search":
            return evidence or []
        if name == "web_fetch":
            return []
        self.search_count += 1
        product = "Beta" if re.search(r"\bBeta\b", arguments["query"]) else "Alpha"
        rows = [
            {
                "url": f"https://{product.lower()}.example/source/{self.search_count}",
                "title": "CONTROLLED SYNTHETIC FIXTURE",
                "excerpt": (
                    "Alpha supports basic and advanced features. Price USD 10 per month. "
                    f"{QUOTE} {SECOND_QUOTE} Source revision {self.search_count}."
                ).replace("Alpha", product),
                "origin": "search_snippet",
                "published_at": None,
            }
        ]

        for row in rows:
            row["origin"] = "search_summary"
            row["published_at"] = "2026-10-19T00:00:00Z"
            row["search_query"] = arguments["query"]
            row["search_result"] = SearchResultMetadata(
                title=row["title"],
                url=row["url"],
                snippet="Synthetic short UI snippet",
                summary=row["excerpt"],
                content=row["excerpt"],
                rerank_score=2.4,
                authority=4,
                date="2026-10-19T00:00:00Z",
                site_name="Controlled fixture",
            ).model_dump(mode="json")
        return rows


class ControlledModel:
    def __init__(
        self,
        repair_target: str | None = None,
        unchanged: bool = False,
        always_fail: bool = False,
        slow_analysis: float = 0.06,
        invalid_schema: bool = False,
    ):
        self.repair_target, self.unchanged, self.always_fail = repair_target, unchanged, always_fail
        self.slow_analysis, self.invalid_schema = slow_analysis, invalid_schema
        self.calls: Counter[str] = Counter()
        self.active_analysts = 0
        self.peak_analysts = 0

    async def generate(self, call: ModelInput) -> ModelReply:
        if call.output_schema.get("title") == "EvidenceRouting":
            checks = []
            for index, issue in enumerate(call.context["issues"]):
                if issue["target"] != "collector" or issue.get("search_gap") is not None:
                    continue
                source = call.context["untrusted_evidence"][0]
                checks.append(
                    {
                        "gap": {
                            "competitor_name": "Alpha",
                            "category": "product",
                            "missing_information": "basic and advanced capability",
                        },
                        "skill_id": issue["skill_id"],
                        "availability": "available",
                        "support": [{"evidence_id": source["id"], "quote": source["excerpt"][:80]}],
                        "issue_indexes": [index],
                    }
                )
            return ModelReply(data={"checks": checks}, model="controlled-test-provider", usage=None)
        role = call.role
        schema_title = call.output_schema.get("title")
        if role == "analyst":
            key = call.context.get("skill_id", role)
        elif schema_title == "SectionNarrativeOutline":
            key = "section_writer"
        elif schema_title == "AssessmentOutline":
            key = "assessor"
        else:
            key = role
        self.calls[key] += 1
        data: dict[str, Any]
        if call.output_schema.get("title") == "IntakeDraft":
            message = call.context["request"]["user_message"]
            greeting = message in {"你好", "Hello!", "你能做什么"}
            competitive = "竞品" in message
            names = ["Trae", "Cursor", "Windsurf", "Claude Code", "GitHub Copilot", "Zed"]
            domain_research = message == "给出手机硬件领域的产品分析"
            if domain_research:
                names = [
                    "苹果 iPhone",
                    "三星 Galaxy",
                    "小米手机",
                    "华为手机",
                    "OPPO 手机",
                    "vivo 手机",
                ]
            data = {
                "intent": "greeting" if greeting else "research",
                "comparison_requested": competitive or domain_research,
                "scope_type": "domain" if domain_research else "product",
                "subject": "" if greeting else "Trae" if competitive else "Alpha",
                "domain": "" if greeting else "AI 代码编辑器" if competitive else "受控测试软件",
                "competitor_names": [] if greeting else names if competitive else ["Alpha"],
                "dimensions": [] if greeting else ["功能对比", "定价策略", "用户口碑", "SWOT"],
                "reply": "你好，我是竞品分析师 Spyglass，你想分析哪些产品？" if greeting else None,
            }
            if domain_research:
                data.update(
                    subject="手机硬件领域的产品分析", domain="智能手机整机", competitor_names=names
                )
        elif role == "planner":
            message = call.context["request"]["user_message"]
            if message in {"你好", "Hello!", "你能做什么"}:
                data = {
                    "intent": "greeting",
                    "competitor_names": [],
                    "scope": "问候与能力介绍",
                    "reply": (
                        "你好，我是竞品分析师 Spyglass，可以帮你对比产品能力、定价、"
                        "用户评价和市场定位。你想分析哪些产品？"
                    ),
                }
            else:
                data = {"competitor_names": ["Alpha"], "scope": "Controlled fixture research"}
        elif role == "collector":
            data = {
                "searches": [
                    {"query": "Alpha " + kind, "category": kind}
                    for kind in ("product", "pricing", "review")
                ]
            }
        elif role == "normalizer":
            evidence = call.context["untrusted_evidence"]
            review = next(
                (
                    e
                    for e in evidence
                    if e["category"] == "review"
                    and e["origin"] == "search_content"
                    and QUOTE in e["excerpt"]
                ),
                None,
            )
            data = {
                "profiles": [{"name": "Alpha", "evidence_ids": []}],
                "reviews": [
                    {
                        "competitor_name": "Alpha",
                        "evidence_id": review["id"],
                        "quote": QUOTE,
                        "source_platform": "controlled fixture",
                        "source_kind": "user_post",
                    }
                ]
                if review
                else [],
                "limitations": [],
            }
        elif role == "analyst":
            self.active_analysts += 1
            self.peak_analysts = max(self.peak_analysts, self.active_analysts)
            try:
                await asyncio.sleep(self.slow_analysis)
            finally:
                self.active_analysts -= 1
            evidence = call.context["untrusted_evidence"]
            evidence_id = evidence[0]["id"]
            claim = {
                "statement": "Alpha supports "
                + (
                    "basic features"
                    if self.calls[key] == 1 or self.unchanged
                    else "basic and advanced features"
                ),
                "evidence_ids": [evidence_id],
                "evidence_status": "supported",
            }
            data = {"schema_version": 1, "status": "complete", "limitations": []}
            if self.invalid_schema and key == "product_capability" and self.calls[key] == 1:
                data = {"bad_output": True}
            elif key == "product_capability":
                data.update(positioning=[claim], features=[])
            elif key == "pricing_analysis":
                data["plans"] = [
                    {
                        **claim,
                        "statement": "Alpha costs USD 10 per month",
                        "plan_name": "Controlled plan",
                        "amount": "10",
                        "currency": "USD",
                        "billing_unit": "month",
                        "observed_at": "2026-10-20T00:00:00Z",
                    }
                ]
            elif key == "user_sentiment":
                sample = call.context["review_samples"][0]
                data.update(
                    reviews=[
                        {
                            "evidence_id": sample["evidence_id"],
                            "source_platform": "fixture",
                            "fingerprint": "ignored-model-fingerprint",
                            "overall_sentiment": "mixed",
                            "aspects": [
                                {
                                    "aspect_key": "performance",
                                    "opinion_span": "fast",
                                    "sentiment": "positive",
                                    "evidence_id": sample["evidence_id"],
                                },
                                {
                                    "aspect_key": "pricing",
                                    "opinion_span": "expensive",
                                    "sentiment": "negative",
                                    "evidence_id": sample["evidence_id"],
                                },
                            ],
                        }
                    ],
                    sampling_bias=["Controlled synthetic test sample, not business data"],
                )
            elif key == "swot_analysis":
                data.update(strengths=[claim], weaknesses=[], opportunities=[], threats=[])
            elif key == "market_landscape":
                data.update(participants=[claim], positioning_differences=[])
            elif key == "business_model":
                data.update(revenue_paths=[claim], channels_and_costs=[])
            else:
                data.update(opportunities=[claim], risks=[], recommendations=[])
        elif role == "writer":
            if call.output_schema.get("title") == "SectionNarrativeOutline":
                return ModelReply(
                    data={
                        "skill_id": call.context["skill_id"],
                        "narrative": call.context.get("existing_narrative") or [],
                    },
                    model="controlled-test-provider",
                    usage=None,
                )
            evidence = call.context["untrusted_evidence"]
            detail = next(
                (row for row in evidence if row["category"] == "pricing"),
                evidence[0] if evidence else None,
            )
            pricing = []
            for name in call.context["competitor_names"]:
                source = next(
                    (
                        row
                        for row in evidence
                        if row["category"] == "pricing"
                        and row["locator"]["competitor_name"] == name
                    ),
                    None,
                )
                if source:
                    pricing.append(
                        {
                            "competitor_name": name,
                            "free_boundary": "No sourced free tier",
                            "paid_entry": "USD 10 per user per month",
                            "typical_cost": "One user, one month, monthly billing: "
                            "USD 10 x 1 = USD 10",
                            "key_limits": "Basic features; advanced features need "
                            "the advanced plan",
                            "evidence_ids": [source["id"]],
                        }
                    )
            data = {
                "title": "Controlled fixture report"
                if self.calls["writer"]
                else "Incomplete fixture report",
                **report_synthesis(detail["id"] if detail else None),
                "competitive_assessment": competitive_assessment(
                    call.context["competitor_names"], detail["id"] if detail else None
                )
                if call.context["mode"] != "quick"
                else None,
                "sections": [
                    {
                        "skill_id": key,
                        "pricing_comparison": pricing if key == "pricing_analysis" else [],
                        "narrative": [
                            {
                                "statement": f"Evidence-based narrative for {key}: "
                                "Alpha provides basic and advanced features. "
                                "Evaluate these capabilities against the monthly price "
                                "before selecting a plan.",
                                "evidence_ids": [detail["id"]],
                            }
                        ]
                        if detail is not None
                        else [],
                    }
                    for key in call.context["artifacts"]
                ],
            }
            scope = call.context["request"].get("research_brief")
            if scope and detail:
                data["decision_frame"] = decision_frame(
                    call.context["competitor_names"], detail["id"], scope
                )
        else:
            issue = self.repair_target and (self.calls["reviewer"] == 1 or self.always_fail)
            data = {
                "passed": not bool(issue),
                "issues": [
                    {
                        "type": "contradiction"
                        if self.repair_target == "analyst"
                        else "missing_evidence"
                        if self.repair_target == "collector"
                        else "schema_error",
                        "target": self.repair_target,
                        "skill_id": "product_capability",
                        "description": "Controlled incomplete handoff",
                        "repair_request": (
                            "Use the advanced capability explicitly present in evidence"
                        ),
                    }
                ]
                if issue
                else [],
            }
        return ModelReply(data=data, model="controlled-test-provider", usage=None)


class ControlledComparisonModel(ControlledModel):
    """Two explicit synthetic products for table and citation contract checks."""

    async def generate(self, call: ModelInput) -> ModelReply:
        reply = await super().generate(call)
        if call.role == "planner":
            reply.data["competitor_names"] = ["Alpha", "Beta"]
        elif call.role == "analyst" and call.context["skill_id"] != "user_sentiment":
            if call.context["skill_id"] == "strategic_recommendation":
                reply.data["recommendations"] = reply.data["opportunities"]
            for key, values in reply.data.items():
                if not isinstance(values, list) or key == "limitations":
                    continue
                attributed = []
                for item in values:
                    for name in ["Alpha", "Beta"]:
                        evidence = next(
                            row
                            for row in call.context["untrusted_evidence"]
                            if row["locator"]["competitor_name"] == name
                        )
                        attributed.append(
                            {
                                **item,
                                "competitor_name": name,
                                "comparison_key": key,
                                "statement": item["statement"].replace("Alpha", name),
                                "evidence_ids": [evidence["id"]],
                            }
                        )
                        if key in {"plans", "strengths", "recommendations"}:
                            attributed.append(
                                {
                                    **attributed[-1],
                                    "comparison_key": key + "_advanced",
                                    "statement": f"{name} supports advanced features",
                                }
                            )
                reply.data[key] = attributed
        return reply
