import asyncio
import logging
from typing import Any, Literal, cast
from uuid import UUID

from pydantic import ValidationError

from app.agent.agents.prompts import PROMPT_VERSION, REVIEWER, WRITER
from app.agent.runtime.context import NodeContext
from app.agent.runtime.contracts import (
    CompetitiveAssessment,
    Issue,
    PricingComparison,
    ReportAction,
    ReportClaim,
    ReportDraft,
    ReportParagraph,
    ReportSection,
    ReviewResult,
    ReviewVerdict,
    SectionPlan,
    WritingOutline,
    WritingPlan,
)
from app.agent.runtime.sentiment import aggregate_reviews
from app.agent.runtime.state import ResearchState
from app.infrastructure.database.knowledge import ReportVersion, ResearchPlanRecord, ReviewSample
from app.infrastructure.providers.chat import ProviderError
from app.infrastructure.research_store import digest

logger = logging.getLogger(__name__)


def assessment_issues(
    assessment: CompetitiveAssessment | None,
    mode: str,
    names: list[str],
    valid: set[str],
) -> list[Issue]:
    if mode == "quick":
        defect = "快速报告不得输出评分矩阵，应改为有依据的定性竞争总结" if assessment else None
    elif assessment is None:
        defect = "标准和深度报告缺少多维度竞争力评估，缺证据的单元格应留空并说明证据不足"
    elif any(set(row) != set(names) for row in assessment.scores.values()):
        defect = "评分矩阵必须以统一维度覆盖全部且仅包含本次研究计划中的竞品"
    else:
        defect = None
    if defect:
        return [
            Issue(
                type="schema_error",
                target="writer",
                description=defect,
                repair_request="按报告档位修正 competitive_assessment，保留真实事实与证据缺口",
            )
        ]
    if assessment and any(
        str(ref) not in valid
        for row in assessment.scores.values()
        for cell in row.values()
        for ref in cell.evidence_ids
    ):
        return [
            Issue(
                type="missing_evidence",
                target="writer",
                description="竞争力评分引用不属于当前运行证据",
                repair_request=(
                    "逐格引用本次对应产品和维度的证据，无评分依据时保留 null 并说明证据不足"
                ),
            )
        ]
    return []


