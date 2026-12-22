"""Project explicit product attribution into comparisons and one report-wide reference order."""

from collections.abc import Iterator
from typing import Any
from uuid import UUID

from app.agent.runtime.contracts import ReportDraft, ReportSection
from app.domain.report_document import DocumentNode
from app.domain.report_schemas import ComparisonEntry, ComparisonRow, ComparisonTable

GROUPS = {
    "positioning": "产品定位",
    "features": "产品能力",
    "plans": "定价与权益",
    "reviews": "用户评价",
    "strengths": "优势",
    "weaknesses": "劣势",
    "opportunities": "机会",
    "threats": "威胁",
    "participants": "市场参与者",
    "positioning_differences": "定位差异",
    "revenue_paths": "收入路径",
    "channels_and_costs": "渠道与成本",
    "risks": "风险",
    "recommendations": "行动建议",
}
SENTIMENTS = {"positive": "正面", "negative": "负面", "neutral": "中性", "mixed": "混合"}


def item_references(item: dict[str, Any]) -> list[UUID]:
    refs = item.get("evidence_ids", [])
    if item.get("evidence_id"):
        refs = [*refs, item["evidence_id"]]
    return list(dict.fromkeys(UUID(str(ref)) for ref in refs))


def entry_text(group: str, item: dict[str, Any]) -> str:
    if item.get("evidence_status") == "insufficient_evidence":
        return "—"
    if group == "reviews":
        aspects = "；".join(
            f"{a['aspect_key']}（{SENTIMENTS[a['sentiment']]}）：{a['opinion_span']}"
            for a in item.get("aspects", [])
        )
        return f"{item['source_platform']} · {SENTIMENTS[item['overall_sentiment']]}\n{aspects}"
    if group == "plans":
        price = (
            f"{item['currency']} {item['amount']} / {item['billing_unit']}"
            if item.get("amount") is not None
            else "按套餐说明"
        )
        return f"{item['plan_name']} · {price}\n{item['statement']}"
    return str(item["statement"])


def build_comparisons(content: ReportDraft, competitors: list[str]) -> list[ComparisonTable]:
    tables = []
    for section in content.sections:
        dimensions: dict[tuple[str, str], ComparisonRow] = {}
        if section.pricing_comparison:
            dimensions[("pricing", "可比使用成本")] = ComparisonRow(
                dimension="可比使用成本",
                cells=[
                    [
                        ComparisonEntry(
                            statement=(
                                f"免费边界：{item.free_boundary}\n付费门槛：{item.paid_entry}\n"
                                f"典型使用成本：{item.typical_cost}\n关键限制：{item.key_limits}"
                            ),
                            evidence_ids=item.evidence_ids,
                        )
                        for item in section.pricing_comparison
                        if item.competitor_name == name
                    ]
                    for name in competitors
                ],
            )
            for name, cell in zip(
                competitors, dimensions[("pricing", "可比使用成本")].cells, strict=True
            ):
                if not cell:
                    cell.extend(
                        ComparisonEntry(
                            statement="—",
                            original_statement=item["statement"],
                            evidence_ids=[],
                        )
                        for item in section.analysis.get("plans", [])
                        if item.get("competitor_name") == name
                        and item.get("evidence_status") == "insufficient_evidence"
                    )
        for group, label in GROUPS.items():
            if (
                len(competitors) < 2
                or (group == "plans" and section.pricing_comparison)
                or (group == "recommendations" and content.actions)
            ):
                continue
            for item in section.analysis.get(group, []):
                name = item.get("competitor_name")
                if name not in competitors:
                    continue
                dimension = (
                    item.get("comparison_key") or item.get("feature_name") or label
                    if group in {"features", "reviews"}
                    else label
                )
                key = (group, dimension)
                if key not in dimensions:
                    dimensions[key] = ComparisonRow(
                        dimension=f"{label} · {dimension}"
                        if group == "reviews" and dimension != label
                        else dimension,
                        cells=[[] for _ in competitors],
                    )
                dimensions[key].cells[competitors.index(name)].append(
                    ComparisonEntry(
                        statement=entry_text(group, item),
                        original_statement=item.get("statement"),
                        evidence_ids=[]
                        if item.get("evidence_status") == "insufficient_evidence"
                        else item_references(item),
                    )
                )
        if dimensions:
            tables.append(
                ComparisonTable(
                    skill_id=section.skill_id,
                    competitors=competitors,
                    rows=list(dimensions.values()),
                )
            )
    return tables


