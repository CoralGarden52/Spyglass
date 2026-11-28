from copy import deepcopy
from io import BytesIO
from uuid import UUID

import pytest
from pypdf import PdfReader
from sqlalchemy import update

from app.infrastructure.database.research import Run
from tests.integration.test_skills import headers, register
from tests.integration.test_workspace_centers import seed_workspace

pytestmark = pytest.mark.integration


def test_rich_document_versions_persist_and_export_with_ownership_guards(api_client):
    report_id = seed_workspace(api_client)["reports"][0]["id"]
    path = f"/api/v1/reports/{report_id}"
    original = api_client.get(path).json()["data"]
    assert original["document"] is None
    text = {
        "type": "text",
        "text": "Manually edited document finding",
        "marks": [
            {"type": "bold"},
            {"type": "italic"},
            {
                "type": "textStyle",
                "attrs": {"color": "#187f5a", "fontSize": "18px", "fontFamily": "Arial"},
            },
            {"type": "highlight", "attrs": {"color": "#fff1a8"}},
        ],
    }
    paragraph = {"type": "paragraph", "content": [text]}
    document = {
        "type": "doc",
        "content": [
            {
                "type": "heading",
                "attrs": {"level": 2, "anchor": "report-section-product"},
                "content": [{"type": "text", "text": "Revised research"}],
            },
            paragraph,
            {"type": "bulletList", "content": [{"type": "listItem", "content": [paragraph]}]},
            {
                "type": "taskList",
                "content": [
                    {"type": "taskItem", "attrs": {"checked": True}, "content": [paragraph]}
                ],
            },
            {
                "type": "table",
                "content": [
                    {
                        "type": "tableRow",
                        "content": [
                            {"type": "tableHeader", "content": [paragraph]},
                            {"type": "tableHeader", "content": [{"type": "paragraph"}]},
                        ],
                    },
                    {
                        "type": "tableRow",
                        "content": [
                            {"type": "tableCell", "attrs": {"colspan": 2}, "content": [paragraph]}
                        ],
                    },
                ],
            },
        ],
    }
    payload = {
        "expected_version": original["current_version"],
        "title": "Rich document report",
        "document": document,
    }
    assert api_client.patch(path + "/document", json=payload).status_code == 403
    request_headers = headers(api_client)
    response = api_client.patch(path + "/document", json=payload, headers=request_headers)
    assert response.status_code == 200, response.text
    edited = response.json()["data"]
    assert edited["document"] is not None
    assert edited["document"]["content"][1]["content"][0]["marks"] == [
        {**mark, "attrs": mark.get("attrs")} for mark in text["marks"]
    ]
    assert edited["current_version"] == original["current_version"] + 1
    assert edited["content"]["sections"] == original["content"]["sections"]
    assert edited["content"]["status"] == "needs_review"
    assert api_client.get(path).json()["data"] == edited
    assert (
        api_client.patch(path + "/document", json=payload, headers=request_headers).json()
        == response.json()
    )
    historical = api_client.get(f"{path}?version={original['current_version']}").json()["data"]
    assert historical["content"] == original["content"] and historical["document"] is None
    assert (
        api_client.patch(path + "/document", json=payload, headers=headers(api_client)).status_code
        == 409
    )
    payload["title"] = "Changed request"
    assert (
        api_client.patch(path + "/document", json=payload, headers=request_headers).status_code
        == 409
    )

    pdf = api_client.post(
        path + "/export",
        json={"format": "pdf", "version": edited["current_version"]},
        headers=headers(api_client),
    )
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF-")
    reader = PdfReader(BytesIO(pdf.content))
    exported = "\n".join(page.extract_text() for page in reader.pages)
    assert "Manually edited document finding" in exported
    assert "Revised research" in exported
    assert len(reader.pages) >= 1
    old_pdf = api_client.post(
        path + "/export", json={"version": original["current_version"]}, headers=headers(api_client)
    )
    assert "Manually edited document finding" not in "\n".join(
        page.extract_text() for page in PdfReader(BytesIO(old_pdf.content)).pages
    )

    payload["expected_version"] = edited["current_version"]
    invalid = deepcopy(payload)
    invalid["document"]["content"][1]["attrs"] = {"textAlign": {}}
    assert (
        api_client.patch(path + "/document", json=invalid, headers=headers(api_client)).status_code
        == 422
    )
    assert api_client.get(path).json()["data"]["current_version"] == edited["current_version"]

    async def active_run():
        async with api_client.app.state.resources.sessions() as db:
            await db.execute(
                update(Run).where(Run.id == UUID(original["run_id"])).values(status="running")
            )
            await db.commit()

    api_client.portal.call(active_run)
    assert (
        api_client.patch(path + "/document", json=payload, headers=headers(api_client)).status_code
        == 409
    )
    api_client.post("/api/v1/auth/logout", headers=headers(api_client))
    register(api_client, "other-document-editor@example.com")
    assert (
        api_client.patch(path + "/document", json=payload, headers=headers(api_client)).status_code
        == 404
    )
    assert api_client.get(path).status_code == 404
