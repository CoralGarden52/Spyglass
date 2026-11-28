from datetime import UTC, datetime
from io import BytesIO
from uuid import uuid4

import pytest
from pypdf import PdfReader
from reportlab.graphics.shapes import Drawing, Polygon
from reportlab.lib.styles import ParagraphStyle

from app.agent.runtime.contracts import CompetitiveAssessment, ReportDraft, ReportSection
from app.domain.report_document import ReportDocument
from app.domain.report_schemas import ReportRead
from app.infrastructure.report_charts_pdf import report_chart_flowables
from app.infrastructure.report_pdf import render_report_pdf


def chart_report():
    ref = uuid4()
    dimensions = ["产品能力", "易用性", "服务"]
    draft = ReportDraft(
        title="CONTROLLED SYNTHETIC REPORT alice@example.com",
        status="partial",
        sections=[],
        limitations=[],
        sentiment_summary={
            "sample_count": 5,
            "overall": {
                "positive": {"count": 2},
                "negative": {"count": 1},
                "neutral": {"count": 1},
                "mixed": {"count": 1},
            },
        },
        competitive_assessment=CompetitiveAssessment(
            dimensions=dimensions,
            weights=dict(zip(dimensions, [0.5, 0.3, 0.2], strict=True)),
            methodology="Controlled fixture scores",
            scores={
                dimension: {
                    "Alpha": {"score": 4.0, "evidence_ids": [ref], "explanation": "fixture"},
                    "Beta": {"score": 2.0, "evidence_ids": [ref], "explanation": "fixture"},
                }
                for dimension in dimensions
            },
        ),
    )
    draft.sections = [
        ReportSection(
            skill_id="pricing_analysis",
            heading="定价",
            status="partial",
            claims=[],
            limitations=[],
            pricing_comparison=[
                {
                    "competitor_name": name,
                    "paid_entry": "未披露" if name == "Beta" else "USD 20",
                    "free_boundary": "未披露",
                    "typical_cost": "未披露",
                    "key_limits": "未披露",
                    "evidence_ids": [ref],
                }
                for name in ["Alpha", "Beta"]
            ],
            analysis={
                "plans": [
                    {
                        "competitor_name": "Alpha",
                        "plan_name": "Team",
                        "amount": "20.00",
                        "currency": "USD",
                        "billing_unit": "user/month",
                        "observed_at": "2026-11-29",
                        "statement": "Bearer fixture-secret",
                        "evidence_ids": [str(ref)],
                    }
                ]
            },
        )
    ]
    return ReportRead(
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
    )


def test_pdf_renders_real_vector_charts_and_redacts_without_mutating_report(tmp_path):
    report = chart_report()
    original = report.model_dump()
    pdf = render_report_pdf(report, [])
    reader = PdfReader(BytesIO(pdf))
    text = "".join(page.extract_text() for page in reader.pages)
    assert "alice@example.com" not in text + reader.metadata.title
    assert "fixture-secret" not in text
    for title in ["竞品能力雷达图", "定价对比", "用户评价分布", "竞品定位散点图"]:
        assert title in text
    assert "Alpha" in text and "Beta" in text and "未披露" in text
    # Verify actual PDF drawing operators, not just chart headings.
    operators = {
        operator for page in reader.pages for _, operator in page.get_contents().operations
    }
    assert b"c" in operators and b"re" in operators
    assert report.model_dump() == original
    (tmp_path / "charts.pdf").write_bytes(pdf)


def test_pdf_rich_text_redacts_across_marks_and_keeps_original_nodes():
    report = chart_report()
    report.document = ReportDocument.model_validate(
        {
            "type": "doc",
            "content": [
                {
                    "type": "paragraph",
                    "content": [
                        {"type": "text", "text": "Contact alice@"},
                        {"type": "text", "text": "example.com", "marks": [{"type": "bold"}]},
                        {"type": "text", "text": " +86 138 "},
                        {"type": "text", "text": "0013 8000", "marks": [{"type": "italic"}]},
                    ],
                },
            ],
        }
    )
    original = report.document.model_dump()
    reader = PdfReader(BytesIO(render_report_pdf(report, [])))
    text = "".join(page.extract_text() for page in reader.pages)
    assert "alice" not in text and "example.com" not in text and "0013" not in text
    assert "[email]" in text and "[phone]" in text
    assert report.document.model_dump() == original


def test_empty_pdf_charts_have_no_drawing_marks():
    draft = chart_report().content
    draft.competitive_assessment = None
    draft.sections = []
    draft.sentiment_summary = {}
    flowables = report_chart_flowables(draft, ParagraphStyle("test"))
    assert not any(isinstance(part, Drawing) for part in flowables)
    assert sum("暂无足够数据" in part.getPlainText() for part in flowables) == 4


def test_partial_radar_never_closes_missing_scores_with_zero():
    draft = chart_report().content
    draft.competitive_assessment.scores["服务"]["Alpha"].score = None
    drawings = [
        part
        for part in report_chart_flowables(draft, ParagraphStyle("test"))
        if isinstance(part, Drawing)
    ]
    assert sum(isinstance(shape, Polygon) for shape in drawings[0].contents) == 6


@pytest.mark.parametrize("overall", [{"positive": 2}, {"positive": {"count": -1}}, None])
def test_malformed_sentiment_is_a_placeholder_not_a_pdf_failure(overall):
    draft = chart_report().content
    draft.sentiment_summary = {"overall": overall, "sample_count": 5}
    report_chart_flowables(draft, ParagraphStyle("test"))
