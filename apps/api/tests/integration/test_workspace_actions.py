"""Reference-page actions persist through the public, tenant-protected API."""

from io import BytesIO
from uuid import uuid4

import pytest
from pydantic import SecretStr
from pypdf import PdfReader

from app.application.auth import AuthService
from app.application.run_preparation import RunPreparation, RunRequest
from tests.integration.test_run_api import wait_terminal
from tests.integration.test_skill_snapshots import thread
from tests.integration.test_skills import headers, register
from tests.integration.test_workspace_centers import seed_workspace
from tests.runtime_fixtures import ControlledModel, ControlledTools

pytestmark = pytest.mark.integration


def test_competitor_directory_edit_follow_retry_and_tenant_isolation(api_client):
    assert api_client.get("/api/v1/workspace/summary").status_code == 401
    register(api_client)
    payload = {
        "name": "  Acme  ",
        "website": "https://acme.example/",
        "company": "Acme Inc",
        "description": "Owner supplied product description",
        "category": "Developer tools",
        "country": "Test region",
        "founded_year": 2020,
        "followed": True,
    }
    assert api_client.post("/api/v1/competitors", json=payload).status_code == 403
    key = headers(api_client)
    created = api_client.post("/api/v1/competitors", json=payload, headers=key)
    assert created.status_code == 201, created.text
    assert (
        api_client.post("/api/v1/competitors", json=payload, headers=key).json() == created.json()
    )
    item = created.json()["data"]
    assert item["name"] == "Acme" and item["completeness"] == 60
    assert item["snapshot_count"] == 0 and item["run_id"] is None
    assert item["evidence_ids"] == [] and item["sections"] == []
    assert (
        api_client.post(
            "/api/v1/competitors", json={**payload, "name": "acme"}, headers=headers(api_client)
        ).status_code
        == 409
    )
    assert (
        api_client.post(
            "/api/v1/competitors", json={**payload, "name": "Another"}, headers=key
        ).status_code
        == 409
    )
    assert (
        api_client.post(
            "/api/v1/competitors",
            json={**payload, "website": "javascript:alert(1)"},
            headers=headers(api_client),
        ).status_code
        == 422
    )
    assert api_client.get("/api/v1/competitors?followed=true").json()["meta"]["total"] == 1
    path = "/api/v1/competitors/" + item["id"]
    update = {
        **payload,
        "name": "Acme",
        "followed": False,
        "expected_updated_at": item["updated_at"],
    }
    update_headers = headers(api_client)
    changed = api_client.patch(path, json=update, headers=update_headers)
    assert changed.status_code == 200, changed.text
    assert changed.json()["data"]["followed"] is False
    assert api_client.patch(path, json=update, headers=update_headers).json() == changed.json()
    assert api_client.patch(path, json=update, headers=headers(api_client)).status_code == 409
    assert api_client.get("/api/v1/competitors?followed=true").json()["data"] == []
    stats = api_client.get("/api/v1/workspace/summary").json()
    assert stats["competitor_count"] == 1 and stats["followed_count"] == 0
    assert stats["total_tokens"] is None and stats["tool_call_count"] == 0
    api_client.post("/api/v1/auth/logout", headers=headers(api_client))
    register(api_client, "other-directory@example.com")
    assert api_client.get(path).status_code == 404
    assert api_client.patch(path, json=update, headers=headers(api_client)).status_code == 404
    assert api_client.get("/api/v1/workspace/summary").json()["competitor_count"] == 0


