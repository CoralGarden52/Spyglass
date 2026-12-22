"""Generate a paginated PDF from one persisted report version and its evidence."""

from io import BytesIO
from uuid import UUID
from xml.sax.saxutils import escape as xml_escape
from xml.sax.saxutils import quoteattr

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Flowable, LongTable, Paragraph, SimpleDocTemplate, TableStyle

from app.domain.report_document import DocumentNode, valid_link
from app.domain.report_presentation import (
    GROUPS,
    covered_statements,
    entry_text,
    item_references,
    number_document_citations,
)
from app.domain.report_schemas import EvidenceRead, ReportRead, ReportReference
from app.infrastructure.desensitize import desensitize
from app.infrastructure.report_charts_pdf import report_chart_flowables
from app.infrastructure.report_document_pdf import document_flowables

pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))


def escape(text: str) -> str:
    return xml_escape(desensitize(text))


def without_generated_references(
    document: DocumentNode, references: list[ReportReference]
) -> DocumentNode:
    """Export one compact appendix; preserve any user-written reference discussion."""
    known = {f"#evidence-{ref.evidence_id}": ref for ref in references}
    children = document.content or []

    def generated(node: DocumentNode) -> bool:
        parts = node.content or []
        if node.type != "paragraph" or len(parts) != 3:
            return False
        hrefs = [
            (mark.attrs or {}).get("href") for mark in parts[0].marks or [] if mark.type == "link"
        ]
        ref = next((known[href] for href in hrefs if href in known), None)
        return ref is not None and parts[1].text == f" {ref.title} " and parts[2].text == ref.url

    for index, node in enumerate(children):
        if (
            node.type == "heading"
            and "".join(part.text or "" for part in node.content or []) == "参考来源"
            and children[index + 1 :]
            and all(generated(part) for part in children[index + 1 :])
        ):
            return document.model_copy(update={"content": children[:index]})
    return document