def covered_statements(
    table: ComparisonTable | None, section: ReportSection | None = None, has_actions: bool = False
) -> set[str]:
    covered = (
        {
            entry.original_statement
            for row in table.rows
            for cell in row.cells
            for entry in cell
            if entry.original_statement is not None
        }
        if table
        else set()
    )
    if section:
        for group in [
            *(["plans"] if section.pricing_comparison else []),
            *(["recommendations"] if has_actions else []),
        ]:
            covered.update(item["statement"] for item in section.analysis.get(group, []))
    return covered


def reference_ids(
    content: ReportDraft, tables: list[ComparisonTable], document: DocumentNode | None = None
) -> list[UUID]:
    def document_refs(node: DocumentNode) -> Iterator[UUID]:
        for mark in node.marks or []:
            href = (mark.attrs or {}).get("href", "")
            if mark.type == "link" and href.startswith("#evidence-"):
                try:
                    yield UUID(href.removeprefix("#evidence-"))
                except ValueError:
                    continue
        for child in node.content or []:
            yield from document_refs(child)

    if document is not None:
        return list(dict.fromkeys([*document_refs(document), *reference_ids(content, tables)]))
    refs: list[UUID] = []
    for finding in content.key_findings:
        refs.extend(finding.evidence_ids)
    for action in content.actions:
        refs.extend(action.evidence_ids)
    if content.decision_frame:
        refs.extend(content.decision_frame.evidence_ids)
    for section in content.sections:
        table = next((t for t in tables if t.skill_id == section.skill_id), None)
        covered = covered_statements(table, section, bool(content.actions))
        if table:
            refs.extend(
                ref
                for row in table.rows
                for cell in row.cells
                for entry in cell
                for ref in entry.evidence_ids
            )
        for paragraph in section.narrative:
            refs.extend(paragraph.evidence_ids)
            covered.add(paragraph.statement)
        for claim in section.claims:
            if claim.statement not in covered:
                refs.extend(claim.evidence_ids)
        # This is the order used by the remaining structured tables/groups in the UI.
        for group in [
            "features",
            "plans",
            "reviews",
            *[g for g in GROUPS if g not in {"features", "plans", "reviews"}],
        ]:
            if (group == "plans" and section.pricing_comparison) or (
                group == "recommendations" and content.actions
            ):
                continue
            for item in section.analysis.get(group, []):
                if table and item.get("competitor_name") in table.competitors:
                    continue
                refs.extend(item_references(item))
    for section in content.sections:
        if section.pricing_comparison:
            for item in section.analysis.get("plans", []):
                refs.extend(item_references(item))
        # Retain traceability for original findings condensed into cost overviews or actions.
        for claim in section.claims:
            refs.extend(claim.evidence_ids)
        if content.actions:
            for item in section.analysis.get("recommendations", []):
                refs.extend(item_references(item))
    if content.executive_summary:
        refs.extend(content.executive_summary.evidence_ids)
    for sample in content.sentiment_summary.get("samples", []):
        refs.extend(item_references(sample))
    return list(dict.fromkeys(refs))


def number_document_citations(node: DocumentNode, numbers: dict[UUID, int]) -> DocumentNode:
    updates: dict[str, Any] = {}
    for mark in node.marks or []:
        href = (mark.attrs or {}).get("href", "")
        if mark.type != "link" or not href.startswith("#evidence-"):
            continue
        try:
            ref = UUID(href.removeprefix("#evidence-"))
        except ValueError:
            continue
        if ref in numbers:
            updates["text"] = f" [{numbers[ref]}]"
    if node.content:
        updates["content"] = [number_document_citations(child, numbers) for child in node.content]
    return node.model_copy(update=updates)
