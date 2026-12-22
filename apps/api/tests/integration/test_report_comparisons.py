import re
from io import BytesIO
from uuid import uuid4

import pytest
from pypdf import PdfReader

from app.agent.runtime.executor import ResearchRunner
from app.application.auth import AuthService
from app.application.run_preparation import RunPreparation, RunRequest
from app.domain.research_brief import ResearchBrief
from app.domain.search import SearchResultMetadata
from app.infrastructure.research_store import ResearchStore
from tests.integration.test_skill_snapshots import thread
from tests.integration.test_skills import headers, register
from tests.runtime_fixtures import ControlledComparisonModel, ControlledTools


@pytest.mark.parametrize("scope_type", ["product", "domain"])
def test_comparison_api_and_pdf_share_sources_through_edit_and_reload(api_client, scope_type):
    register(api_client)
    thread_id = thread(api_client)
    token = api_client.cookies["sg_session"]
    brief = ResearchBrief(
        scope_type=scope_type,
        subject="Alpha" if scope_type == "product" else "Synthetic software tools",
        domain="Synthetic software tools",
        competitor_names=["Alpha", "Beta"],
        dimensions=["功能对比", "定价策略"],
    )

    class ScopeCheckingModel(ControlledComparisonModel):
        async def generate(self, call):
            if call.role in {"writer", "reviewer"}:
                assert call.context["research_brief"] == brief.model_dump(mode="json")
                if call.role == "writer":
                    assert call.context["competitor_names"] == ["Alpha", "Beta"]
            return await super().generate(call)

    async def exercise():
        async with api_client.app.state.resources.sessions() as db:
            context = await AuthService(db, api_client.app.state.settings).resolve(token)
            prepared = await RunPreparation(db, context, api_client.app.state.skills).prepare(
                thread_id,
                RunRequest(
                    user_message="Synthetic compare Alpha and Beta",
                    advanced_skill_ids=["strategic_recommendation"],
                    research_brief=brief,
                ),
                str(uuid4()),
            )
        result = await ResearchRunner(
            api_client.app.state.resources,
            api_client.app.state.settings,
            ScopeCheckingModel(),
            ControlledTools(),
        ).execute(context, prepared.run_id)
        assert result["status"] == "completed", result.get("review_result")
        store = ResearchStore(api_client.app.state.resources.sessions, context, prepared.run_id)
        native = SearchResultMetadata(
            title="Alpha duplicate candidate",
            url="https://alpha.example/duplicate-fixture",
            summary="Synthetic excluded search candidate",
            rerank_score=2.4,
            authority=4,
        )
        rejected_id = await store.save_source(
            {
                "url": native.url,
                "title": native.title,
                "excerpt": native.summary,
                "origin": "search_summary",
                "search_result": native.model_dump(mode="json"),
                "screening_reason": "duplicate_url",
                "source_domain": "alpha.example",
            },
            "pricing",
        )
        assert str(rejected_id) not in {row["id"] for row in await store.evidence()}
        return result["report_draft_id"], str(rejected_id)

    report_id, rejected_id = api_client.portal.call(exercise)
    path = f"/api/v1/reports/{report_id}"
    report = api_client.get(path).json()["data"]
    samples = report["content"]["sentiment_summary"]["samples"]
    assert samples
    for sample in samples:
        source = api_client.get(f"/api/v1/evidence/{sample['evidence_id']}").json()["data"]
        start, end = sample["source_span"]["start"], sample["source_span"]["end"]
        assert source["excerpt"][start:end] == sample["quote"]
        assert sample["source_url"] == source["url"]
        assert sample["published_at"] is None
    candidate = next(row for row in report["search_sources"] if row["evidence_id"] == rejected_id)
    assert candidate["domain"] == "alpha.example"
    assert candidate["rejection_reason"] == "duplicate_url"
    assert candidate["validity_status"] == "rejected"
    saved = api_client.get(f"/api/v1/evidence/{rejected_id}").json()["data"]
    assert saved["locator"]["source_domain"] == candidate["domain"]
    assert saved["locator"]["screening_reason"] == candidate["rejection_reason"]
    assert report["comparisons"][0]["competitors"] == ["Alpha", "Beta"]
    assert report["content"]["executive_summary"]["statement"].startswith("Competitive landscape")
    assert report["content"]["actions"][0]["success_metric"]
    assert len(report["content"]["key_findings"]) == 3
    assert len(report["content"]["actions"]) == 3
    listed = api_client.get("/api/v1/reports").json()["data"]
    listed_report = next(row for row in listed if row["id"] == report_id)
    assert listed_report["summary"] == report["content"]["executive_summary"]["statement"]
    assert listed_report["summary"] != report["content"]["sections"][0]["claims"][0]["statement"]
    for section in report["content"]["sections"]:
        assert section["narrative"][0]["statement"].startswith("Evidence-based narrative")
        assert section["narrative"][0]["evidence_ids"]
    comparisons = {table["skill_id"]: table for table in report["comparisons"]}
    for skill_id, label in [
        ("swot_analysis", "优势"),
    ]:
        rows = [row for row in comparisons[skill_id]["rows"] if row["dimension"] == label]
        assert len(rows) == 1
        for cell, name in zip(rows[0]["cells"], ["Alpha", "Beta"], strict=True):
            assert len(cell) == 2
            assert cell[1]["original_statement"] == f"{name} supports advanced features"
            assert all(entry["evidence_ids"] for entry in cell)
    costs = comparisons["pricing_analysis"]["rows"]
    assert len(costs) == 1 and costs[0]["dimension"] == "可比使用成本"
    for cell in costs[0]["cells"]:
        assert len(cell) == 1
        assert "免费边界" in cell[0]["statement"] and "典型使用成本" in cell[0]["statement"]
        assert "supports advanced features" not in cell[0]["statement"]
    pricing_section = next(
        s for s in report["content"]["sections"] if s["skill_id"] == "pricing_analysis"
    )
    assert len(pricing_section["analysis"]["plans"]) == 4
    assert not any(
        row["dimension"] == "行动建议" for row in comparisons["strategic_recommendation"]["rows"]
    )
    refs = report["references"]
    assert [ref["number"] for ref in refs] == list(range(1, len(refs) + 1))
    assert len({ref["evidence_id"] for ref in refs}) == len(refs)
    assert api_client.get(path).json()["data"]["references"] == refs
    pdf = api_client.post(path + "/export", json={}, headers=headers(api_client))
    assert pdf.status_code == 200
    reader = PdfReader(BytesIO(pdf.content))
    body = "\n".join(page.extract_text() for page in reader.pages)
    assert "Alpha" in body and "Beta" in body and "[1]" in body and "[2]" in body
    assert "证据 1" not in body
    for label in ["全篇结论", "关键发现", "可比使用成本", "优势", "优先建议", "完整套餐明细"]:
        assert body.count(label) == 1
    assert body.index("Competitive landscape summary") < body.index("Evidence-based narrative")
    assert body.index("关键发现") < body.index("优先建议") < body.index("产品能力分析")
    assert "Weekly active seats" in body
    assert "Alpha supports advanced features" in body
    assert "Beta supports advanced features" in body
    assert "Evidence-based narrative for product_capability" in body
    assert "Evidence-based narrative for pricing_analysis" in body
    assert "用户评价原文" in body
    assert all(sample["quote"] in body for sample in samples)
    appendix = body.split("参考来源", 1)[1]
    sources = [
        api_client.get(f"/api/v1/evidence/{ref['evidence_id']}").json()["data"] for ref in refs
    ]
    for source in sources:
        assert source["url"] in appendix
        assert source["excerpt"] not in appendix
        assert source["title"] not in appendix
    links = [
        annotation.get_object().get("/A", {}).get("/URI")
        for page in reader.pages
        for annotation in page.get("/Annots", [])
    ]
    # A citation in the comparison body and the final URL both open the source.
    assert links.count(refs[0]["url"]) >= 2
    # Editing keeps evidence associations while exporting clickable, renumbered citations.
    response = api_client.patch(
        path + "/document",
        json={
            "expected_version": report["current_version"],
            "title": "Edited comparison",
            "document": {
                "type": "doc",
                "content": [
                    {
                        "type": "paragraph",
                        "content": [
                            {"type": "text", "text": "Human decision"},
                            {
                                "type": "text",
                                "text": " [99]",
                                "marks": [
                                    {
                                        "type": "link",
                                        "attrs": {"href": f"#evidence-{refs[0]['evidence_id']}"},
                                    }
                                ],
                            },
                        ],
                    },
                    {
                        "type": "heading",
                        "attrs": {"level": 2},
                        "content": [{"type": "text", "text": "参考来源"}],
                    },
                    *[
                        {
                            "type": "paragraph",
                            "content": [
                                {
                                    "type": "text",
                                    "text": f" [{ref['number']}]",
                                    "marks": [
                                        {
                                            "type": "link",
                                            "attrs": {"href": f"#evidence-{ref['evidence_id']}"},
                                        }
                                    ],
                                },
                                {"type": "text", "text": f" {ref['title']} "},
                                {
                                    "type": "text",
                                    "text": ref["url"],
                                    "marks": [{"type": "link", "attrs": {"href": ref["url"]}}],
                                },
                            ],
                        }
                        for ref in refs
                    ],
                ],
            },
        },
        headers=headers(api_client),
    )
    assert response.status_code == 200
    assert response.json()["data"]["references"] == refs
    assert api_client.get(path + "?version=1").json()["data"]["references"] == refs
    edited_pdf = api_client.post(path + "/export", json={}, headers=headers(api_client))
    assert edited_pdf.status_code == 200
    edited_reader = PdfReader(BytesIO(edited_pdf.content))
    edited_body = "\n".join(page.extract_text() for page in edited_reader.pages)
    assert "Human decision" in edited_body and "[99]" not in edited_body
    assert sources[0]["excerpt"] not in edited_body
    assert edited_body.count("参考来源") == 1
    assert sorted(re.findall(r"https?://\S+", edited_body)) == sorted(ref["url"] for ref in refs)
    edited_links = [
        annotation.get_object().get("/A", {}).get("/URI")
        for page in edited_reader.pages
        for annotation in page.get("/Annots", [])
    ]
    assert edited_links.count(refs[0]["url"]) >= 2
