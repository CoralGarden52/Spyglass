from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.agent.agents.reporting import ReportingNodes
from app.agent.runtime.contracts import ReportDraft, ReportSection
from app.domain.report_presentation import reference_ids
from app.infrastructure.database.knowledge import ReportVersion
from tests.runtime_fixtures import report_synthesis


@pytest.mark.parametrize("citation", ["valid", "foreign", "empty"])
async def test_writer_persists_grounded_prose_and_preserves_all_original_claims(citation):
    keys = ["product_capability", "pricing_analysis", "user_sentiment", "swot_analysis"]
    ref, detail_ref, claim_id = uuid4(), uuid4(), uuid4()
    evidence = [
        {"id": str(ref), "excerpt": "Original finding"},
        {"id": str(detail_ref), "excerpt": "Enterprise plans include centralized access controls."},
    ]
    paragraph = {
        "statement": "集中权限管理降低团队成员变动时的访问管理成本。",
        "evidence_ids": [str(detail_ref if citation == "valid" else uuid4())]
        if citation != "empty"
        else [],
    }
    store = SimpleNamespace(
        run=AsyncMock(return_value=SimpleNamespace(request_json={"user_message": "Compare"})),
        artifacts=AsyncMock(
            return_value={key: SimpleNamespace(status="complete", payload={}) for key in keys}
        ),
        claims=AsyncMock(
            return_value=[
                {
                    "id": str(claim_id),
                    "skill_id": keys[0],
                    "statement": "Original finding",
                    "status": "supported",
                    "evidence_ids": [str(ref)],
                }
            ]
        ),
        evidence=AsyncMock(return_value=evidence),
        rows=AsyncMock(
            side_effect=lambda model: [SimpleNamespace(version=1)] if model is ReportVersion else []
        ),
        save_report=AsyncMock(return_value=uuid4()),
    )
    context = SimpleNamespace(
        store=store,
        definitions={key: {"kind": "core", "manifest": {"name": key}} for key in keys},
        call=AsyncMock(
            return_value={
                "title": "Comparison",
                "executive_summary": {"statement": "Leading decision", "evidence_ids": [str(ref)]},
                "actions": [],
                "key_findings": [],
                "sections": [
                    {"skill_id": key, "narrative": [paragraph] if key == keys[0] else []}
                    for key in keys
                ],
            }
        ),
    )
    result = await ReportingNodes(context, 2).writer({})
    draft = store.save_report.call_args.args[0]
    assert context.call.call_args.args[2]["untrusted_evidence"] == evidence
    assert draft.sections[0].claims[0].id == claim_id
    assert draft.sections[0].claims[0].statement == "Original finding"
    if citation == "valid":
        assert result["writer_error"] is None
        assert draft.sections[0].narrative[0].statement == paragraph["statement"]
        assert draft.sections[0].narrative[0].evidence_ids == [detail_ref]
        assert reference_ids(draft, []) == [detail_ref, ref]
    else:
        assert result["writer_error"] == "schema_error:writer_references"
        assert all(not section.narrative for section in draft.sections)


