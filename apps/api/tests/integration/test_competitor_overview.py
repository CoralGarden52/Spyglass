from uuid import uuid4

import pytest

from tests.integration.test_skills import headers, register
from tests.integration.test_workspace_centers import seed_workspace
from tests.overview_fixtures import OverviewModel
from tests.runtime_fixtures import ControlledTools

pytestmark = pytest.mark.integration


def providers(client):
    model, tools = OverviewModel(), ControlledTools()
    client.app.state.executor.runner.model = model
    client.app.state.executor.runner.tools = tools
    return model, tools


def test_enrichment_includes_findings_and_summary_refresh_reuses_sources(api_client):
    register(api_client)
    model, tools = providers(api_client)
    item = api_client.post(
        "/api/v1/competitors",
        json={"name": "Alpha", "company": "Human company"},
        headers=headers(api_client),
    ).json()["data"]
    path = f"/api/v1/competitors/{item['id']}"
    payload = {"expected_updated_at": item["updated_at"], "query": "Alpha company"}
    key = headers(api_client)
    response = api_client.post(path + "/enrich", json=payload, headers=key)
    assert response.status_code == 200, response.text
    enriched = response.json()["data"]
    assert enriched["company"] == "Human company"
    assert enriched["founded_year"] == 2020
    assert enriched["website"] == "https://alpha.example/"
    assert enriched["description"].startswith("Synthetic product")
    overview = enriched["overview"]
    assert overview["sources"] and overview["field_sources"]["founded_year"]
    assert overview["findings"][0]["statement"].startswith("Fresh synthesized")
    assert overview["summarized_at"] and len(model.overview_calls) == 1
    assert len(overview["findings"]) == 1
    assert model.overview_calls[0].prompt_version == "competitor-overview-profile-v5"
    assert api_client.post(path + "/enrich", json=payload, headers=key).json() == response.json()
    assert tools.search_count == 1 and len(model.overview_calls) == 1
    assert (
        api_client.post(path + "/enrich", json=payload, headers=headers(api_client)).status_code
        == 409
    )
    summary_input = {"expected_updated_at": enriched["updated_at"]}
    key = headers(api_client)
    summarized = api_client.post(path + "/summarize", json=summary_input, headers=key)
    assert summarized.status_code == 200, summarized.text
    result = summarized.json()["data"]
    assert result["overview"]["findings"][0]["statement"].startswith("Fresh synthesized")
    assert (
        result["overview"]["summarized_at"] and result["overview"]["sources"] == overview["sources"]
    )
    assert len(model.overview_calls) == 2 and tools.search_count == 1
    assert model.overview_calls[-1].prompt_version == "competitor-overview-summary-v2"
    assert (
        api_client.post(path + "/summarize", json=summary_input, headers=key).json()
        == summarized.json()
    )
    assert api_client.get(path).json()["data"]["overview"] == result["overview"]
    assert len(model.overview_calls) == 2
    assert api_client.post(path + "/enrich", json=payload).status_code == 403
    api_client.post("/api/v1/auth/logout", headers=headers(api_client))
    register(api_client, "overview-other@example.com")
    for operation in ["enrich", "summarize"]:
        assert (
            api_client.post(
                path + "/" + operation, json=payload, headers=headers(api_client)
            ).status_code
            == 404
        )
    assert len(model.overview_calls) == 2


def test_summary_reads_analyst_results_but_is_a_new_model_response(api_client):
    seeded = seed_workspace(api_client)
    item = api_client.get("/api/v1/competitors/" + seeded["competitors"][0]["id"]).json()["data"]
    model, tools = providers(api_client)
    path = f"/api/v1/competitors/{item['id']}/summarize"
    result = api_client.post(
        path, json={"expected_updated_at": item["updated_at"]}, headers=headers(api_client)
    )
    assert result.status_code == 200, result.text
    context = model.overview_calls[0].context
    assert context["analyses"] and context["sources"]
    statement = result.json()["data"]["overview"]["findings"][0]["statement"]
    assert all(statement != c["statement"] for s in context["analyses"] for c in s["claims"])
    assert tools.search_count == 0


def test_invalid_citations_and_missing_sources_do_not_change_profile(api_client):
    register(api_client)
    model, tools = providers(api_client)
    item = api_client.post(
        "/api/v1/competitors", json={"name": "Alpha"}, headers=headers(api_client)
    ).json()["data"]
    path = f"/api/v1/competitors/{item['id']}"
    payload = {"expected_updated_at": item["updated_at"]}
    assert (
        api_client.post(path + "/summarize", json=payload, headers=headers(api_client)).status_code
        == 409
    )
    assert not model.overview_calls
    model.bad_citation = True
    invalid = api_client.post(path + "/enrich", json=payload, headers=headers(api_client))
    assert invalid.status_code == 502
    assert api_client.get(path).json()["data"] == item
    assert (
        api_client.post(
            f"/api/v1/competitors/{uuid4()}/enrich", json=payload, headers=headers(api_client)
        ).status_code
        == 404
    )
    assert tools.search_count == 1


def test_invalid_finding_citation_rejects_the_combined_profile(api_client):
    register(api_client)
    model, tools = providers(api_client)
    item = api_client.post(
        "/api/v1/competitors", json={"name": "Alpha"}, headers=headers(api_client)
    ).json()["data"]
    original_generate = model.generate

    async def invalid_finding(call):
        reply = await original_generate(call)
        reply.data["findings"][0]["evidence_ids"] = [str(uuid4())]
        return reply

    model.generate = invalid_finding
    path = f"/api/v1/competitors/{item['id']}"
    response = api_client.post(
        path + "/enrich",
        json={"expected_updated_at": item["updated_at"]},
        headers=headers(api_client),
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "summary_citation_invalid"
    assert api_client.get(path).json()["data"] == item
    assert tools.search_count == len(model.overview_calls) == 1


@pytest.mark.parametrize("existing_website", [None, "https://human.example/"])
def test_unsupported_website_does_not_discard_valid_profile_fields(api_client, existing_website):
    register(api_client)
    model, tools = providers(api_client)
    item = api_client.post(
        "/api/v1/competitors",
        json={"name": "Alpha", "website": existing_website},
        headers=headers(api_client),
    ).json()["data"]
    original_generate = model.generate

    async def unsupported_website(call):
        reply = await original_generate(call)
        reply.data["website"] = "https://unsupported.example/"
        return reply

    model.generate = unsupported_website
    path = f"/api/v1/competitors/{item['id']}"
    response = api_client.post(
        path + "/enrich",
        json={"expected_updated_at": item["updated_at"]},
        headers=headers(api_client),
    )
    assert response.status_code == 200, response.text
    saved = response.json()["data"]
    assert saved["company"] == "Synthetic Alpha Company"
    assert saved["founded_year"] == 2020
    assert saved["description"].startswith("Synthetic product")
    assert saved["website"] == existing_website
    assert "website" not in saved["overview"]["field_sources"]
    assert saved["overview"]["sources"] and saved["overview"]["findings"]
    assert api_client.get(path).json()["data"] == saved
    assert tools.search_count == len(model.overview_calls) == 1
