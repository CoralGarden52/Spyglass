"""Automatic directory enrichment uses real DB claims and controlled paid providers."""

import asyncio
from datetime import datetime
from uuid import UUID

import pytest
from sqlalchemy import select

from app.application.competitor_autofill import CompetitorAutofill
from app.infrastructure.database.workspace import CompetitorRecord, WorkspaceCommand
from tests.integration.test_competitor_overview import providers
from tests.integration.test_skills import headers, register
from tests.integration.test_workspace_centers import seed_workspace
from tests.overview_fixtures import OverviewModel
from tests.runtime_fixtures import ControlledTools

pytestmark = pytest.mark.integration


def create(client, name="Alpha", **values):
    response = client.post(
        "/api/v1/competitors", json={"name": name, **values}, headers=headers(client)
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def read(client, item):
    return client.get(f"/api/v1/competitors/{item['id']}").json()["data"]


def worker(client):
    model, tools = providers(client)
    return CompetitorAutofill(client.app.state.resources, model, tools), model, tools


def test_existing_and_future_profiles_fill_once_preserving_manual_values(api_client):
    register(api_client)
    first = create(api_client, company="Human company")
    autofill, model, tools = worker(api_client)
    assert api_client.portal.call(autofill.process_one)
    saved = read(api_client, first)
    assert saved["company"] == "Human company"
    assert saved["founded_year"] == 2020
    assert saved["overview"]["autofill_status"] == "completed"
    assert saved["overview"]["field_sources"]["founded_year"]
    assert "company" not in saved["overview"]["field_sources"]
    assert saved["overview"]["findings"][0]["statement"].startswith("Fresh synthesized")
    assert saved["overview"]["summarized_at"]
    for _ in range(3):
        assert read(api_client, first)["overview"] == saved["overview"]
        assert not api_client.portal.call(autofill.process_one)
    second = create(api_client, "Beta")
    assert api_client.portal.call(autofill.process_one)
    assert read(api_client, second)["overview"]["autofill_status"] == "completed"
    restarted = CompetitorAutofill(api_client.app.state.resources, model, tools)
    assert not api_client.portal.call(restarted.process_one)
    assert tools.search_count == len(model.overview_calls) == 2


def test_research_created_profile_is_also_filled(api_client):
    item = seed_workspace(api_client)["competitors"][0]
    autofill, model, tools = worker(api_client)
    assert api_client.portal.call(autofill.process_one)
    saved = read(api_client, item)
    assert saved["snapshot_count"] == 1
    assert saved["overview"]["searched_at"]
    assert saved["overview"]["autofill_status"] == "completed"
    assert tools.search_count == len(model.overview_calls) == 1


def test_complete_and_previously_searched_profiles_are_not_searched_again(api_client):
    register(api_client)
    complete = create(
        api_client,
        company="Human",
        founded_year=2010,
        country="Region",
        category="Tools",
        website="https://example.com/",
        description="Human description",
    )
    incomplete = create(api_client, "Beta")
    autofill, model, tools = worker(api_client)
    response = api_client.post(
        f"/api/v1/competitors/{incomplete['id']}/enrich",
        json={"expected_updated_at": incomplete["updated_at"]},
        headers=headers(api_client),
    )
    assert response.status_code == 200, response.text
    enriched = response.json()["data"]
    # An empty field after a successful search must not start another paid search.
    update = {
        key: enriched[key]
        for key in [
            "name",
            "company",
            "founded_year",
            "country",
            "category",
            "website",
            "description",
        ]
    }
    update.update(country="", expected_updated_at=enriched["updated_at"])
    assert (
        api_client.patch(
            f"/api/v1/competitors/{incomplete['id']}", json=update, headers=headers(api_client)
        ).status_code
        == 200
    )
    assert not api_client.portal.call(autofill.process_one)
    assert read(api_client, complete)["company"] == "Human"
    assert tools.search_count == len(model.overview_calls) == 1


def test_invalid_model_output_is_recorded_without_paid_retry(api_client):
    register(api_client)
    item = create(api_client)
    autofill, model, tools = worker(api_client)
    model.bad_citation = True
    assert api_client.portal.call(autofill.process_one)
    saved = read(api_client, item)
    assert saved["overview"]["autofill_status"] == "failed"
    assert saved["company"] == "" and saved["founded_year"] is None
    assert not api_client.portal.call(autofill.process_one)
    assert tools.search_count == len(model.overview_calls) == 1


def test_unsupported_website_preserves_automatic_profile_without_paid_retry(api_client):
    register(api_client)
    item = create(api_client)
    autofill, model, tools = worker(api_client)
    original_generate = model.generate

    async def unsupported_website(call):
        reply = await original_generate(call)
        reply.data["website"] = "https://unsupported.example/"
        return reply

    model.generate = unsupported_website
    assert api_client.portal.call(autofill.process_one)
    saved = read(api_client, item)
    assert saved["overview"]["autofill_status"] == "completed"
    assert saved["company"] == "Synthetic Alpha Company"
    assert saved["founded_year"] == 2020
    assert saved["website"] is None
    assert saved["overview"]["sources"] and saved["overview"]["findings"]

    async def rejected_fields():
        async with api_client.app.state.resources.sessions() as db:
            record = await db.get(CompetitorRecord, UUID(item["id"]))
            return record.overview_json["generation"]["enrich"]["rejected_fields"]

    assert api_client.portal.call(rejected_fields) == {
        "website": {
            "value": "https://unsupported.example/",
            "reason": "profile_website_invalid",
        }
    }
    restarted = CompetitorAutofill(api_client.app.state.resources, model, tools)
    assert not api_client.portal.call(restarted.process_one)
    assert read(api_client, item) == saved
    assert tools.search_count == len(model.overview_calls) == 1


@pytest.mark.parametrize("bad_citation", [False, True])
def test_legacy_findings_are_backfilled_once_from_saved_sources(api_client, bad_citation):
    register(api_client)
    item = create(api_client, company="Human company")
    autofill, model, tools = worker(api_client)
    response = api_client.post(
        f"/api/v1/competitors/{item['id']}/enrich",
        json={"expected_updated_at": item["updated_at"]},
        headers=headers(api_client),
    )
    assert response.status_code == 200, response.text
    enriched = response.json()["data"]

    async def restore_legacy_overview():
        async with api_client.app.state.resources.sessions() as db:
            record = await db.get(CompetitorRecord, UUID(item["id"]))
            record.overview_json = {
                **record.overview_json,
                "findings": [],
                "summarized_at": None,
                "autofill_status": "completed",
            }
            await db.commit()

    api_client.portal.call(restore_legacy_overview)
    model.bad_citation = bad_citation
    assert api_client.portal.call(autofill.process_one)
    saved = read(api_client, item)
    assert saved["company"] == "Human company"
    assert saved["overview"]["sources"] == enriched["overview"]["sources"]
    assert saved["overview"]["searched_at"] == enriched["overview"]["searched_at"]
    assert bool(saved["overview"]["findings"]) is not bad_citation
    assert saved["overview"]["autofill_status"] == ("failed" if bad_citation else "completed")
    assert tools.search_count == 1 and len(model.overview_calls) == 2
    assert model.overview_calls[-1].prompt_version == "competitor-overview-summary-v2"
    restarted = CompetitorAutofill(api_client.app.state.resources, model, tools)
    assert not api_client.portal.call(restarted.process_one)
    assert read(api_client, item)["overview"] == saved["overview"]


def test_edits_during_search_are_preserved_and_status_does_not_change_version(api_client):
    register(api_client)
    item = create(api_client)
    resources = api_client.app.state.resources

    class EditingModel(OverviewModel):
        async def generate(self, call):
            async with resources.sessions() as db:
                record = await db.get(CompetitorRecord, UUID(item["id"]))
                # Claiming work changes metadata, not the editable profile version.
                assert record.updated_at == datetime.fromisoformat(item["updated_at"])
                record.company = "Human edit during search"
                source = call.context["sources"][0]
                record.overview_json = {
                    **record.overview_json,
                    "sources": [source],
                    "findings": [{"statement": "Existing summary", "evidence_ids": [source["id"]]}],
                }
                await db.commit()
            return await super().generate(call)

    model, tools = EditingModel(), ControlledTools()
    autofill = CompetitorAutofill(resources, model, tools)
    assert api_client.portal.call(autofill.process_one)
    saved = read(api_client, item)
    assert saved["company"] == "Human edit during search"
    assert saved["founded_year"] == 2020
    assert "company" not in saved["overview"]["field_sources"]
    assert saved["overview"]["findings"][0]["statement"] == "Existing summary"
    assert saved["overview"]["autofill_status"] == "completed"

    async def saved_version():
        async with resources.sessions() as db:
            receipts = await db.scalars(select(WorkspaceCommand))
            return next(
                row.result_json["data"]["updated_at"]
                for row in receipts
                if row.result_json["data"]["overview"]["searched_at"]
            )

    # Marking completion must not make the just-returned profile version stale.
    assert api_client.portal.call(saved_version) == saved["updated_at"]
    assert not api_client.portal.call(autofill.process_one)
    assert tools.search_count == len(model.overview_calls) == 1


def test_concurrent_workers_claim_once_and_keep_tenants_separate(api_client):
    register(api_client)
    first = create(api_client, company="First tenant")
    api_client.post("/api/v1/auth/logout", headers=headers(api_client))
    register(api_client, "autofill-other@example.com")
    second = create(api_client, company="Second tenant")
    autofill, model, tools = worker(api_client)
    other = CompetitorAutofill(api_client.app.state.resources, model, tools)

    async def simultaneous():
        return await asyncio.gather(autofill.process_one(), other.process_one())

    assert api_client.portal.call(simultaneous) == [True, True]
    assert read(api_client, second)["company"] == "Second tenant"
    assert api_client.get(f"/api/v1/competitors/{first['id']}").status_code == 404
    assert tools.search_count == len(model.overview_calls) == 2
    assert not api_client.portal.call(autofill.process_one)
