"""Render the allowlisted document tree without evaluating HTML or loading remote assets."""

from collections.abc import Mapping
from typing import Any, Literal
from xml.sax.saxutils import escape, quoteattr

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.platypus import Flowable, HRFlowable, LongTable, Paragraph, Spacer, TableStyle

from app.domain.report_document import DocumentNode
from app.infrastructure.desensitize import desensitize, desensitize_parts

pdfmetrics.registerFontFamily(
    "STSong-Light",
    normal="STSong-Light",
    bold="STSong-Light",
    italic="STSong-Light",
    boldItalic="STSong-Light",
)
ALIGNMENTS: dict[str, Literal[0, 1, 2, 4]] = {
    "left": TA_LEFT,
    "center": TA_CENTER,
    "right": TA_RIGHT,
    "justify": TA_JUSTIFY,
}


def inline(node: DocumentNode, citation_urls: Mapping[str, str] | None = None) -> str:
    if node.type == "hardBreak":
        return "<br/>"
    if node.type != "text":
        children = node.content or []
        texts = desensitize_parts([child.text or "" for child in children])
        return "".join(
            inline(
                child.model_copy(update={"text": text}) if child.type == "text" else child,
                citation_urls,
            )
            for child, text in zip(children, texts, strict=True)
        )
    result = escape(desensitize(node.text or "")).replace("\n", "<br/>")
    for mark in node.marks or []:
        attrs = mark.attrs or {}
        tag = {"bold": "b", "italic": "i", "underline": "u", "strike": "strike"}.get(mark.type)
        if tag:
            result = f"<{tag}>{result}</{tag}>"
        elif mark.type == "code":
            result = f'<font backColor="#f1f4f2">{result}</font>'
        elif mark.type == "highlight":
            result = f"<font backColor={quoteattr(attrs.get('color') or '#fff1a8')}>{result}</font>"
        elif mark.type == "textStyle":
            style = []
            if attrs.get("color"):
                style.append("color=" + quoteattr(attrs["color"]))
            if attrs.get("fontSize"):
                style.append(f'size="{int(attrs["fontSize"][:-2]) * 0.75:g}"')
            if style:
                result = f"<font {' '.join(style)}>{result}</font>"
        elif mark.type == "link":
            href = desensitize(attrs["href"])
            if href.startswith("#evidence-"):
                href = (citation_urls or {}).get(href.removeprefix("#evidence-"), href)
            if not href.startswith("#"):
                result = f'<link href={quoteattr(href)} color="#187f5a"><u>{result}</u></link>'
    return result


def document_flowables(
    node: DocumentNode,
    body: ParagraphStyle,
    width: float = 505,
    depth: int = 0,
    citation_urls: Mapping[str, str] | None = None,
) -> list[Flowable]:
    attrs, children = node.attrs or {}, node.content or []
    if node.type in {"paragraph", "heading", "codeBlock"}:
        style = ParagraphStyle(f"Document-{depth}", parent=body)
        style.alignment = ALIGNMENTS.get(attrs.get("textAlign", "left"), TA_LEFT)
        if node.type == "heading":
            size = {1: 20, 2: 16, 3: 13}[attrs.get("level", 1)]
            style.fontSize, style.leading = size, size * 1.5
            style.spaceBefore, style.spaceAfter = 16, 10
            style.keepWithNext = True
        elif node.type == "codeBlock":
            style.backColor, style.borderPadding = colors.HexColor("#f1f4f2"), 8
        return [Paragraph(inline(node, citation_urls) or "<br/>", style)]
    if node.type == "horizontalRule":
        return [HRFlowable(width="100%", color=colors.HexColor("#dce6df")), Spacer(1, 12)]
    if node.type == "table":
        return [render_table(node, body, width, depth, citation_urls)]
    result: list[Flowable] = []
    if node.type in {"bulletList", "orderedList", "taskList"}:
        for index, item in enumerate(children, int(attrs.get("start", 1))):
            marker = f"{index}." if node.type == "orderedList" else "•"
            if node.type == "taskList":
                marker = "[x]" if (item.attrs or {}).get("checked") else "[ ]"
            item_content = document_flowables(item, body, width - 22, depth + 1, citation_urls)
            for part_index, part in enumerate(item_content):
                row = LongTable(
                    [[Paragraph(marker if part_index == 0 else "", body), part]],
                    colWidths=[22, width - 22],
                    splitInRow=1,
                    style=TableStyle(
                        [
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("LEFTPADDING", (0, 0), (-1, -1), 0),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                        ]
                    ),
                )
                result.append(row)
        return result
    if node.type == "blockquote":
        body = ParagraphStyle(
            f"Quote-{depth}", parent=body, leftIndent=14, textColor=colors.HexColor("#65756b")
        )
    for child in children:
        result.extend(document_flowables(child, body, width, depth + 1, citation_urls))
    return result


def render_table(
    node: DocumentNode,
    body: ParagraphStyle,
    width: float,
    depth: int,
    citation_urls: Mapping[str, str] | None = None,
) -> LongTable:
    rows = node.content or []
    occupied: set[tuple[int, int]] = set()
    cells: dict[tuple[int, int], DocumentNode] = {}
    spans: list[Any] = []
    columns = 1
    for row_index, row in enumerate(rows):
        column = 0
        for cell in row.content or []:
            while (row_index, column) in occupied:
                column += 1
            attrs = cell.attrs or {}
            colspan, rowspan = attrs.get("colspan", 1), attrs.get("rowspan", 1)
            cells[(row_index, column)] = cell
            if colspan > 1 or rowspan > 1:
                spans.append(
                    ("SPAN", (column, row_index), (column + colspan - 1, row_index + rowspan - 1))
                )
            occupied.update(
                (r, c)
                for r in range(row_index, row_index + rowspan)
                for c in range(column, column + colspan)
            )
            column += colspan
        columns = max(columns, column)
    cell_style = ParagraphStyle(f"Cell-{depth}", parent=body, fontSize=9, leading=14, spaceAfter=4)
    data: list[list[object]] = [[""] * columns for _ in rows]
    formats: list[Any] = [
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#dce6df")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]
    for (r, c), cell in cells.items():
        cell_width = width / columns * (cell.attrs or {}).get("colspan", 1) - 14
        data[r][c] = document_flowables(
            cell, cell_style, max(10, cell_width), depth + 1, citation_urls
        )
        if cell.type == "tableHeader":
            formats.append(("BACKGROUND", (c, r), (c, r), colors.HexColor("#edf5ef")))
    repeated = 1 if rows and all(c.type == "tableHeader" for c in rows[0].content or []) else 0
    return LongTable(
        data,
        colWidths=[width / columns] * columns,
        repeatRows=repeated,
        splitInRow=1,
        spaceBefore=10,
        spaceAfter=14,
        style=TableStyle(formats + spans),
    )
