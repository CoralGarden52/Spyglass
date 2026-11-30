from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pypdf import PdfReader

from app.agent.agents.prompts import ANALYST, PROMPT_VERSION, REVIEWER, WRITER
from app.agent.runtime.context import NodeContext
from app.agent.runtime.contracts import ModelReply, ReportDraft, ReportSection
from app.domain.report_presentation import build_comparisons, covered_statements
from app.domain.report_schemas import ReportRead, ReportReference
from app.infrastructure.report_pdf import render_report_pdf

GAPS = [
    "钉钉、腾讯文档、Microsoft Teams 的价格页检索片段仅含零散金额或升级/续费入口，"
    "缺完整套餐权益与计费周期；企业微信未检索到本轮可用价格证据。",
    "飞书、钉钉、腾讯文档、Microsoft Teams 的本轮检索片段多为营销概述，"
    "缺三项目标任务的逐项文档说明。",
    "本轮未提供可定位的用户评价样本，用户口碑不在本技能判断范围内。",
]


@pytest.mark.parametrize(
    "role,instructions", [("analyst", ANALYST), ("writer", WRITER), ("reviewer", REVIEWER)]
)
async def test_report_writing_policy_reaches_the_actual_model_call(role, instructions):
    store = SimpleNamespace(
        run_id=uuid4(),
        audit=AsyncMock(),
        events=SimpleNamespace(emit=AsyncMock()),
    )
    model = SimpleNamespace(
        generate=AsyncMock(return_value=ModelReply(data={"ok": True}, model="fixture"))
    )
    context = NodeContext(store, model, SimpleNamespace(), {})
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
    await context.call(
        role, instructions, {"artifacts": {"limitations": GAPS}}, schema, version=PROMPT_VERSION
    )
    sent = model.generate.call_args.args[0]
    assert "Keep concrete retrieval gaps in internal limitations" in sent.instructions
    assert "an em dash (—) for an unknown table value" in sent.instructions
    assert sent.context["artifacts"]["limitations"] == GAPS
    assert sent.prompt_version == PROMPT_VERSION
    assert store.audit.call_args.kwargs["status"] == "completed"


@pytest.mark.parametrize("competitors", [["Alpha"], ["Alpha", "Beta"]])
@pytest.mark.parametrize("group", ["features", "plans", "risks"])
@pytest.mark.parametrize("with_gap_reference", [False, True])
def test_reports_keep_retrieval_gaps_internal_without_removing_business_risks(
    competitors, group, with_gap_reference
):
    ref = uuid4()
    gap = "未检索到 Alpha 的套餐权益与计费周期。"
    risk = "未开放数据导出会提高迁移成本。"
    missing = {
        "competitor_name": "Alpha",
        "comparison_key": "业务适配",
        "statement": gap,
        "evidence_status": "insufficient_evidence",
        "evidence_ids": [str(ref)] if with_gap_reference else [],
    }
    section = ReportSection(
        skill_id="product_capability",
        heading="产品比较",
        status="partial",
        claims=[
            {
                "id": uuid4(),
                "statement": gap,
                "status": "insufficient_evidence",
                "evidence_ids": missing["evidence_ids"],
            },
            {"id": uuid4(), "statement": risk, "status": "supported", "evidence_ids": [ref]},
        ],
        analysis={group: [missing]},
        limitations=GAPS,
    )
    draft = ReportDraft(
        title="受控测试报告",
        status="partial",
        sections=[section],
        limitations=GAPS,
        sentiment_summary={},
        executive_summary={"statement": "按用户任务选择协作方案。", "evidence_ids": [ref]},
    )
    tables = build_comparisons(draft, competitors)
    if tables:
        entry = tables[0].rows[0].cells[0][0]
        assert entry.statement == "—"
        assert entry.evidence_ids == []
        assert entry.original_statement == gap
        assert gap in covered_statements(tables[0])
    report = ReportRead(
        id=uuid4(),
        run_id=uuid4(),
        project_id=uuid4(),
        title=draft.title,
        current_version=1,
        viewed_version=1,
        versions=[1],
        created_at=datetime.now(UTC),
        run_status="completed",
        content=draft,
        review_history=[],
        artifact_history=[],
        calls=[],
        comparisons=tables,
        references=[
            ReportReference(
                number=1, evidence_id=ref, title="产品资料", url="https://example.com/product"
            )
        ],
    )
    original = report.model_dump()
    reader = PdfReader(BytesIO(render_report_pdf(report, [])))
    text = "".join(page.extract_text() for page in reader.pages).replace("\n", "")
    assert risk in text
    assert "[1]" in text
    for notice in [*GAPS, gap]:
        assert notice not in text
    assert report.model_dump() == original
    assert report.content.sections[0].limitations == GAPS