async def test_writer_filters_partial_invalid_citations_instead_of_dropping_paragraph():
    keys = ["product_capability", "pricing_analysis", "user_sentiment", "swot_analysis"]
    ref = uuid4()
    bad_ref = uuid4()
    evidence = [{"id": str(ref), "category": "product", "excerpt": "Alpha workflow"}]
    store = SimpleNamespace(
        run=AsyncMock(return_value=SimpleNamespace(request_json={"user_message": "Compare"})),
        artifacts=AsyncMock(
            return_value={key: SimpleNamespace(payload={}, status="complete") for key in keys}
        ),
        claims=AsyncMock(return_value=[]),
        evidence=AsyncMock(return_value=evidence),
        rows=AsyncMock(
            side_effect=lambda model: [SimpleNamespace(version=1)] if model is ReportVersion else []
        ),
        save_report=AsyncMock(return_value=uuid4()),
    )
    context = SimpleNamespace(
        store=store,
        definitions={key: {"kind": "core", "manifest": {"name": key}} for key in keys},
        call=AsyncMock(
            return_value={
                "title": "Comparison",
                "executive_summary": {"statement": "Summary", "evidence_ids": [str(ref)]},
                "actions": [],
                "key_findings": [],
                "sections": [
                    {
                        "skill_id": key,
                        "narrative": [
                            {
                                "heading": "核心差异",
                                "statement": "Alpha workflow details",
                                "evidence_ids": [str(ref), str(bad_ref)],
                            }
                        ]
                        if key == keys[0]
                        else [],
                    }
                    for key in keys
                ],
            }
        ),
    )
    result = await ReportingNodes(context, 2).writer({})
    draft = store.save_report.call_args.args[0]
    assert result["writer_error"] is None
    assert len(draft.sections[0].narrative) == 1
    assert draft.sections[0].narrative[0].heading == "核心差异"
    assert draft.sections[0].narrative[0].evidence_ids == [ref]


async def test_writer_preserves_previous_report_version_on_repair_timeout():
    from app.infrastructure.providers.chat import ProviderError

    keys = ["product_capability", "pricing_analysis", "user_sentiment", "swot_analysis"]
    ref = uuid4()
    prior_draft = ReportDraft(
        title="飞书竞品分析报告",
        status="partial",
        limitations=[],
        sentiment_summary={},
        executive_summary={"statement": "先前生成的执行摘要", "evidence_ids": [str(ref)]},
        key_findings=[{"statement": "关键发现一", "evidence_ids": [str(ref)]}],
        actions=[],
        sections=[
            ReportSection(
                skill_id=key,
                heading=key,
                status="complete",
                claims=[],
                analysis={},
                narrative=[{"statement": "先前生成的正文", "evidence_ids": [str(ref)]}]
                if key == keys[0]
                else [],
                limitations=[],
            )
            for key in keys
        ],
    )
    store = SimpleNamespace(
        run=AsyncMock(return_value=SimpleNamespace(request_json={"user_message": "Compare"})),
        artifacts=AsyncMock(
            return_value={key: SimpleNamespace(payload={}, status="complete") for key in keys}
        ),
        claims=AsyncMock(return_value=[]),
        evidence=AsyncMock(return_value=[{"id": str(ref), "category": "product"}]),
        rows=AsyncMock(
            side_effect=lambda model: (
                [SimpleNamespace(version=1, content_json=prior_draft.model_dump(mode="json"))]
                if model is ReportVersion
                else []
            )
        ),
        save_report=AsyncMock(return_value=uuid4()),
    )
    context = SimpleNamespace(
        store=store,
        definitions={key: {"kind": "core", "manifest": {"name": key}} for key in keys},
        call=AsyncMock(side_effect=ProviderError("model_timeout")),
    )
    result = await ReportingNodes(context, 2).writer({"review_count": 2})
    saved = store.save_report.call_args.args[0]
    assert result["writer_error"] == "model_timeout"
    assert saved.title == "飞书竞品分析报告"
    assert saved.executive_summary.statement == "先前生成的执行摘要"
    assert saved.key_findings[0].statement == "关键发现一"
    assert saved.sections[0].narrative[0].statement == "先前生成的正文"