def test_workspace_statistics_project_filters_and_archive(api_client):
    data = seed_workspace(api_client)
    run, report = data["runs"][0], data["reports"][0]
    stats_response = api_client.get("/api/v1/workspace/summary?days=0")
    assert stats_response.status_code == 200, stats_response.text
    stats = stats_response.json()
    assert stats["project_counts"]["completed"] == 1
    assert stats["run_counts"]["completed"] == 1
    assert stats["report_counts"]["complete"] == 1
    assert stats["intelligence_count"] >= 3
    assert sum(stats["category_counts"].values()) == stats["intelligence_count"]
    assert sum(day["count"] for day in stats["collection_trend"]) == stats["intelligence_count"]
    assert stats["total_tokens"] is None and stats["known_token_runs"] == 0
    trace = api_client.get(f"/api/v1/runs/{run['id']}/trace").json()["data"]
    assert trace["tool_call_count"] == len(trace["tools"]) == stats["tool_call_count"]
    assert trace["model_call_count"] == sum(call["kind"] == "model" for call in trace["calls"])
    assert trace["artifacts"] and all(call["step_id"] for call in trace["calls"])
    assert all(
        call["input_summary_json"]["context_fields"]
        for call in trace["calls"]
        if call["kind"] == "model"
    )
    card = api_client.get("/api/v1/research?sort=updated&status=completed").json()["data"][0]
    assert card["source_count"] and card["claim_count"] and card["competitor_count"]
    assert card["report_id"] == report["id"] and card["thread_id"] == run["thread_id"]
    assert api_client.get("/api/v1/research?status=archived").json()["data"] == []
    assert api_client.get("/api/v1/research?sort=unsupported").status_code == 422
    path = f"/api/v1/research/{card['id']}"
    archived = api_client.delete(path, headers=headers(api_client))
    assert archived.status_code == 200 and archived.json()["data"]["status"] == "archived"
    assert api_client.delete(path, headers=headers(api_client)).json() == archived.json()
    assert api_client.get("/api/v1/research?status=archived").json()["meta"]["total"] == 1
    assert api_client.get(f"/api/v1/reports/{report['id']}").status_code == 200
    assert (
        api_client.post(
            "/api/v1/threads",
            json={"project_id": card["id"], "title": "New"},
            headers=headers(api_client),
        ).status_code
        == 409
    )
    assert api_client.get("/api/v1/reports?status=needs_review").json()["data"] == []
    assert api_client.get("/api/v1/reports?status=complete").json()["data"][0]["claim_count"] > 0


def test_pdf_export_uses_the_requested_immutable_version(api_client):
    data = seed_workspace(api_client)
    report_id = data["reports"][0]["id"]
    path = f"/api/v1/reports/{report_id}"
    original = api_client.get(path).json()["data"]
    payload = {
        "expected_version": original["current_version"],
        "title": "中文报告：版本验证",
        "sections": [
            {
                "skill_id": s["skill_id"],
                "heading": s["heading"],
                "claims": [
                    {"id": c["id"], "statement": "中文结论：等待来源核验。"} for c in s["claims"]
                ],
            }
            for s in original["content"]["sections"]
        ],
    }
    updated = api_client.patch(path, json=payload, headers=headers(api_client)).json()["data"]
    export = path + "/export"
    assert api_client.post(export, json={"format": "pdf"}).status_code == 403
    response = api_client.post(
        export,
        json={"format": "pdf", "version": updated["current_version"]},
        headers=headers(api_client),
    )
    assert response.status_code == 200, response.text[:100]
    assert response.content.startswith(b"%PDF-")
    assert response.headers["content-type"] == "application/pdf"
    reader = PdfReader(BytesIO(response.content))
    text = "\n".join(page.extract_text() for page in reader.pages)
    assert "中文报告" in text and "中文结论" in text
    assert "https://alpha.example/" in text
    assert "v" + str(updated["current_version"]) in text
    old = api_client.post(
        export, json={"version": original["current_version"]}, headers=headers(api_client)
    )
    old_text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(old.content)).pages)
    assert "中文结论" not in old_text and original["content"]["title"] in old_text
    assert (
        api_client.post(export, json={"version": 9999}, headers=headers(api_client)).status_code
        == 404
    )
    assert (
        api_client.post(export, json={"format": "docx"}, headers=headers(api_client)).status_code
        == 422
    )
    api_client.post("/api/v1/auth/logout", headers=headers(api_client))
    register(api_client, "pdf-other@example.com")
    assert api_client.post(export, json={}, headers=headers(api_client)).status_code == 404


