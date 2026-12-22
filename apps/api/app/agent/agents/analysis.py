import asyncio
import logging
from uuid import UUID

from app.agent.agents.prompts import ANALYST, PROMPT_VERSION
from app.agent.runtime.context import NodeContext, empty_analysis
from app.agent.runtime.state import ResearchState
from app.agent.skills.contracts import DependentAnalysisInput, EvidenceInput, ScenarioContext
from app.infrastructure.database.knowledge import ResearchPlanRecord, ReviewSample
from app.infrastructure.providers.chat import ProviderError

logger = logging.getLogger(__name__)


class AnalysisNodes:
    def __init__(self, context: NodeContext):
        self.c = context

    async def analyse(self, state: ResearchState) -> ResearchState:
        return {"status": "running"}

    async def skill(self, skill_id: str, state: ResearchState) -> str:
        skill = self.c.definitions[skill_id]
        run = await self.c.store.run()
        previous = state.get("review_result") or {}
        issues = previous.get("issues", [])
        existing = await self.c.store.artifacts()
        saved = existing.get(skill_id)
        if (
            self.c.resuming
            and saved is not None
            and saved.revision == state.get("review_count", 0) + 1
            and saved.status in {"complete", "partial"}
        ):
            return str(saved.id)
        # Analyst- or collector-directed repairs only recompute affected base Skills and dependants.
        base_skills = {
            "product_capability",
            "pricing_analysis",
            "user_sentiment",
            "market_landscape",
        }
        next_target = previous.get("next_target")
        targeted = {
            i.get("skill_id")
            for i in issues
            if i.get("skill_id") and (next_target == "collector" or i.get("target") == "analyst")
        }
        if (
            next_target in {"analyst", "collector"}
            and targeted
            and skill_id not in targeted
            and saved is not None
            and (next_target == "analyst" or getattr(saved, "status", None) == "complete")
            and skill_id in base_skills
        ):
            return str(saved.id)
        scenario = next(d for d in self.c.definitions.values() if d["kind"] == "scenario")
        try:
            if "analyst" not in skill["manifest"]["applies_to"]:
                raise ProviderError("skill_role_rejected")
            evidence = await self.c.tool("evidence_search", {}, skill_id)
            plans = await self.c.store.rows(ResearchPlanRecord)
            names = plans[0].payload["competitor_names"] if plans else []
            common = {
                "user_request": (run.request_json or {}).get("user_message", ""),
                "competitor_ids": [UUID(i) for i in state.get("profile_ids", [])],
                "evidence_ids": [UUID(e["id"]) for e in evidence],
                "scenario_context": ScenarioContext(
                    dimensions=list(scenario["manifest"]["dimensions"]),
                    source_priorities=list(scenario["manifest"]["source_priorities"]),
                    review_aspects=list(scenario["manifest"]["review_aspects"]),
                ),
            }
            dependencies = {
                k: UUID(str(v.id)) for k, v in existing.items() if k in skill["requires"]
            }
            handoff = (
                DependentAnalysisInput(**common, analysis_refs=dependencies)
                if skill["manifest"]["input_schema"] == "DependentAnalysisInput"
                else EvidenceInput(**common)
            ).model_dump(mode="json")
            prior_knowledge = []
            semantic_hits = []
            try:
                async with asyncio.timeout(5):
                    query = " ".join([skill["manifest"]["name"], *names, common["user_request"]])[
                        :400
                    ]
                    retrieved = await self.c.tool("knowledge_retrieval", {"query": query}, skill_id)
                    prior_knowledge = [
                        chunk
                        for chunk in retrieved
                        if chunk["source_ref"].get("run_id") != str(run.id)
                    ]
                    semantic_hits = [
                        chunk
                        for chunk in retrieved
                        if chunk["source_ref"].get("run_id") == str(run.id)
                    ]
            except Exception as exc:
                logger.warning("knowledge_analyst_retrieval_failed error=%s", type(exc).__name__)
            samples = (await self.c.store.rows(ReviewSample))[
                : int(skill["config"].get("review_sample_limit", 100))
            ]
            if skill_id == "user_sentiment" and not samples:
                return str(
                    await self.c.store.artifact(
                        skill,
                        empty_analysis(skill["output_schema"], "no_admitted_user_reviews"),
                        state.get("review_count", 0),
                    )
                )
            output = await self.c.call(
                "analyst",
                scenario["instructions"] + "\n" + skill["instructions"] + "\n" + ANALYST,
                {
                    "schema_version": 1,
                    "run_id": str(run.id),
                    "producer": "normalizer",
                    "skill_id": skill_id,
                    "competitor_names": names,
                    "skill_input": handoff,
                    "config": skill["config"],
                    "untrusted_evidence": evidence,
                    "prior_knowledge": {
                        "description": (
                            "历史知识库内容，仅作背景参考，不是本次证据，"
                            "不得用于本次 evidence_ids。"
                        ),
                        "chunks": prior_knowledge,
                    },
                    "semantic_evidence_hits": semantic_hits,
                    "review_samples": [r.payload for r in samples]
                    if skill_id == "user_sentiment"
                    else [],
                    "upstream": {
                        k: v.payload for k, v in existing.items() if k in skill["requires"]
                    },
                    "repair_issues": issues,
                },
                skill["output_schema"],
                f"{skill_id}:{skill['version']}:{PROMPT_VERSION}",
            )
            if names:
                for list_key in (
                    "plans",
                    "features",
                    "positioning",
                    "strengths",
                    "weaknesses",
                    "opportunities",
                    "threats",
                    "participants",
                    "positioning_differences",
                    "revenue_paths",
                    "channels_and_costs",
                    "recommendations",
                ):
                    items = output.get(list_key)
                    if not isinstance(items, list):
                        continue
                    for item in items:
                        if not isinstance(item, dict):
                            continue
                        if list_key == "plans" and isinstance(item.get("currency"), str):
                            item["currency"] = item["currency"].strip().upper()
                        if item.get("competitor_name") in set(names):
                            continue
                        if len(names) == 1:
                            item["competitor_name"] = names[0]
                        else:
                            haystack = " ".join(
                                [str(item.get("plan_name", "")), str(item.get("statement", ""))]
                            ).casefold()
                            matched = [n for n in names if n.casefold() in haystack]
                            if len(matched) == 1:
                                item["competitor_name"] = matched[0]
            if skill_id == "user_sentiment":
                by_fingerprint = {r.fingerprint: r for r in samples}
                by_evidence: dict[str, list[ReviewSample]] = {}
                for candidate in samples:
                    by_evidence.setdefault(str(candidate.evidence_id), []).append(candidate)
                accepted = {}
                skipped_reviews = 0
                for observation in output["reviews"]:
                    sample: ReviewSample | None = by_fingerprint.get(observation["fingerprint"])
                    if sample is None:
                        candidates = by_evidence.get(observation["evidence_id"], [])
                        sample = candidates[0] if len(candidates) == 1 else None
                    if sample is None or observation["evidence_id"] != str(sample.evidence_id):
                        skipped_reviews += 1
                        continue
                    normalized_quote = " ".join(sample.payload["quote"].split())
                    valid_aspects = [
                        aspect
                        for aspect in observation["aspects"]
                        if aspect["evidence_id"] == str(sample.evidence_id)
                        and (
                            aspect["opinion_span"] in sample.payload["quote"]
                            or " ".join(aspect["opinion_span"].split()) in normalized_quote
                        )
                    ]
                    if observation["aspects"] and not valid_aspects:
                        # Keep valid overall sentiment even if an aspect snippet was paraphrased.
                        valid_aspects = []
                    # Model-provided fingerprints and platform labels cannot inflate denominators.
                    observation = {
                        **observation,
                        "aspects": valid_aspects,
                        "fingerprint": sample.fingerprint,
                        "source_platform": sample.payload["source_platform"],
                    }
                    if "competitor_name" in skill["output_schema"].get("$defs", {}).get(
                        "ReviewObservation", {}
                    ).get("properties", {}):
                        observation["competitor_name"] = sample.payload["competitor_name"]
                    accepted[sample.fingerprint] = observation
                    async with self.c.store.sessions() as db:
                        row = await db.get(ReviewSample, sample.id)
                        if row is not None and row.tenant_id == self.c.store.context.tenant_id:
                            row.payload = {**row.payload, "classification": observation}
                            await db.commit()
                output["reviews"] = list(accepted.values())
                if len(accepted) < len(samples):
                    output["status"] = "partial"
                    output["limitations"].append(f"{len(samples) - len(accepted)} 条评价未完成分类")
            return str(await self.c.store.artifact(skill, output, state.get("review_count", 0)))
        except ProviderError as exc:
            output = empty_analysis(skill["output_schema"], str(exc))
            return str(await self.c.store.artifact(skill, output, state.get("review_count", 0)))

    async def product(self, state: ResearchState) -> ResearchState:
        return {"product_ref": await self.skill("product_capability", state)}

    async def pricing(self, state: ResearchState) -> ResearchState:
        return {"pricing_ref": await self.skill("pricing_analysis", state)}

    async def sentiment(self, state: ResearchState) -> ResearchState:
        return {"sentiment_ref": await self.skill("user_sentiment", state)}

    async def market(self, state: ResearchState) -> ResearchState:
        return {"market_ref": await self.skill("market_landscape", state)}

    async def legacy_synthesis(self, state: ResearchState) -> ResearchState:
        # Keep the pre-S3b join channel and pending synthesis checkpoints runnable.
        if "market_landscape" in self.c.definitions:
            await self.market(state)
        return await self.synthesis(state)

    async def synthesis(self, state: ResearchState) -> ResearchState:
        # Both depend on the completed base analyses, not on each other.
        import asyncio

        async with asyncio.TaskGroup() as tasks:
            for skill_id in ("swot_analysis", "business_model"):
                if skill_id in self.c.definitions:
                    tasks.create_task(self.skill(skill_id, state))
        if "strategic_recommendation" in self.c.definitions:
            await self.skill("strategic_recommendation", state)
        return {
            "analysis_refs": {k: str(v.id) for k, v in (await self.c.store.artifacts()).items()}
        }
