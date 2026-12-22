"""Native vector charts from report fields, with no SVG parser or remote assets."""

import re
from collections.abc import Sequence
from math import cos, isfinite, pi, sin
from typing import Literal

from reportlab.graphics.shapes import Circle, Drawing, Line, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Flowable, Paragraph

from app.agent.runtime.contracts import ReportDraft
from app.infrastructure.desensitize import desensitize

COLORS = ["#2563eb", "#187f5a", "#7c3aed", "#b45309", "#be185d", "#475569"]
EMPTY = "暂无足够数据生成图表"


def label(
    drawing: Drawing,
    x: float,
    y: float,
    text: str,
    anchor: Literal["start", "middle", "end"] = "start",
) -> None:
    drawing.add(
        String(x, y, desensitize(text), fontName="STSong-Light", fontSize=9, textAnchor=anchor)
    )


def bars_chart(bars: Sequence[tuple[str, float | None]], unit: str) -> Drawing:
    drawing = Drawing(505, len(bars) * 30 + 35)
    maximum = max((v for _, v in bars if v is not None), default=0)
    label(drawing, 0, drawing.height - 10, unit)
    for index, (name, value) in enumerate(bars):
        y = drawing.height - 40 - index * 30
        label(drawing, 0, y + 4, name[:24])
        if value is not None:
            rect = Rect(150, y, value / maximum * 280 if maximum else 0, 18)
            rect.fillColor = colors.HexColor(COLORS[index % 6])
            rect.strokeColor = None
            drawing.add(rect)
        label(drawing, 440, y + 4, f"{value:g}" if value is not None else "未披露")
    return drawing


