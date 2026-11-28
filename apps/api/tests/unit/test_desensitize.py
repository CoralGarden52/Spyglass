import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.application.research import ResearchService
from app.application.run_events import sse_frame
from app.application.workspace import WorkspaceService
from app.domain.run_schemas import RunEventView
from app.infrastructure.desensitize import desensitize, desensitize_data, desensitize_parts
from app.infrastructure.event_store import public_arguments


@pytest.mark.parametrize(
    "value,marker",
    [
        ("alice.team+research@example.com", "[email]"),
        ("13800138000", "[phone]"),
        ("+86 138 0013 8000", "[phone]"),
        ("0086-138-0013-8000", "[phone]"),
        ("+8613800138000", "[phone]"),
        ("008613800138000", "[phone]"),
        ("sk-fixture-secret", "[redacted]"),
        ("Bearer fixture.secret", "[redacted]"),
        ('api_key="fixture-secret"', "[redacted]"),
        ("a1" * 32, "[redacted]"),
        ("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJmaXh0dXJlIn0.Zml4dHVyZXNpZ25hdHVyZQ", "[redacted]"),
        ("AbCd9_" * 12, "[redacted]"),
        ("11010519491231002X", "[identity]"),
        ("4111 1111 1111 1111", "[bank-card]"),
    ],
)
def test_redacts_high_risk_patterns(value, marker):
    assert desensitize(f"联系信息：{value}。") == f"联系信息：{marker}。"
    assert desensitize(desensitize(value)) == marker


@pytest.mark.parametrize(
    "text",
    [
        "张三与李四认为产品能力、定价和服务值得对比。",
        "价格为 138 元/月，2026-11-29 采集，样本量 1200。",
        "版本 v1.2.3，报告编号 1234567890123，https://example.com/pricing",
        "00000000-0000-0000-0000-000000000001",
    ],
)
def test_preserves_normal_content(text):
    assert desensitize(text) == text


def test_output_copy_preserves_references_hashes_and_original_data():
    payload = {
        "text": "联系 alice@example.com",
        "evidence_ids": [str(uuid4())],
        "before_digest": "a1" * 32,
        "nested": [{"api_key": "short-secret"}],
    }
    safe = desensitize_data(payload)
    assert safe["text"] == "联系 [email]"
    assert safe["evidence_ids"] == payload["evidence_ids"]
    assert safe["before_digest"] == payload["before_digest"]
    assert safe["nested"] == [{"api_key": "[redacted]"}]
    assert payload["nested"][0]["api_key"] == "short-secret"
    assert public_arguments({"query": "alice@example.com +8613800138000"}) == {
        "query": "[email] [phone]"
    }


def test_internal_evidence_anchors_and_adjacent_chinese_names_survive():
    href = "#evidence-" + str(uuid4())
    assert desensitize_data({"href": href}) == {"href": href}
    assert desensitize("联系张三alice@example.com") == "联系张三[email]"


@pytest.mark.parametrize(
    "parts,expected",
    [
        (["alice@", "example.com"], "[email]"),
        (["+86 138 ", "0013 ", "8000"], "[phone]"),
        (["sk-", "fixture-secret"], "[redacted]"),
        (["before alice", "@example.com after"], "before [email] after"),
    ],
)
def test_rich_text_fragments_cannot_split_a_secret(parts, expected):
    safe = desensitize_parts(parts)
    assert len(safe) == len(parts)
    assert "".join(safe) == expected


def test_sse_frame_redacts_payload_without_changing_cursor_or_original():
    event = RunEventView(
        event_id=uuid4(),
        seq=7,
        run_id=uuid4(),
        thread_id=uuid4(),
        type="message.delta",
        timestamp=datetime.now(UTC),
        payload={"text": "alice@example.com", "message_id": str(uuid4())},
    )
    frame = sse_frame(event)
    data = json.loads(frame.split("data: ", 1)[1])
    assert data["seq"] == 7 and data["event_id"] == str(event.event_id)
    assert data["payload"]["text"] == "[email]"
    assert event.payload["text"] == "alice@example.com"


async def test_message_read_redacts_nested_content_without_mutating_storage():
    row = SimpleNamespace(
        id=uuid4(),
        role="user",
        sequence=1,
        created_at=datetime.now(UTC),
        content_json={"text": "alice@example.com", "question": "13800138000"},
    )
    service = ResearchService.__new__(ResearchService)
    service.thread = AsyncMock()
    service.repository = SimpleNamespace(messages=AsyncMock(return_value=[row]))
    result = await service.messages(uuid4())
    assert result.data[0].content_json == {"text": "[email]", "question": "[phone]"}
    assert row.content_json["text"] == "alice@example.com"


async def test_trace_export_redacts_nested_fields_without_mutating_repository_result():
    from app.domain.workspace_schemas import TraceResponse

    # Exercise the same output boundary used by the browser's JSON trace download.
    trace = TraceResponse.model_validate(
        {
            "data": {
                "id": uuid4(),
                "project_id": uuid4(),
                "thread_id": uuid4(),
                "project_title": "Controlled fixture",
                "mode": "standard",
                "status": "completed",
                "error_code": None,
                "requested_at": datetime.now(UTC),
                "started_at": None,
                "finished_at": None,
                "usage_json": None,
                "report_id": None,
                "tool_call_count": 0,
                "model_call_count": 0,
                "repair_count": 0,
                "steps": [],
                "tools": [],
                "calls": [],
                "artifacts": [],
                "skills_snapshot": [{"text": "Bearer fixture-secret", "api_key": "fixture"}],
            }
        }
    )
    service = WorkspaceService.__new__(WorkspaceService)
    service.repository = SimpleNamespace(trace=AsyncMock(return_value=trace))
    result = await service.trace(trace.data.id)
    assert result.data.skills_snapshot == [{"text": "[redacted]", "api_key": "[redacted]"}]
    assert trace.data.skills_snapshot[0]["api_key"] == "fixture"