async def test_reviewer_reads_narrative_sources_and_detects_a_prose_only_repair():
    ref = uuid4()
    draft = ReportDraft(
        title="Fixture",
        status="partial",
        limitations=[],
        sentiment_summary={},
        **report_synthesis(str(ref)),
        sections=[
            ReportSection(
                skill_id="product_capability",
                heading="Products",
                status="complete",
                claims=[],
                analysis={},
                limitations=[],
                narrative=[{"statement": "First decision", "evidence_ids": [ref]}],
            )
        ],
    )
    evidence = [{"id": str(ref), "excerpt": "Original source for the narrative."}]
    store = SimpleNamespace(
        run=AsyncMock(return_value=SimpleNamespace(request_json={"mode": "quick"})),
        artifacts=AsyncMock(
            return_value={"product_capability": SimpleNamespace(status="complete", payload={})}
        ),
        evidence=AsyncMock(return_value=evidence),
        rows=AsyncMock(
            return_value=[SimpleNamespace(version=1, content_json=draft.model_dump(mode="json"))],
            side_effect=lambda model: store.rows.return_value if model is ReportVersion else [],
        ),
        review=AsyncMock(),
        save_report=AsyncMock(),
    )
    context = SimpleNamespace(
        store=store,
        definitions={"product_capability": {"kind": "core"}},
        call=AsyncMock(return_value={"passed": True, "issues": []}),
    )
    nodes = ReportingNodes(context, 2)
    first = await nodes.reviewer({})
    review_input = context.call.call_args.args[2]
    assert review_input["untrusted_evidence"] == evidence
    assert review_input["report"]["sections"][0]["narrative"][0]["statement"] == "First decision"
    draft.sections[0].narrative[0].statement = "Revised decision with clearer business impact"
    store.rows.return_value = [
        SimpleNamespace(version=2, content_json=draft.model_dump(mode="json"))
    ]
    repaired = await nodes.reviewer(first)
    assert repaired["repair_changed"] is True
    assert repaired["review_result"]["passed"] is True
    draft.sections[0].narrative[0].evidence_ids = [uuid4()]
    store.rows.return_value = [
        SimpleNamespace(version=3, content_json=draft.model_dump(mode="json"))
    ]
    invalid = await nodes.reviewer({})
    assert invalid["review_result"]["next_target"] == "writer"
    assert invalid["review_result"]["passed"] is False


async def test_writer_expands_sections_in_parallel_and_tolerates_extra_notes():
    keys = ["product_capability", "pricing_analysis", "user_sentiment", "swot_analysis"]
    refs = [uuid4() for _ in range(5)]
    evidence = [
        {
            "id": str(ref),
            "category": "product",
            "origin": "web_fetch",
            "excerpt": f"Detailed webpage body for source {idx} covering workflow and pricing.",
        }
        for idx, ref in enumerate(refs)
    ]
    store = SimpleNamespace(
        run=AsyncMock(return_value=SimpleNamespace(request_json={"mode": "standard"})),
        artifacts=AsyncMock(
            return_value={key: SimpleNamespace(status="partial", payload={}) for key in keys}
        ),
        claims=AsyncMock(return_value=[]),
        evidence=AsyncMock(return_value=evidence),
        rows=AsyncMock(
            side_effect=lambda model: [SimpleNamespace(version=1)] if model is ReportVersion else []
        ),
        save_report=AsyncMock(return_value=uuid4()),
    )

    async def call(role, instructions, payload, schema, **kwargs):
        if schema.__name__ == "WritingOutline":
            return {
                "title": "深度竞品对比报告",
                "executive_summary": {
                    "statement": "市场呈现清晰分化。",
                    "evidence_ids": [str(refs[0])],
                    "extra_note": "ignored",
                },
                "key_findings": [
                    {"statement": f"发现 {i}", "evidence_ids": [str(refs[i])]} for i in range(3)
                ],
                "actions": [
                    {
                        "priority": p,
                        "target_user": "团队",
                        "problem": "成本高",
                        "action": f"动作 {p}",
                        "expected_impact": "提升效率",
                        "success_metric": "完成率",
                        "tradeoff": "延后次要模块",
                        "evidence_ids": [str(refs[0])],
                        "extra_action_note": "ignored",
                    }
                    for p in ["P0", "P1", "P2"]
                ],
                "sections": [
                    {
                        "skill_id": key,
                        "narrative": [
                            {
                                "statement": f"{key} initial brief.",
                                "evidence_ids": [str(refs[0])],
                                "extra_evidence_ids_note": "ignored",
                            }
                        ],
                    }
                    for key in keys
                ],
            }
        if schema.__name__ == "SectionNarrativeOutline":
            skill_id = payload["skill_id"]
            if skill_id == "pricing_analysis":
                from app.infrastructure.providers.chat import ProviderError

                raise ProviderError("model_timeout")
            return {
                "skill_id": skill_id,
                "narrative": [
                    {
                        "heading": f"{skill_id} 核心洞察",
                        "statement": f"基于抓取网页正文，{skill_id} 展示出明确的功能与流程差异。",
                        "evidence_ids": [str(refs[1])],
                    },
                    {
                        "heading": f"{skill_id} 商业影响",
                        "statement": (
                            f"进一步结合真实网页材料，{skill_id} 将直接影响团队迁移与付费决策。"
                        ),
                        "evidence_ids": [str(refs[2])],
                    },
                ],
            }
        return {"passed": True, "issues": []}

    context = SimpleNamespace(
        store=store,
        definitions={key: {"kind": "core", "manifest": {"name": key}} for key in keys},
        call=AsyncMock(side_effect=call),
    )
    result = await ReportingNodes(context, 2).writer({})
    draft = store.save_report.call_args.args[0]
    assert result["writer_error"] is None
    assert len(draft.sections[0].narrative) == 2
    assert draft.sections[0].narrative[0].heading == "product_capability 核心洞察"
    # pricing_analysis failed expansion gracefully and kept its initial WritingOutline paragraph.
    assert draft.sections[1].narrative[0].statement == "pricing_analysis initial brief."


