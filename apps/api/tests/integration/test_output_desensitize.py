"""Output redaction over migrated, tenant-owned synthetic records."""

from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from sqlalchemy import select

from app.agent.runtime.contracts import ModelReply
from app.infrastructure.database.events import RunEvent, ToolCall
from app.infrastructure.database.knowledge import ReportVersion
from app.infrastructure.database.research import Message
from tests.integration.test_question_api import PAYLOAD, controlled_services
from tests.integration.test_skill_snapshots import thread
from tests.integration.test_skills import headers, register
from tests.integration.test_workspace_centers import seed_workspace

pytestmark = pytest.mark.integration
PRIVATE = "alice@example.com +86 138 0013 8000 Bearer fixture-secret"
PUBLIC = "[email] [phone] [redacted]"


def test_messages_sse_trace_and_pdf_redact_at_read_boundary_and_keep_originals(api_client):
    data = seed_workspace(api_client)
    run = data["runs"][0]
    run_id, thread_id = UUID(run["id"]), UUID(run["thread_id"])
    report_id = data["reports"][0]["id"]

    async def stored(write):
        async with api_client.app.state.resources.sessions() as db:
            message = await db.scalar(
                select(Message).where(Message.thread_id == thread_id).order_by(Message.sequence)
            )
            event = await db.scalar(
                select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.seq)
            )
            tool = await db.scalar(
                select(ToolCall).where(ToolCall.run_id == run_id).order_by(ToolCall.id)
            )
            version = await db.scalar(
                select(ReportVersion)
                .where(ReportVersion.run_id == run_id)
                .order_by(ReportVersion.version)
            )
            if write:
                message.content_json = {**message.content_json, "text": PRIVATE}
                event.type = "message.delta"
                event.payload_json = {**event.payload_json, "text": PRIVATE}
                tool.args_redacted_json = {"query": PRIVATE}
                version.content_json = {**version.content_json, "title": PRIVATE}
                await db.commit()
            return [
                message.content_json["text"],
                event.payload_json["text"],
                tool.args_redacted_json["query"],
                version.content_json["title"],
            ]

    assert api_client.portal.call(stored, True) == [PRIVATE] * 4
    messages = api_client.get(f"/api/v1/threads/{thread_id}/messages").json()["data"]
    assert messages[0]["content_json"]["text"] == PUBLIC
    history = api_client.get(f"/api/v1/runs/{run_id}/events/history").json()["data"]
    assert any(row["payload"].get("text") == PUBLIC for row in history)
    sse = api_client.get(f"/api/v1/runs/{run_id}/events")
    assert sse.status_code == 200 and PUBLIC in sse.text and "alice@example.com" not in sse.text
    trace = api_client.get(f"/api/v1/runs/{run_id}/trace").json()["data"]
    assert any(tool["args_redacted_json"].get("query") == PUBLIC for tool in trace["tools"])
    pdf = api_client.post(
        f"/api/v1/reports/{report_id}/export", json={}, headers=headers(api_client)
    )
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert api_client.portal.call(stored, False) == [PRIVATE] * 4


def test_question_immediate_response_replay_and_history_have_same_redacted_answer(api_client):
    register(api_client)
    thread_id = thread(api_client)
    runner = controlled_services(api_client)

    async def generate(call):
        ref = call.context["untrusted_evidence"][0]["evidence_id"]
        return ModelReply(
            data={"answer_text": PRIVATE, "evidence_ids": [ref], "limitations": []},
            model="isolated-redaction-fixture",
        )

    runner.model.generate = AsyncMock(side_effect=generate)
    path = f"/api/v1/threads/{thread_id}/questions"
    request_headers = headers(api_client)
    response = api_client.post(path, json=PAYLOAD, headers=request_headers)
    assert response.status_code == 200, response.text
    assert response.json()["answer"]["text"] == PUBLIC
    assert api_client.post(path, json=PAYLOAD, headers=request_headers).json() == response.json()
    messages = api_client.get(f"/api/v1/threads/{thread_id}/messages").json()["data"]
    assert messages[1]["content_json"]["answer"] == response.json()["answer"]

    async def original():
        async with api_client.app.state.resources.sessions() as db:
            message = await db.get(Message, UUID(response.json()["answer_message_id"]))
            return message.content_json["text"]

    assert api_client.portal.call(original) == PRIVATE
