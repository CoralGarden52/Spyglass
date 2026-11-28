from copy import deepcopy

import pytest
from pydantic import ValidationError

from app.domain.report_document import ReportDocument


def document(node):
    return {"type": "doc", "content": [node]}


def test_document_roundtrips_supported_typography_and_preserves_whitespace():
    node = {
        "type": "paragraph",
        "attrs": {"textAlign": "center"},
        "content": [
            {
                "type": "text",
                "text": "  Existing finding  ",
                "marks": [
                    {"type": "bold"},
                    {"type": "italic"},
                    {"type": "underline"},
                    {"type": "highlight", "attrs": {"color": "#fff1a8"}},
                    {
                        "type": "textStyle",
                        "attrs": {
                            "color": "#126039",
                            "fontSize": "18px",
                            "fontFamily": "Microsoft YaHei",
                        },
                    },
                ],
            },
        ],
    }
    parsed = ReportDocument.model_validate(document(node))
    assert parsed.model_dump(exclude_none=True) == document(node)


def test_accepts_editor_link_defaults_and_escapable_titles():
    node = {
        "type": "paragraph",
        "content": [
            {
                "type": "text",
                "text": "source",
                "marks": [
                    {
                        "type": "link",
                        "attrs": {
                            "href": "https://example.com/research",
                            "target": "_blank",
                            "rel": "noopener noreferrer nofollow",
                            "class": None,
                            "title": None,
                        },
                    },
                ],
            }
        ],
    }
    parsed = ReportDocument.model_validate(document(node))
    assert parsed.content[0].content[0].marks[0].attrs["title"] is None


@pytest.mark.parametrize(
    "node",
    [
        {"type": "image", "attrs": {"src": "https://example.com/track"}},
        {"type": "paragraph", "attrs": {"textAlign": []}},
        {"type": "paragraph", "attrs": {"style": "position:fixed"}},
        {
            "type": "orderedList",
            "attrs": {"type": {}},
            "content": [{"type": "listItem", "content": [{"type": "paragraph"}]}],
        },
        {"type": "paragraph", "content": {"type": "text", "text": "malformed"}},
        {
            "type": "paragraph",
            "content": [
                {
                    "type": "text",
                    "text": "link",
                    "marks": [{"type": "link", "attrs": {"href": "javascript:alert(1)"}}],
                }
            ],
        },
        {
            "type": "paragraph",
            "content": [
                {
                    "type": "text",
                    "text": "link",
                    "marks": [{"type": "link", "attrs": {"href": "https://[invalid"}}],
                }
            ],
        },
        {
            "type": "paragraph",
            "content": [
                {
                    "type": "text",
                    "text": "color",
                    "marks": [{"type": "textStyle", "attrs": {"color": "red;display:none"}}],
                }
            ],
        },
        {
            "type": "paragraph",
            "content": [
                {
                    "type": "text",
                    "text": "font",
                    "marks": [
                        {"type": "textStyle", "attrs": {"fontFamily": "url(https://example.com)"}}
                    ],
                }
            ],
        },
        {"type": "paragraph", "content": [{"type": "doc", "content": [{"type": "paragraph"}]}]},
    ],
)
def test_rejects_unsafe_or_malformed_nodes(node):
    with pytest.raises(ValidationError):
        ReportDocument.model_validate(document(node))


def test_bounded_document_rejects_deep_large_and_irregular_tables():
    node = {"type": "paragraph"}
    for _ in range(18):
        node = {"type": "blockquote", "content": [node]}
    with pytest.raises(ValidationError):
        ReportDocument.model_validate(document(node))

    with pytest.raises(ValidationError):
        ReportDocument.model_validate(
            document({"type": "paragraph", "content": [{"type": "text", "text": "x" * 200001}]})
        )
    cell = {"type": "tableCell", "content": [{"type": "paragraph"}]}
    node = {
        "type": "table",
        "content": [
            {"type": "tableRow", "content": [cell, cell]},
            {"type": "tableRow", "content": [cell, cell]},
        ],
    }
    ReportDocument.model_validate(document(node))
    irregular = deepcopy(node)
    irregular["content"][1]["content"].pop()
    with pytest.raises(ValidationError):
        ReportDocument.model_validate(document(irregular))
    node["content"][0]["content"][0]["attrs"] = {"rowspan": 3}
    with pytest.raises(ValidationError):
        ReportDocument.model_validate(document(node))


def test_table_vertical_merge_accepts_covered_rows_and_rejects_null_dimensions():
    node = {
        "type": "table",
        "content": [
            {
                "type": "tableRow",
                "content": [
                    {
                        "type": "tableCell",
                        "attrs": {"rowspan": 2},
                        "content": [{"type": "paragraph"}],
                    }
                ],
            },
            {"type": "tableRow"},
        ],
    }
    ReportDocument.model_validate(document(node))
    node["content"][0]["content"][0]["attrs"]["rowspan"] = None
    with pytest.raises(ValidationError):
        ReportDocument.model_validate(document(node))