def render_report_pdf(report: ReportRead, evidence: list[EvidenceRead]) -> bytes:
    output = BytesIO()
    body = ParagraphStyle(
        "Body",
        fontName="STSong-Light",
        fontSize=10,
        leading=17,
        wordWrap="CJK",
        spaceAfter=8,
        textColor=colors.HexColor("#24362e"),
    )
    title = ParagraphStyle("Title", parent=body, fontSize=22, leading=30, spaceAfter=18)
    heading = ParagraphStyle(
        "Heading",
        parent=body,
        fontSize=15,
        leading=23,
        textColor=colors.HexColor("#0c5b3d"),
        spaceBefore=16,
    )
    small = ParagraphStyle(
        "Small", parent=body, fontSize=8, leading=13, textColor=colors.HexColor("#65736d")
    )
    story: list[Flowable] = []

    def add(text: str, style: ParagraphStyle = body) -> None:
        story.append(Paragraph(escape(text).replace("\n", "<br/>"), style))

    add(report.content.title, title)
    add(
        f"Spyglass  /  版本 v{report.viewed_version}  /  {report.created_at:%Y-%m-%d %H:%M %Z}",
        small,
    )
    add(f"报告编号：{report.id}", small)
    statuses = {
        "complete": "已完成",
        "partial": "资料不足",
        "needs_review": "需复核",
        "supported": "有证据支持",
        "unsupported": "未关联来源",
        "insufficient_evidence": "证据不足",
    }
    add("报告状态：" + statuses.get(report.content.status, report.content.status), small)
    refs = {item.evidence_id: item.number for item in report.references}
    citation_urls = {
        str(item.evidence_id): desensitize(item.url)
        for item in report.references
        if item.url.startswith(("https://", "http://")) and valid_link(item.url)
    }

    def cited(ids: list[UUID]) -> str:
        labels = []
        for ref in ids:
            if ref not in refs:
                continue
            label = f"[{refs[ref]}]"
            url = citation_urls.get(str(ref))
            labels.append(
                f'<link href={quoteattr(url)} color="#187f5a"><u>{label}</u></link>'
                if url
                else label
            )
        return " ".join(labels)

    if report.document:
        add("人工编辑版本；原始研究与证据单独保留。", small)
        story.extend(
            document_flowables(
                number_document_citations(
                    without_generated_references(report.document, report.references), refs
                ),
                body,
                citation_urls=citation_urls,
            )
        )
    else:
        add("全篇结论", heading)
        add(
            report.content.executive_summary.statement
            if report.content.executive_summary
            else "全篇结论尚未生成。"
        )
        if report.content.key_findings:
            add("关键发现", heading)
            for index, finding in enumerate(report.content.key_findings, 1):
                story.append(
                    Paragraph(
                        escape(f"{index}. {finding.statement}") + " " + cited(finding.evidence_ids),
                        body,
                    )
                )
        if report.content.actions:
            add("优先建议", heading)
            for action in report.content.actions:
                add(f"{action.priority} · {action.action}")
                add(f"目标用户：{action.target_user}；解决问题：{action.problem}")
                if action.owner_role and action.time_horizon and action.validation_plan:
                    add(
                        f"建议负责：{action.owner_role}；建议阶段：{action.time_horizon}；"
                        f"验证方案：{action.validation_plan}"
                    )
                story.append(
                    Paragraph(
                        escape(
                            f"预期改善：{action.expected_impact}；观察指标：{action.success_metric}；"
                            f"投入取舍：{action.tradeoff}"
                        )
                        + " "
                        + cited(action.evidence_ids),
                        body,
                    )
                )
        scope, frame = report.content.research_scope, report.content.decision_frame
        if scope or frame:
            add("研究范围与比较口径", heading)
        if scope:
            label = "目标产品" if scope.scope_type == "product" else "研究主题"
            add(
                f"{label}：{scope.subject}；市场：{scope.market}；用户：{scope.target_user}；"
                f"视角：{scope.perspective}；资料时效：{scope.freshness}"
            )
        if frame:
            add("研究问题：" + frame.research_question)
            add("比较口径：" + frame.comparison_basis)
            relationships = {
                "focal": "目标产品",
                "direct": "直接竞品",
                "indirect": "间接竞品",
                "substitute": "替代方案",
            }
            for selection in frame.competitor_selection:
                story.append(
                    Paragraph(
                        escape(
                            f"{selection.competitor_name} · "
                            f"{relationships[selection.relationship]}：" + selection.rationale
                        )
                        + " "
                        + cited(selection.evidence_ids),
                        body,
                    )
                )
            add("场景化竞争判断", heading)
            for scenario in frame.scenario_decisions:
                add(
                    f"{scenario.scenario} · {scenario.target_user} · 优先考虑："
                    + "、".join(scenario.preferred_products)
                )
                story.append(
                    Paragraph(
                        escape(scenario.rationale + "；取舍：" + scenario.tradeoff)
                        + " "
                        + cited(scenario.evidence_ids),
                        body,
                    )
                )
    for section in [] if report.document else report.content.sections:
        add(section.heading, heading)
        add("章节状态：" + statuses.get(section.status, section.status), small)
        comparison = next(
            (table for table in report.comparisons if table.skill_id == section.skill_id), None
        )
        covered = covered_statements(comparison, section, bool(report.content.actions))
        for paragraph in section.narrative:
            if paragraph.heading:
                story.append(Paragraph(f"<b>{escape(paragraph.heading)}</b>", body))
            story.append(
                Paragraph(
                    escape(paragraph.statement).replace("\n", "<br/>")
                    + " "
                    + cited(paragraph.evidence_ids),
                    body,
                )
            )
            covered.add(paragraph.statement)
        if comparison:
            # Keep wide comparisons readable while retaining the report-wide reference numbers.
            for start in range(0, len(comparison.competitors), 3):
                names = comparison.competitors[start : start + 3]
                data = [[Paragraph(escape(name), body) for name in ["比较维度", *names]]]
                for row in comparison.rows:
                    cells = [Paragraph(escape(row.dimension), body)]
                    for cell in row.cells[start : start + 3]:
                        text = "<br/><br/>".join(
                            escape(entry.statement).replace("\n", "<br/>")
                            + " "
                            + cited(entry.evidence_ids)
                            for entry in cell
                        )
                        cells.append(Paragraph(text or "—", body))
                    data.append(cells)
                story.append(
                    LongTable(
                        data,
                        colWidths=[505 / (len(names) + 1)] * (len(names) + 1),
                        repeatRows=1,
                        splitInRow=1,
                        style=TableStyle(
                            [
                                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#dce6df")),
                                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#edf5ef")),
                                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                            ]
                        ),
                    )
                )
        for claim in section.claims:
            if claim.statement in covered or claim.status == "insufficient_evidence":
                continue
            add(claim.statement)
            citations = cited(claim.evidence_ids)
            if citations:
                story.append(Paragraph(citations, small))
        rendered = covered | {claim.statement for claim in section.claims}
        for group in GROUPS:
            if (group == "plans" and section.pricing_comparison) or (
                group == "recommendations" and report.content.actions
            ):
                continue
            for item in section.analysis.get(group, []):
                if item.get("evidence_status") == "insufficient_evidence":
                    continue
                if comparison and item.get("competitor_name") in comparison.competitors:
                    continue
                if item.get("statement") in rendered:
                    continue
                add(entry_text(group, item))
                citations = cited(item_references(item))
                if citations:
                    story.append(Paragraph(citations, small))
    add("数据图表", heading)
    story.extend(report_chart_flowables(report.content, body))
    detailed_plans = [
        plan
        for section in report.content.sections
        if section.pricing_comparison
        for plan in section.analysis.get("plans", [])
        if plan.get("evidence_status") != "insufficient_evidence"
    ]
    if detailed_plans:
        add("完整套餐明细", heading)
        for plan in detailed_plans:
            name = f"{plan['competitor_name']} · " if plan.get("competitor_name") else ""
            add(name + entry_text("plans", plan))
            add(
                f"采集时间：{plan['observed_at']}" if plan.get("observed_at") else "采集时间：未知",
                small,
            )
            story.append(Paragraph(cited(item_references(plan)), small))
    review_samples = report.content.sentiment_summary.get("samples", [])
    if review_samples:
        review_heading = ParagraphStyle("ReviewHeading", parent=heading, keepWithNext=True)
        review_meta = ParagraphStyle("ReviewMetadata", parent=small, keepWithNext=True)
        add("用户评价原文", review_heading)
        sentiments = {"positive": "正面", "negative": "负面", "neutral": "中性", "mixed": "混合"}
        for sample in review_samples:
            sentiment = sentiments.get(sample.get("overall_sentiment"), "未分类")
            add(
                f"{sample['competitor_name']} · {sample['source_platform']} · {sentiment}",
                review_meta,
            )
            add(sample["quote"])
            add("评论日期：" + (sample.get("published_at") or "未知"), small)
            story.append(Paragraph(cited(item_references(sample)), small))
    add("参考来源", heading)
    for item in evidence:
        url = citation_urls.get(str(item.id))
        address = escape(item.url)
        link = (
            f'<link href={quoteattr(url)} color="#187f5a"><u>{address}</u></link>'
            if url
            else address
        )
        story.append(Paragraph(f"[{refs[item.id]}] {link}", small))
    if not evidence:
        add("本版本没有关联证据。")

    def footer(canvas: Canvas, document: SimpleDocTemplate) -> None:
        canvas.saveState()
        canvas.setFont("STSong-Light", 8)
        canvas.setFillColor(colors.HexColor("#65736d"))
        canvas.drawCentredString(
            A4[0] / 2, 24, f"Spyglass · v{report.viewed_version} · {document.page}"
        )
        canvas.restoreState()

    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=45,
        leftMargin=45,
        topMargin=42,
        bottomMargin=44,
        title=desensitize(report.content.title),
        author="Spyglass",
    )
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
