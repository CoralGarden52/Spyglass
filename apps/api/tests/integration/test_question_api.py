"""Database/API questions, using isolated provider fixtures only."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app.agent.runtime.contracts import ModelReply
from app.application.auth import AuthService
from app.application.question import QuestionService
from app.application.run_preparation import RunPreparation, RunRequest
from app.domain.question import QuestionRequest
from app.infrastructure.database.research import Message
from app.infrastructure.event_store import EventStore
from tests.integration.test_skill_snapshots import thread
from tests.integration.test_skills import headers, register

pytestmark = pytest.mark.integration
PAYLOAD = {"quoted_text": "Orbit 团队版的旧价格", "question": "现在的价格是多少"}


def controlled_services(api_client):
    runner = api_client.app.state.executor.runner
    runner.tools.execute = AsyncMock(
        return_value=[
            {
                "url": "https://fixture.example/pricing",
                "title": "Controlled price source",
                "excerpt": "Orbit 团队版按月计费 25 USD",
                "published_at": None,
            }
        ]
    )
    runner.tools.knowledge = SimpleNamespace(search=AsyncMock(return_value=[]))

    async def generate(call):
        evidence_id = call.context["untrusted_evidence"][0]["evidence_id"]
        return ModelReply(
            data={
                "answer_text": f"团队版按月计费为 25 USD。[{evidence_id}]",
                "evidence_ids": [evidence_id],
                "limitations": [],
            },
            model="question-integration-fixture",
            usage=None,
        )

    runner.model = SimpleNamespace(generate=AsyncMock(side_effect=generate))
    return runner


async def message_runs(api_client, thread_id):
    async with api_client.app.state.resources.sessions() as db:
        context = await AuthService(db, api_client.app.state.settings).resolve(
            api_client.cookies["sg_session"]
        )
        return list(
            await db.scalars(
                select(Message.run_id).where(
                    Message.tenant_id == context.tenant_id, Message.thread_id == thread_id
                )
            )
        )


def test_questions_persist_replay_and_remain_tenant_private(api_client: TestClient):
    register(api_client)
    thread_id = thread(api_client)
    runner = controlled_services(api_client)
    path, key = f"/api/v1/threads/{thread_id}/questions", str(uuid4())
    first = api_client.post(path, json=PAYLOAD, headers=headers(api_client, key))
    assert first.status_code == 200, first.text
    assert (
        api_client.post(path, json=PAYLOAD, headers=headers(api_client, key)).json() == first.json()
    )
    assert (
        api_client.post(
            path, json={**PAYLOAD, "question": "其他问题"}, headers=headers(api_client, key)
        ).status_code
        == 409
    )
    assert runner.tools.execute.await_count == runner.model.generate.await_count == 1
    second = api_client.post(path, json=PAYLOAD, headers=headers(api_client))
    assert second.status_code == 200
    messages = api_client.get(f"/api/v1/threads/{thread_id}/messages").json()["data"]
    assert [m["sequence"] for m in messages] == [1, 2, 3, 4]
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]
    assert api_client.portal.call(message_runs, api_client, thread_id) == [None] * 4
    assert [m["id"] for m in messages[:2]] == [
        first.json()["message_id"],
        first.json()["answer_message_id"],
    ]
    assert messages[1]["content_json"]["answer"] == first.json()["answer"]
    assert messages[1]["content_json"]["retrieved_evidence"][0]["url"].endswith("/pricing")
    api_client.cookies.clear()
    register(api_client, "other-question@example.com")
    assert api_client.post(path, json=PAYLOAD, headers=headers(api_client, key)).status_code == 404
    assert api_client.get(f"/api/v1/threads/{thread_id}/messages").status_code == 404


def test_same_key_concurrency_and_run_finalization_preserve_message_sequence(
    api_client: TestClient,
):
    register(api_client)
    thread_id = thread(api_client)
    runner = controlled_services(api_client)
    token = api_client.cookies["sg_session"]

    async def exercise():
        sessions = api_client.app.state.resources.sessions
        async with sessions() as db:
            context = await AuthService(db, api_client.app.state.settings).resolve(token)
            prepared = await RunPreparation(db, context, api_client.app.state.skills).prepare(
                thread_id, RunRequest(user_message="Controlled question context"), str(uuid4())
            )
        key = str(uuid4())

        async def ask(command_key):
            async with sessions() as db:
                return await QuestionService(db, context, runner.model, runner.tools).ask(
                    thread_id, QuestionRequest(**PAYLOAD), command_key
                )

        first, replay = await asyncio.gather(ask(key), ask(key))
        assert first == replay and runner.model.generate.await_count == 1
        await asyncio.gather(
            ask(str(uuid4())),
            EventStore(sessions, context, prepared.run_id).finish("completed", None, None),
        )
        return prepared.run_id

    run_id = api_client.portal.call(exercise)
    rows = api_client.get(f"/api/v1/threads/{thread_id}/messages").json()["data"]
    assert [row["sequence"] for row in rows] == list(range(1, 7))
    assert api_client.portal.call(message_runs, api_client, thread_id) == [run_id] * 6


def test_missing_search_key_fails_without_partial_rows(api_client: TestClient):
    register(api_client)
    thread_id = thread(api_client)
    api_client.app.state.settings.deepseek3_api_key = SecretStr("")
    path = f"/api/v1/threads/{thread_id}/questions"
    response = api_client.post(path, json=PAYLOAD, headers=headers(api_client))
    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "search_unconfigured"
    assert api_client.get(f"/api/v1/threads/{thread_id}/messages").json()["data"] == []


def test_failed_generation_rolls_back_and_same_key_can_retry(api_client: TestClient):
    register(api_client)
    thread_id = thread(api_client)
    runner = controlled_services(api_client)
    valid = runner.model.generate.side_effect
    runner.model.generate.side_effect = None
    runner.model.generate.return_value = ModelReply(
        data={
            "answer_text": "编造引用",
            "evidence_ids": [str(uuid4())],
            "limitations": [],
        },
        model="invalid-fixture",
    )
    key, path = str(uuid4()), f"/api/v1/threads/{thread_id}/questions"
    assert api_client.post(path, json=PAYLOAD, headers=headers(api_client, key)).status_code == 502
    assert api_client.get(f"/api/v1/threads/{thread_id}/messages").json()["data"] == []
    runner.model.generate.side_effect = valid
    response = api_client.post(path, json=PAYLOAD, headers=headers(api_client, key))
    assert response.status_code == 200
    token = api_client.cookies["sg_session"]

    async def assert_saved():
        async with api_client.app.state.resources.sessions() as db:
            context = await AuthService(db, api_client.app.state.settings).resolve(token)
            message = await db.get(Message, UUID(response.json()["answer_message_id"]))
            assert message.tenant_id == context.tenant_id
            assert message.content_json["audit"]["usage"] is None

    api_client.portal.call(assert_saved)
