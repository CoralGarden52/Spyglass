"""All navigation centers read real, migrated, tenant-owned research records."""

from uuid import uuid4

import pytest

from app.agent.runtime.executor import ResearchRunner
from app.application.auth import AuthService
from app.application.run_preparation import RunPreparation, RunRequest
from tests.integration.test_skill_snapshots import thread
from tests.integration.test_skills import headers, register
from tests.runtime_fixtures import ControlledModel, ControlledTools

pytestmark = pytest.mark.integration
CENTERS = ["competitors", "intelligence", "reports", "runs"]


def seed_workspace(client):
    register(client)
    thread_id = thread(client)
    token = client.cookies["sg_session"]

    async def execute():
        async with client.app.state.resources.sessions() as db:
            context = await AuthService(db, client.app.state.settings).resolve(token)
            prepared = await RunPreparation(db, context, client.app.state.skills).prepare(
                thread_id, RunRequest(user_message="Controlled workspace Alpha"), str(uuid4())
            )
        result = await ResearchRunner(
            client.app.state.resources,
            client.app.state.settings,
            ControlledModel(),
            ControlledTools(),
        ).execute(context, prepared.run_id)
        assert result["status"] == "completed"

    client.portal.call(execute)
    return {name: client.get(f"/api/v1/{name}").json()["data"] for name in CENTERS}


def test_centers_filter_page_and_enforce_ownership(api_client):
    for name in CENTERS:
        assert api_client.get(f"/api/v1/{name}").status_code == 401
    data = seed_workspace(api_client)
    assert all(data.values())
    competitor = data["competitors"][0]
    run = data["runs"][0]
    report = data["reports"][0]
    detail = api_client.get(f"/api/v1/competitors/{competitor['id']}").json()["data"]
    assert detail["name"] == "Alpha" and detail["snapshot_count"] == 1
    assert detail["report_id"] == report["id"]
    assert detail["website"] is None
    assert run["report_id"] == report["id"]
    assert run["usage_json"] is None  # The controlled model reports no token usage.
    trace = api_client.get(f"/api/v1/runs/{run['id']}/trace").json()["data"]
    assert trace["steps"] and trace["tools"] and trace["calls"]
    assert trace["skills_snapshot"]
    for name in CENTERS:
        response = api_client.get(f"/api/v1/{name}?q=does-not-match")
        assert response.status_code == 200
        assert response.json()["data"] == []
        assert response.json()["meta"]["total"] == 0
        assert api_client.get(f"/api/v1/{name}?limit=0").status_code == 422
    assert api_client.get("/api/v1/competitors?q=Alpha").json()["meta"]["total"] == 1
    assert api_client.get("/api/v1/intelligence?q=%25").json()["data"] == []
    first = api_client.get("/api/v1/intelligence?limit=1").json()
    second = api_client.get("/api/v1/intelligence?limit=1&offset=1").json()
    assert first["meta"]["total"] >= 3
    assert first["data"][0]["id"] != second["data"][0]["id"]
    prices = api_client.get("/api/v1/intelligence?category=pricing").json()["data"]
    assert prices and all(item["category"] == "pricing" for item in prices)
    assert prices[0]["published_at"] == "2026-10-19T00:00:00Z"
    assert api_client.get(f"/api/v1/intelligence?run_id={run['id']}").json()["data"]
    assert api_client.get(f"/api/v1/intelligence?project_id={uuid4()}").json()["data"] == []
    assert api_client.get("/api/v1/runs?status=failed").json()["data"] == []
    assert api_client.get("/api/v1/runs?status=completed").json()["data"]
    assert api_client.get("/api/v1/runs?status=made-up").status_code == 422

    api_client.post("/api/v1/auth/logout", headers=headers(api_client))
    register(api_client, "other-workspace@example.com")
    for name in CENTERS:
        body = api_client.get(f"/api/v1/{name}").json()
        assert body["data"] == [] and body["meta"]["total"] == 0
    for path in [
        f"competitors/{competitor['id']}",
        f"reports/{report['id']}",
        f"runs/{run['id']}/trace",
        f"evidence/{data['intelligence'][0]['id']}",
    ]:
        assert api_client.get(f"/api/v1/{path}").status_code == 404
    assert api_client.get(f"/api/v1/intelligence?run_id={run['id']}").json()["data"] == []


def test_report_edits_preserve_versions_sources_and_idempotency(api_client):
    data = seed_workspace(api_client)
    report_id = data["reports"][0]["id"]
    path = f"/api/v1/reports/{report_id}"
    original = api_client.get(path).json()["data"]
    draft = original["content"]
    payload = {
        "expected_version": original["current_version"],
        "title": "Edited controlled report",
        "sections": [
            {
                "skill_id": section["skill_id"],
                "heading": section["heading"],
                "claims": [{"id": c["id"], "statement": c["statement"]} for c in section["claims"]],
            }
            for section in draft["sections"]
        ],
    }
    payload["sections"][0]["claims"][0]["statement"] = "A manually revised finding."
    assert api_client.patch(path, json=payload).status_code == 403
    request_headers = headers(api_client)
    response = api_client.patch(path, json=payload, headers=request_headers)
    assert response.status_code == 200
    edited = response.json()["data"]
    assert edited["current_version"] == original["current_version"] + 1
    assert edited["content"]["status"] == "needs_review"
    assert edited["content"]["sections"][0]["claims"][0]["status"] == "unsupported"
    assert (
        edited["content"]["sections"][0]["claims"][0]["evidence_ids"]
        == draft["sections"][0]["claims"][0]["evidence_ids"]
    )
    assert api_client.patch(path, json=payload, headers=request_headers).json() == response.json()
    historical = api_client.get(f"{path}?version={original['current_version']}").json()["data"]
    assert historical["content"] == original["content"]
    assert historical["viewed_version"] == original["current_version"]
    assert len(historical["versions"]) == len(original["versions"]) + 1
    assert api_client.get(f"{path}?version=9999").status_code == 404
    assert api_client.patch(path, json=payload, headers=headers(api_client)).status_code == 409
    payload["title"] = "A different request"
    assert api_client.patch(path, json=payload, headers=request_headers).status_code == 409
    payload["expected_version"] = edited["current_version"]
    payload["sections"].pop()
    assert api_client.patch(path, json=payload, headers=headers(api_client)).status_code == 422
    assert api_client.get(path).json()["data"]["current_version"] == edited["current_version"]

    api_client.post("/api/v1/auth/logout", headers=headers(api_client))
    register(api_client, "other-editor@example.com")
    assert api_client.patch(path, json=payload, headers=headers(api_client)).status_code == 404