class ReportingNodes:
    def __init__(self, context: NodeContext, max_repairs: int):
        self.c, self.max_repairs = context, max_repairs

    async def build_draft(self, plan: WritingPlan | None = None) -> ReportDraft:
        artifacts = await self.c.store.artifacts()
        claims = await self.c.store.claims()
        sections = []
        for key, skill in self.c.definitions.items():
            if skill["kind"] == "scenario":
                continue
            artifact = artifacts.get(key)
            selected = (
                next((s.claim_ids for s in plan.sections if s.skill_id == key), [])
                if plan
                else [UUID(c["id"]) for c in claims if c["skill_id"] == key]
            )
            owned = [c for c in claims if c["skill_id"] == key and UUID(c["id"]) in selected]
            sections.append(
                ReportSection(
                    skill_id=key,
                    heading="市场概况与竞争格局"
                    if key == "market_landscape"
                    else skill["manifest"]["name"],
                    status=artifact.status if artifact else "insufficient_evidence",
                    claims=[
                        ReportClaim.model_validate({k: v for k, v in c.items() if k != "skill_id"})
                        for c in owned
                    ],
                    analysis=artifact.payload if artifact else {},
                    narrative=next((s.narrative for s in plan.sections if s.skill_id == key), [])
                    if plan
                    else [],
                    pricing_comparison=next(
                        (s.pricing_comparison for s in plan.sections if s.skill_id == key), []
                    )
                    if plan
                    else [],
                    limitations=artifact.payload.get("limitations", [])
                    if artifact
                    else ["未完成分析"],
                )
            )
        samples = await self.c.store.rows(ReviewSample)
        sentiment = artifacts.get("user_sentiment")
        observations = sentiment.payload.get("reviews", []) if sentiment else []
        summary = aggregate_reviews(observations)
        summary["classified_count"] = summary["sample_count"]
        summary["sample_count"] = len(samples)
        summary["unclassified_count"] = len(samples) - summary["classified_count"]
        for value in summary["overall"].values():
            value["ratio"] = value["count"] / len(samples) if samples else None
        return ReportDraft(
            title=plan.title if plan else "竞品分析报告",
            status="partial",
            sections=sections,
            limitations=[],
            sentiment_summary=summary,
            executive_summary=plan.executive_summary if plan else None,
            key_findings=plan.key_findings if plan else [],
            actions=plan.actions if plan else [],
            competitive_assessment=plan.competitive_assessment if plan else None,
        )

    async def writer(self, state: ResearchState) -> ResearchState:
        artifacts = await self.c.store.artifacts()
        claims = await self.c.store.claims()
        evidence = await self.c.store.evidence()
        plans = await self.c.store.rows(ResearchPlanRecord)
        names = plans[0].payload["competitor_names"] if plans else []
        request = (await self.c.store.run()).request_json
        if request is None:
            raise ValueError("run_request_missing")
        mode = request.get("mode", "standard")
        plan = None
        writer_error = None
        try:
            raw = await self.c.call(
                "writer",
                WRITER,
                {
                    "artifacts": {k: v.payload for k, v in artifacts.items()},
                    "untrusted_evidence": evidence,
                    "request": request,
                    "mode": mode,
                    "competitor_names": names,
                    "repair": state.get("review_result"),
                },
                WritingOutline,
                version="writer-" + PROMPT_VERSION,
            )
            outline = WritingOutline.model_validate(raw)
            selected = {s.skill_id for s in outline.sections}
            expected = set(artifacts)
            if selected != expected or len(outline.sections) != len(expected):
                raise ProviderError("schema_error:writer_references")
            valid = {UUID(e["id"]) for e in evidence}
            if outline.competitive_assessment is not None and assessment_issues(
                outline.competitive_assessment, mode, names, {str(ref) for ref in valid}
            ):
                raise ProviderError("schema_error:writer_assessment")
            if any(c["evidence_ids"] for c in claims) and outline.executive_summary is None:
                raise ProviderError("schema_error:writer_references")
            synthesis: list[ReportAction | ReportParagraph | PricingComparison] = [
                *outline.key_findings,
                *outline.actions,
            ]
            if outline.executive_summary:
                synthesis.append(outline.executive_summary)
            for section in outline.sections:
                pricing_names = [p.competitor_name for p in section.pricing_comparison]
                priced_products = {
                    item["competitor_name"]
                    for item in artifacts[section.skill_id].payload.get("plans", [])
                    if section.skill_id == "pricing_analysis"
                    and item.get("competitor_name") in names
                    and item.get("evidence_ids")
                }
                if (
                    (pricing_names and section.skill_id != "pricing_analysis")
                    or len(pricing_names) != len(set(pricing_names))
                    or any(name not in names for name in pricing_names)
                    or priced_products - set(pricing_names)
                ):
                    raise ProviderError("schema_error:writer_references")
            if any(
                ref not in valid
                for item in [
                    *synthesis,
                    *(p for s in outline.sections for p in s.narrative),
                    *(p for s in outline.sections for p in s.pricing_comparison),
                ]
                for ref in item.evidence_ids
            ):
                raise ProviderError("schema_error:writer_references")
            plan = WritingPlan(
                title=outline.title,
                executive_summary=outline.executive_summary,
                key_findings=outline.key_findings,
                actions=outline.actions,
                competitive_assessment=outline.competitive_assessment,
                sections=[
                    SectionPlan(
                        skill_id=s.skill_id,
                        claim_ids=[UUID(c["id"]) for c in claims if c["skill_id"] == s.skill_id],
                        narrative=s.narrative,
                        pricing_comparison=s.pricing_comparison,
                    )
                    for s in outline.sections
                ],
            )
        except ValidationError:
            plan = None
            writer_error = "schema_error:writer_references"
        except ProviderError as exc:
            # Honest structural readback; never fabricate missing prose or analysis.
            plan = None
            writer_error = str(exc)
        draft = await self.build_draft(plan)
        report_id = await self.c.store.save_report(draft, state.get("review_count", 0))
        versions = await self.c.store.rows(ReportVersion)
        version = max(v.version for v in versions)
        knowledge = getattr(self.c, "knowledge", None)
        if knowledge is not None:
            try:
                async with asyncio.timeout(5):
                    paragraphs = [draft.executive_summary] if draft.executive_summary else []
                    paragraphs.extend(draft.key_findings)
                    text = [paragraph.statement for paragraph in paragraphs]
                    for action in draft.actions:
                        text.extend(
                            [
                                action.target_user,
                                action.problem,
                                action.action,
                                action.expected_impact,
                                action.success_metric,
                                action.tradeoff,
                            ]
                        )
                    for report_section in draft.sections:
                        text.extend(paragraph.statement for paragraph in report_section.narrative)
                        text.extend(claim.statement for claim in report_section.claims)
                    await knowledge.ingest(
                        self.c.store.context.tenant_id,
                        "\n\n".join(text),
                        source_kind="report",
                        source_ref={
                            "run_id": str(self.c.store.run_id),
                            "report_id": str(report_id),
                            "version": version,
                            "title": draft.title,
                        },
                    )
            except Exception as exc:
                logger.warning("knowledge_report_ingest_failed error=%s", type(exc).__name__)
        return {
            "report_draft_id": str(report_id),
            "writer_error": writer_error,
            "report_version": version,
        }

    async def reviewer(self, state: ResearchState) -> ResearchState:
        artifacts = await self.c.store.artifacts()
        evidence = await self.c.store.evidence()
        request = (await self.c.store.run()).request_json
        if request is None:
            raise ValueError("run_request_missing")
        mode = request.get("mode", "standard")
        valid = {e["id"] for e in evidence}
        versions = await self.c.store.rows(ReportVersion)
        # Failure cleanup can append a partial report after the Writer checkpoint.
        # Resume reviews the exact draft handed off by Writer, preserving its content.
        version = state.get("report_version")
        source = next((v for v in versions if v.version == version), None)
        if version is not None and source is None:
            raise ValueError("writer_report_version_missing")
        content = (
            source if source is not None else max(versions, key=lambda v: v.version)
        ).content_json
        assessment_error = False
        try:
            draft = ReportDraft.model_validate(content)
        except ValidationError as exc:
            if any(error["loc"][0] != "competitive_assessment" for error in exc.errors()):
                raise
            # An invalid persisted matrix is a review defect, not a failed Run.
            assessment_error = True
            draft = ReportDraft.model_validate({**content, "competitive_assessment": None})
        issues = []
        plans = await self.c.store.rows(ResearchPlanRecord)
        names = plans[0].payload["competitor_names"] if plans else []
        if assessment_error:
            issues.append(
                Issue(
                    type="schema_error",
                    target="writer",
                    description="竞争力评估的维度、分数依据、权重或评分方法不符合 Schema",
                    repair_request=(
                        "统一比较矩阵与权重，披露评分方法；无证据时用 null 并明确证据不足"
                    ),
                )
            )
        else:
            issues.extend(assessment_issues(draft.competitive_assessment, mode, names, valid))
        if state.get("writer_error"):
            issues.append(
                Issue(
                    type="schema_error",
                    target="writer",
                    description="Writer 的报告章节、正文或引用不符合 Schema",
                    repair_request="保留全部技能章节，基于本次检索证据重写正文并修正引用",
                )
            )
        for key, artifact in artifacts.items():
            limits = artifact.payload.get("limitations", [])
            if "missing_evidence" in limits:
                issues.append(
                    Issue(
                        type="missing_evidence",
                        target="collector",
                        skill_id=key,
                        description="事实产物缺少证据引用",
                        repair_request="采集来源后补齐可验证的引用",
                    )
                )
            if any(
                str(i).startswith(("schema_error", "model_invalid_json", "model_output_truncated"))
                for i in limits
            ):
                issues.append(
                    Issue(
                        type="schema_error",
                        target="analyst",
                        skill_id=key,
                        description="分析输出不符合冻结的 Schema",
                        repair_request=(
                            "按该 Skill 的冻结 Schema 修复："
                            + "、".join(map(str, limits))
                            + "。删除未声明字段，引用复制完整 Evidence UUID，"
                            "不使用审查文字中的缩写。"
                        ),
                    )
                )

            def check(value: Any, skill_key: str = key) -> None:
                if isinstance(value, dict):
                    if "statement" in value and (
                        any(str(i) not in valid for i in value.get("evidence_ids", []))
                        or (
                            value.get("evidence_status") in {"supported", "partial"}
                            and not value.get("evidence_ids")
                        )
                    ):
                        issues.append(
                            Issue(
                                type="missing_evidence",
                                target="collector",
                                skill_id=skill_key,
                                description="事实引用缺失或不属于当前运行证据",
                                repair_request="采集可定位来源并在分析中替换无效引用",
                            )
                        )
                    for child in value.values():
                        check(child)
                elif isinstance(value, list):
                    for child in value:
                        check(child)

            check(artifact.payload)
        expected = {k for k, d in self.c.definitions.items() if d["kind"] != "scenario"}
        if {s.skill_id for s in draft.sections} != expected or len(draft.sections) != len(expected):
            issues.append(
                Issue(
                    type="schema_error",
                    target="writer",
                    description="报告缺少选中技能章节",
                    repair_request="补齐全部必选与增强章节",
                )
            )
        sentiment = artifacts.get("user_sentiment")
        observations = sentiment.payload.get("reviews", []) if sentiment else []
        synthesis: list[ReportAction | ReportParagraph | PricingComparison] = [
            *draft.key_findings,
            *draft.actions,
        ]
        if draft.executive_summary:
            synthesis.append(draft.executive_summary)
        elif any(
            any(claim.evidence_ids for claim in section.claims)
            or bool(section.narrative or section.pricing_comparison)
            for section in draft.sections
        ):
            issues.append(
                Issue(
                    type="schema_error",
                    target="writer",
                    description="报告缺少全篇结论",
                    repair_request="在报告开头用一段话概括竞争格局、关键差异与推荐方向",
                )
            )
        synthesis.extend(p for s in draft.sections for p in s.pricing_comparison)
        if (
            draft.executive_summary
            and all(a.status == "complete" for a in artifacts.values())
            and (
                len(draft.key_findings) != 3
                or len(draft.actions) != 3
                or len({p.statement.strip() for p in draft.key_findings}) != 3
                or len({a.action.strip() for a in draft.actions}) != 3
            )
        ):
            issues.append(
                Issue(
                    type="schema_error",
                    target="writer",
                    description="全篇结论需要三条关键发现和三项优先建议",
                    repair_request="从已有证据提炼三条独立且最影响决策的发现和三项具体优先建议，禁止重复凑数或编造事实",
                )
            )
        if any(str(ref) not in valid for item in synthesis for ref in item.evidence_ids):
            issues.append(
                Issue(
                    type="missing_evidence",
                    target="writer",
                    description="报告结论、可比成本或行动建议引用不属于当前运行证据",
                    repair_request="依据本次真实检索结果修正结论、成本口径与行动建议引用",
                )
            )
        seen_paragraphs: set[str] = set()
        for section in draft.sections:
            for paragraph in section.narrative:
                statement = "".join(paragraph.statement.split())
                if statement in seen_paragraphs:
                    issues.append(
                        Issue(
                            type="schema_error",
                            target="writer",
                            skill_id=section.skill_id,
                            description="报告正文存在重复段落，未提供新的比较或商业判断",
                            repair_request="删除同节或跨节重复正文，按本节职责补充有证据的信息增量",
                        )
                    )
                    break
                seen_paragraphs.add(statement)
            if any(
                str(ref) not in valid
                for paragraph in section.narrative
                for ref in paragraph.evidence_ids
            ):
                issues.append(
                    Issue(
                        type="missing_evidence",
                        target="writer",
                        skill_id=section.skill_id,
                        description="正文段落引用不属于当前运行证据",
                        repair_request="使用当前运行的真实来源重写该段落并修正引用",
                    )
                )
        cited = (
            {str(ref) for item in synthesis for ref in item.evidence_ids}
            | {
                str(ref)
                for section in draft.sections
                for claim in section.claims
                for ref in claim.evidence_ids
            }
            | {str(row["evidence_id"]) for row in observations}
            | {
                str(ref)
                for section in draft.sections
                for paragraph in section.narrative
                for ref in paragraph.evidence_ids
            }
        )
        if draft.competitive_assessment:
            cited.update(
                str(ref)
                for row in draft.competitive_assessment.scores.values()
                for cell in row.values()
                for ref in cell.evidence_ids
            )
        try:
            verdict = ReviewVerdict.model_validate(
                await self.c.call(
                    "reviewer",
                    REVIEWER,
                    {
                        "report": draft.model_dump(
                            mode="json", exclude={"sections": {"__all__": {"analysis"}}}
                        ),
                        "request": request,
                        "mode": mode,
                        "competitor_names": names,
                        "sentiment_reviews": observations,
                        "untrusted_evidence": [e for e in evidence if e["id"] in cited],
                        "prior_review": state.get("review_result"),
                    },
                    ReviewVerdict,
                    version="reviewer-" + PROMPT_VERSION,
                )
            )
            issues.extend(verdict.issues)
            if not verdict.passed and not verdict.issues:
                issues.append(
                    Issue(
                        type="schema_error",
                        target="writer",
                        description="Reviewer 拒绝通过但未给出可执行问题",
                        repair_request="重新组织报告并保留数据不足说明",
                    )
                )
        except ProviderError:
            issues.append(
                Issue(
                    type="schema_error",
                    target="writer",
                    description="Reviewer 调用失败或输出无效，未完成质量确认",
                    repair_request="保留报告并重新执行审查",
                )
            )
        count = state.get("review_count", 0) + 1
        # Exclude freshly allocated Claim IDs: IDs alone are not evidence of repair.
        current_digest = digest(
            {
                "artifacts": {k: a.payload for k, a in artifacts.items()},
                "title": draft.title,
                "executive_summary": draft.executive_summary.model_dump(mode="json")
                if draft.executive_summary
                else None,
                "key_findings": [p.model_dump(mode="json") for p in draft.key_findings],
                "actions": [a.model_dump(mode="json") for a in draft.actions],
                "competitive_assessment": content.get("competitive_assessment"),
                "sections": [
                    {
                        "skill": s.skill_id,
                        "narrative": [p.model_dump(mode="json") for p in s.narrative],
                        "pricing_comparison": [
                            p.model_dump(mode="json") for p in s.pricing_comparison
                        ],
                        "claims": [
                            {
                                "statement": c.statement,
                                "status": c.status,
                                "evidence_ids": sorted(map(str, c.evidence_ids)),
                            }
                            for c in s.claims
                        ],
                    }
                    for s in draft.sections
                ],
            }
        )
        previous = state.get("review_result") or {}
        changed = not previous or previous.get("before_digest") != current_digest
        passed = not issues and changed
        if not changed and previous.get("issues"):
            issues.append(
                Issue(
                    type="schema_error",
                    target="writer",
                    description="返工后报告产物未发生变化",
                    repair_request="人工检查未解决的问题",
                )
            )
        target = next(
            (t for t in ("collector", "analyst", "writer") if any(i.target == t for i in issues)),
            None,
        )
        status = (
            "passed"
            if passed
            else "repair"
            if count <= self.max_repairs and changed
            else "needs_review"
        )
        result = ReviewResult(
            passed=passed,
            issues=issues,
            next_target=cast(Literal["collector", "analyst", "writer"] | None, target),
            review_count=count,
            status=cast(Literal["passed", "repair", "needs_review"], status),
            before_digest=current_digest,
        )
        await self.c.store.review(result.model_dump(mode="json"), count)
        terminal = passed or status == "needs_review"
        final = (
            "completed"
            if passed and all(a.status == "complete" for a in artifacts.values())
            else "needs_review"
        )
        if terminal:
            draft.status = "complete" if final == "completed" else "needs_review"
            await self.c.store.save_report(draft, count)
        return {
            "review_result": result.model_dump(mode="json"),
            "review_count": count,
            "status": final if terminal else "running",
            "repair_changed": bool(previous) and changed,
        }
