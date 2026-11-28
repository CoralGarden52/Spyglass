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