def test_intelligence_update_creates_one_real_run_and_reuses_it_on_retry(api_client):
    data = seed_workspace(api_client)
    api_client.app.state.settings = api_client.app.state.settings.model_copy(
        update={
            "llm_provider": "deepseek",
            "deepseek_api_key": SecretStr("synthetic-unused-model-key"),
            "deepseek3_api_key": SecretStr("synthetic-unused-search-key"),
        }
    )
    api_client.app.state.executor.runner.model = ControlledModel()
    api_client.app.state.executor.runner.tools = ControlledTools()
    competitor_id = data["competitors"][0]["id"]
    payload = {"competitor_ids": [competitor_id]}
    path = "/api/v1/intelligence/refresh"
    assert api_client.post(path, json=payload).status_code == 403
    key = headers(api_client)
    first = api_client.post(path, json=payload, headers=key)
    assert first.status_code == 201, first.text
    run = first.json()["data"]
    assert wait_terminal(api_client, run["id"])["status"] == "completed"
    second = api_client.post(path, json=payload, headers=key)
    assert second.status_code == 201 and second.json()["data"]["id"] == run["id"]
    assert api_client.get("/api/v1/runs").json()["meta"]["total"] == 2
    assert api_client.get(f"/api/v1/intelligence?run_id={run['id']}").json()["meta"]["total"] >= 3
    assert api_client.get(f"/api/v1/intelligence?competitor_id={uuid4()}").json()["data"] == []
    assert (
        api_client.post(
            path, json={"competitor_ids": [str(uuid4())]}, headers=headers(api_client)
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            path,
            json={"competitor_ids": [competitor_id, competitor_id]},
            headers=headers(api_client),
        ).status_code
        == 422
    )


def test_unconfigured_intelligence_update_does_not_leave_a_draft_project(api_client):
    data = seed_workspace(api_client)
    api_client.app.state.settings = api_client.app.state.settings.model_copy(
        update={"deepseek_api_key": SecretStr(""), "deepseek3_api_key": SecretStr("")}
    )
    before = api_client.get("/api/v1/research").json()["meta"]["total"]
    response = api_client.post(
        "/api/v1/intelligence/refresh",
        json={"competitor_ids": [data["competitors"][0]["id"]]},
        headers=headers(api_client),
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "research_unconfigured"
    assert api_client.get("/api/v1/research").json()["meta"]["total"] == before


def test_archive_blocks_pending_runs_and_archived_projects_reject_new_runs(api_client):
    register(api_client)
    thread_id = thread(api_client)
    token = api_client.cookies["sg_session"]
    project = api_client.get("/api/v1/research").json()["data"][0]
    request = RunRequest(user_message="CONTROLLED SYNTHETIC FIXTURE: archive conflict")

    async def prepare():
        async with api_client.app.state.resources.sessions() as db:
            context = await AuthService(db, api_client.app.state.settings).resolve(token)
            return await RunPreparation(db, context, api_client.app.state.skills).prepare(
                thread_id, request, str(uuid4())
            )

    prepared = api_client.portal.call(prepare)
    path = f"/api/v1/research/{project['id']}"
    assert api_client.delete(path, headers=headers(api_client)).status_code == 409
    cancelled = api_client.post(
        f"/api/v1/runs/{prepared.run_id}/cancel", json={}, headers=headers(api_client)
    )
    assert cancelled.status_code == 200, cancelled.text
    wait_terminal(api_client, str(prepared.run_id))
    assert api_client.delete(path, headers=headers(api_client)).status_code == 200
    api_client.app.state.settings = api_client.app.state.settings.model_copy(
        update={
            "deepseek_api_key": SecretStr("synthetic-unused-model-key"),
            "deepseek3_api_key": SecretStr("synthetic-unused-search-key"),
        }
    )
    rejected = api_client.post(
        f"/api/v1/threads/{thread_id}/runs",
        json=request.model_dump(mode="json"),
        headers=headers(api_client),
    )
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["error"]["code"] == "project_archived"