async def test_relaxed_reviewer_passes_warnings_and_partial_external_coverage():
    ref = uuid4()
    draft = ReportDraft(
        title="Relaxed review report",
        status="partial",
        limitations=[],
        sentiment_summary={},
        **report_synthesis(str(ref)),
        sections=[
            ReportSection(
                skill_id="product_capability",
                heading="产品能力",
                status="partial",
                claims=[],
                analysis={},
                limitations=[],
                narrative=[
                    {"statement": "基于网页正文分析产品定位与核心流程。", "evidence_ids": [ref]}
                ],
            ),
            ReportSection(
                skill_id="user_sentiment",
                heading="用户评价",
                status="insufficient_evidence",
                claims=[],
                analysis={},
                limitations=["no_admitted_user_reviews"],
                narrative=[],
            ),
        ],
    )
    evidence = [{"id": str(ref), "excerpt": "Alpha product documentation details."}]
    store = SimpleNamespace(
        run=AsyncMock(return_value=SimpleNamespace(request_json={"mode": "quick"})),
        artifacts=AsyncMock(
            return_value={
                "product_capability": SimpleNamespace(
                    status="partial", payload={"limitations": []}
                ),
                "user_sentiment": SimpleNamespace(
                    status="insufficient_evidence",
                    payload={"limitations": ["no_admitted_user_reviews"]},
                ),
            }
        ),
        evidence=AsyncMock(return_value=evidence),
        rows=AsyncMock(
            return_value=[SimpleNamespace(version=1, content_json=draft.model_dump(mode="json"))],
            side_effect=lambda model: store.rows.return_value if model is ReportVersion else [],
        ),
        review=AsyncMock(),
        save_report=AsyncMock(),
    )
    context = SimpleNamespace(
        store=store,
        definitions={
            "product_capability": {"kind": "core"},
            "user_sentiment": {"kind": "core"},
        },
        call=AsyncMock(
            return_value={
                "passed": False,
                "issues": [
                    {
                        "type": "schema_error",
                        "severity": "warning",
                        "target": "writer",
                        "description": "可选补充主题篇幅可进一步扩展",
                        "repair_request": "无需阻塞，可按需补充",
                    }
                ],
            }
        ),
    )
    result = await ReportingNodes(context, 2).reviewer({})
    assert result["review_result"]["passed"] is True
    assert result["status"] == "completed"
    assert len(result["review_result"]["issues"]) == 1