def report_chart_flowables(report: ReportDraft, body: ParagraphStyle) -> list[Flowable]:
    story: list[Flowable] = []
    caption = ParagraphStyle("ChartCaption", parent=body, keepWithNext=True, spaceBefore=12)

    def add(text: str, keep_with_next: bool = False) -> None:
        from xml.sax.saxutils import escape

        story.append(Paragraph(escape(desensitize(text)), caption if keep_with_next else body))

    assessment = report.competitive_assessment
    series: dict[str, list[float | None]] = {}
    dimensions = assessment.dimensions if assessment else []
    if assessment:
        series = {
            name: [assessment.scores[d][name].score for d in dimensions]
            for name in assessment.scores[dimensions[0]]
        }
    add("竞品能力雷达图 · 模型分析评分 0–5", True)
    if len(dimensions) >= 3 and any(v is not None for row in series.values() for v in row):
        drawing = Drawing(505, 320)

        def point(index: int, score: float, radius: float = 100) -> tuple[float, float]:
            angle = pi / 2 - index * 2 * pi / len(dimensions)
            return 250 + cos(angle) * radius * score / 5, 175 + sin(angle) * radius * score / 5

        for level in range(1, 6):
            drawing.add(
                Polygon(
                    [v for i in range(len(dimensions)) for v in point(i, level)],
                    fillColor=None,
                    strokeColor=colors.HexColor("#e2e8f0"),
                )
            )
        for i, dimension in enumerate(dimensions):
            x, y = point(i, 5, 125)
            assert assessment is not None
            label(drawing, x, y, f"{dimension[:14]} {assessment.weights[dimension]:.0%}", "middle")
        for index, (name, scores) in enumerate(series.items()):
            color = colors.HexColor(COLORS[index % 6])
            if all(v is not None for v in scores):
                drawing.add(
                    Polygon(
                        [v for i, s in enumerate(scores) if s is not None for v in point(i, s)],
                        fillColor=None,
                        strokeColor=color,
                    )
                )
            for i, score in enumerate(scores):
                if score is not None:
                    x, y = point(i, score)
                    drawing.add(Circle(x, y, 3, fillColor=color, strokeColor=None))
            legend_x, legend_y = 10 + index % 3 * 165, 28 - index // 3 * 16
            drawing.add(Circle(legend_x, legend_y + 3, 3, fillColor=color))
            label(drawing, legend_x + 8, legend_y, name[:22])
        story.append(drawing)
        add("缺失评分不补零，不连接不完整系列；维度旁标注权重。")
    else:
        add(EMPTY)

    add("定价对比 · 同币种、同计费单位的最低付费金额", True)
    groups: dict[str, dict[str, float]] = {}
    names = list(
        dict.fromkeys(p.competitor_name for s in report.sections for p in s.pricing_comparison)
    )
    for section in report.sections:
        if section.skill_id != "pricing_analysis":
            continue
        for plan in section.analysis.get("plans", []):
            if not isinstance(plan, dict):
                continue
            amount, competitor = plan.get("amount"), plan.get("competitor_name")
            currency, unit = plan.get("currency"), plan.get("billing_unit")
            if isinstance(amount, str) and re.fullmatch(r"\d+(?:\.\d+)?", amount):
                amount = float(amount)
            if (
                isinstance(amount, bool)
                or not isinstance(amount, (int, float))
                or not isfinite(amount)
                or amount <= 0
                or not isinstance(competitor, str)
                or not isinstance(currency, str)
                or not re.fullmatch("[A-Z]{3}", currency)
                or not isinstance(unit, str)
                or not unit.strip()
                or not plan.get("evidence_ids")
            ):
                continue
            group = groups.setdefault(f"{currency} · {unit.strip()}", {})
            group[competitor] = min(group[competitor], amount) if competitor in group else amount
    for unit, values in groups.items():
        story.append(
            bars_chart(
                [(name, values.get(name)) for name in dict.fromkeys([*names, *values])], unit
            )
        )
    if not groups:
        add(EMPTY)
    for name in names:
        if not any(name in values for values in groups.values()):
            add(f"{name}：未披露可比数值")

    add("用户评价分布 · 无可比时间序列，使用去重评论级计数", True)
    summary = report.sentiment_summary
    overall = summary.get("overall")
    labels = {"positive": "正面", "negative": "负面", "neutral": "中性", "mixed": "混合"}
    counts: list[int] = []
    for key in labels:
        item = overall.get(key) if isinstance(overall, dict) else None
        count = item.get("count") if isinstance(item, dict) else None
        if type(count) is not int or count < 0:
            break
        counts.append(count)
    sample_count = summary.get("sample_count")
    unclassified = summary.get("unclassified_count")
    if len(counts) == len(labels) and sum(counts) > 0 and sum(counts) == sample_count:
        story.append(
            bars_chart(list(zip(labels.values(), counts, strict=True)), "条；混合评价仅计一次")
        )
    elif (
        len(counts) == len(labels)
        and sum(counts) > 0
        and type(unclassified) is int
        and unclassified > 0
        and type(sample_count) is int
        and sum(counts) + unclassified == sample_count
    ):
        chart_rows = [*zip(labels.values(), counts, strict=True), ("未分类", unclassified)]
        story.append(bars_chart(chart_rows, "条；混合评价仅计一次"))
    else:
        add(EMPTY)

    add("竞品定位散点图 · 模型分析评分 0–5", True)
    for x in range(len(dimensions)):
        for y in range(x + 1, len(dimensions)):
            points = [
                (name, row[x], row[y], i)
                for i, (name, row) in enumerate(series.items())
                if row[x] is not None and row[y] is not None
            ]
            if len(points) < 2:
                continue
            add(f"横轴：{dimensions[x]}；纵轴：{dimensions[y]}", True)
            drawing = Drawing(505, 270)
            drawing.add(Line(40, 30, 470, 30))
            drawing.add(Line(40, 30, 40, 250))
            for tick in range(6):
                label(drawing, 40 + tick * 78, 14, str(tick), "middle")
                label(drawing, 28, 28 + tick * 40, str(tick), "end")
            slot_counts: dict[tuple[float, float], int] = {}
            for _, a, b, _ in points:
                if a is not None and b is not None:
                    slot_counts[(a, b)] = slot_counts.get((a, b), 0) + 1
            slot_seen: dict[tuple[float, float], int] = {}
            for name, a, b, i in points:
                if a is None or b is None:
                    continue
                total = slot_counts.get((a, b), 1)
                slot_idx = slot_seen.get((a, b), 0)
                slot_seen[(a, b)] = slot_idx + 1
                dot_shift = (slot_idx - (total - 1) / 2) * 9 if total > 1 else 0
                px, py = 40 + a * 78 + dot_shift, 30 + b * 40
                label_y = (
                    py + 10 + (slot_idx // 2) * 12
                    if slot_idx % 2 == 0
                    else py - 14 - (slot_idx // 2) * 12
                )
                drawing.add(Circle(px, py, 4, fillColor=colors.HexColor(COLORS[i % 6])))
                label(drawing, px, label_y, name[:20], "end" if a > 3 else "start")
            story.append(drawing)
            return story
    add(EMPTY + "：缺少两个共同评分维度，已省略散点。")
    return story
