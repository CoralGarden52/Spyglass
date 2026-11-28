from uuid import uuid4

import pytest

from app.agent.runtime.contracts import ReportDraft, ReportSection
from app.domain.report_document import ReportDocument
from app.domain.report_presentation import (
    build_comparisons,
    number_document_citations,
    reference_ids,
)


def test_comparison_preserves_attribution_and_numbers_repeated_sources_once() -> None:
    first, second, third = uuid4(), uuid4(), uuid4()
    facts = [
        {
            "competitor_name": "Beta",
            "comparison_key": "目标用户",
            "statement": "Beta teams",
            "evidence_ids": [str(second)],
        },
        {
            "competitor_name": "Alpha",
            "comparison_key": "目标用户",
            "statement": "Alpha individuals",
            "evidence_ids": [str(first)],
        },
        {
            "competitor_name": "Alpha",
            "comparison_key": "协作",
            "statement": "Alpha shared work",
            "evidence_ids": [str(first), str(third)],
        },
        # Historical unattributed prose must not be guessed into a product column.
        {"statement": "Unattributed legacy finding", "evidence_ids": [str(third)]},
    ]
    report = ReportDraft(
        title="Fixture",
        status="partial",
        limitations=[],
        sentiment_summary={},
        sections=[
            ReportSection(
                skill_id="product_capability",
                heading="Products",
                status="partial",
                claims=[],
                limitations=[],
                analysis={"positioning": facts},
            )
        ],
    )
    tables = build_comparisons(report, ["Alpha", "Beta"])
    assert tables[0].competitors == ["Alpha", "Beta"]
    assert tables[0].rows[0].cells[0][0].statement == "Alpha individuals"
    assert tables[0].rows[0].cells[1][0].statement == "Beta teams"
    assert len(tables[0].rows) == 1
    assert tables[0].rows[0].dimension == "产品定位"
    assert tables[0].rows[0].cells[0][1].statement == "Alpha shared work"
    assert reference_ids(report, tables) == [first, third, second]
    assert build_comparisons(report, ["Alpha"]) == []


@pytest.mark.parametrize(
    ("group", "label"),
    [("plans", "定价与权益"), ("strengths", "优势"), ("recommendations", "行动建议")],
)
def test_summary_category_uses_one_row_without_losing_product_facts_or_sources(group, label):
    first, second = uuid4(), uuid4()
    facts = [
        {
            "competitor_name": name,
            "comparison_key": dimension,
            "statement": f"{name} {dimension}",
            "evidence_ids": [str(ref)],
            **(
                {
                    "plan_name": dimension,
                    "amount": amount,
                    "currency": "USD",
                    "billing_unit": "user/month",
                }
                if group == "plans"
                else {}
            ),
        }
        for name, ref in [("Alpha", first), ("Beta", second)]
        for dimension, amount in [("Starter", 10), ("Enterprise", 40)]
    ]
    report = ReportDraft(
        title="Fixture",
        status="partial",
        limitations=[],
        sentiment_summary={},
        sections=[
            ReportSection(
                skill_id="fixture",
                heading="Summary",
                status="partial",
                claims=[],
                limitations=[],
                analysis={group: facts},
            )
        ],
    )
    tables = build_comparisons(report, ["Alpha", "Beta"])
    assert len(tables[0].rows) == 1
    row = tables[0].rows[0]
    assert row.dimension == label
    for cell, name, ref in zip(row.cells, ["Alpha", "Beta"], [first, second], strict=True):
        assert [entry.original_statement for entry in cell] == [
            f"{name} Starter",
            f"{name} Enterprise",
        ]
        assert all(entry.evidence_ids == [ref] for entry in cell)
        if group == "plans":
            assert "USD 10 / user/month" in cell[0].statement
            assert "USD 40 / user/month" in cell[1].statement
    assert reference_ids(report, tables) == [first, second]


def test_functional_capabilities_keep_separate_dimensions_and_empty_product_cells():
    report = ReportDraft(
        title="Fixture",
        status="partial",
        limitations=[],
        sentiment_summary={},
        sections=[
            ReportSection(
                skill_id="product_capability",
                heading="Features",
                status="partial",
                claims=[],
                limitations=[],
                analysis={
                    "features": [
                        {
                            "competitor_name": "Alpha",
                            "comparison_key": dimension,
                            "statement": dimension,
                            "evidence_ids": [str(uuid4())],
                        }
                        for dimension in ["Search", "Collaboration"]
                    ]
                },
            )
        ],
    )
    table = build_comparisons(report, ["Alpha", "Beta"])[0]
    assert [row.dimension for row in table.rows] == ["Search", "Collaboration"]
    assert all(row.cells[1] == [] for row in table.rows)


def test_document_reorders_citations_without_changing_quoted_prose_or_source_ids() -> None:
    first, second = uuid4(), uuid4()
    document = ReportDocument.model_validate(
        {
            "type": "doc",
            "content": [
                {
                    "type": "paragraph",
                    "content": [
                        {"type": "text", "text": "Original user wording"},
                        *[
                            {
                                "type": "text",
                                "text": " [证据 1]",
                                "marks": [{"type": "link", "attrs": {"href": f"#evidence-{ref}"}}],
                            }
                            for ref in [second, first, second]
                        ],
                    ],
                }
            ],
        }
    )
    report = ReportDraft(
        title="Fixture", status="partial", sections=[], limitations=[], sentiment_summary={}
    )
    refs = reference_ids(report, [], document)
    assert refs == [second, first]
    result = number_document_citations(document, {ref: n for n, ref in enumerate(refs, 1)})
    children = result.content[0].content
    assert [node.text for node in children] == ["Original user wording", " [1]", " [2]", " [1]"]
    assert children[-1].marks[0].attrs["href"] == f"#evidence-{second}"
    assert document.content[0].content[1].text == " [证据 1]"


def test_citation_free_human_edit_preserves_original_research_references() -> None:
    ref = uuid4()
    report = ReportDraft(
        title="Fixture",
        status="partial",
        sections=[
            ReportSection(
                skill_id="product_capability",
                heading="Product",
                status="partial",
                limitations=[],
                claims=[
                    {
                        "id": str(uuid4()),
                        "statement": "Source-backed decision",
                        "status": "supported",
                        "evidence_ids": [str(ref)],
                    }
                ],
                analysis={},
            )
        ],
        limitations=[],
        sentiment_summary={},
    )
    document = ReportDocument.model_validate(
        {
            "type": "doc",
            "content": [
                {"type": "paragraph", "content": [{"type": "text", "text": "Human decision"}]}
            ],
        }
    )
    assert reference_ids(report, [], document) == [ref]