async def test_pricing_analysis_binds_missing_competitor_and_ignores_extra_note():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from uuid import uuid4

    from app.agent.agents.analysis import AnalysisNodes
    from app.agent.runtime.context import NodeContext
    from app.agent.skills.contracts import PricingResult
    from app.infrastructure.database.knowledge import AnalysisArtifact, ResearchPlanRecord
    from tests.unit.test_collection_evidence import MemoryResearchStore

    cleaned = NodeContext._strip_model_notes(
        {
            "plans": [
                {
                    "plan_name": "Trae 企业版",
                    "extra_plan_name_note": "should be stripped",
                }
            ]
        }
    )
    assert "extra_plan_name_note" not in cleaned["plans"][0]

    store = MemoryResearchStore()
    store.run = AsyncMock(  # type: ignore[method-assign]
        return_value=SimpleNamespace(
            id=store.run_id, request_json={"user_message": "Trae", "mode": "standard"}
        )
    )
    store.artifacts = AsyncMock(return_value={})  # type: ignore[method-assign]
    saved_payloads: dict[str, dict] = {}

    async def save_artifact(skill_def, payload, _review_count):
        aid = uuid4()
        saved_payloads[skill_def["id"]] = payload
        await store.put(
            AnalysisArtifact,
            {"id": aid, "skill_id": skill_def["id"], "payload": payload},
        )
        return aid

    store.artifact = save_artifact  # type: ignore[method-assign]
    ev_id = await store.save_source(
        {
            "url": "https://trae.cn/pricing",
            "title": "Trae Pricing",
            "origin": "search_content",
            "excerpt": "Trae 企业版 149 元/席/月",
            "competitor_name": "Trae",
        },
        "pricing",
    )
    await store.put(ResearchPlanRecord, {"id": uuid4(), "payload": {"competitor_names": ["Trae"]}})

    skill = {
        "id": "pricing_analysis",
        "kind": "core",
        "version": "0.5.0",
        "instructions": "Analyze pricing",
        "requires": [],
        "config": {},
        "manifest": {
            "name": "定价策略分析",
            "applies_to": ["analyst"],
            "input_schema": "EvidenceInput",
        },
        "output_schema": PricingResult.model_json_schema(),
    }
    scenario = {
        "id": "general_analysis",
        "kind": "scenario",
        "instructions": "Scenario",
        "manifest": {
            "dimensions": ["pricing"],
            "source_priorities": ["pricing"],
            "review_aspects": ["price"],
        },
    }

    call = AsyncMock(
        return_value={
            "schema_version": 1,
            "status": "complete",
            "limitations": [],
            "plans": [
                {
                    "competitor_name": None,
                    "comparison_key": "团队版",
                    "plan_name": "Trae 企业版",
                    "statement": "Trae 企业版 149 CNY/席/月",
                    "amount": 149,
                    "currency": "cny",
                    "billing_unit": "席/月",
                    "observed_at": "2026-12-12T00:00:00Z",
                    "evidence_ids": [str(ev_id)],
                    "evidence_status": "supported",
                }
            ],
        }
    )

    async def tool(name, args, skill_id):
        if name == "evidence_search":
            return [{"id": str(ev_id), "excerpt": "Trae 企业版 149 元/席/月"}]
        return []

    ctx = SimpleNamespace(
        store=store,
        definitions={"pricing_analysis": skill, "general_analysis": scenario},
        resuming=False,
        tool=tool,
        call=call,
    )
    await AnalysisNodes(ctx).skill("pricing_analysis", {})
    saved = saved_payloads["pricing_analysis"]
    assert saved["plans"][0]["competitor_name"] == "Trae"
    assert saved["plans"][0]["currency"] == "CNY"
    validated = PricingResult.model_validate(saved)
    assert validated.plans[0].competitor_name == "Trae"
