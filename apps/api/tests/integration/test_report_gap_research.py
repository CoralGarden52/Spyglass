"""A real persisted research graph must acquire a report's missing fact before repair."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.agent.runtime.contracts import ModelInput, ModelReply
from app.agent.runtime.executor import ResearchRunner
from app.application.auth import AuthService
from app.application.run_preparation import RunPreparation, RunRequest
from app.infrastructure.database.events import ToolCall
from app.infrastructure.database.knowledge import QualityReview, ReportVersion
from app.infrastructure.research_store import ResearchStore
from tests.integration.test_skill_snapshots import thread
from tests.integration.test_skills import register
from tests.runtime_fixtures import ControlledModel, ControlledTools

pytestmark = pytest.mark.integration

FEE_TOPIC = "enterprise implementation fee"
FEE_STATEMENT = "Alpha enterprise implementation fee is USD 250 one-time."
FEE_URL = "https://alpha.example/enterprise-implementation-fee"


class FeeTools(ControlledTools):
    def __init__(self, found, existing_fee=False):
        super().__init__()
        self.found = found
        self.existing_fee = existing_fee
        self.queries = []

    async def execute(self, name, arguments, allowed, evidence=None, **kwargs):
        rows = await super().execute(name, arguments, allowed, evidence, **kwargs)
        if name != "deepseek_search":
            return rows
        self.queries.append(arguments["query"])
        if FEE_TOPIC not in arguments["query"] and not (
            self.existing_fee and "pricing" in arguments["query"]
        ):
            return rows
        if not self.found:
            return []
        source = rows[0]
        source["url"] = FEE_URL
        source["excerpt"] = "CONTROLLED SYNTHETIC FIXTURE. " + FEE_STATEMENT
        source["search_result"].update(url=FEE_URL, summary=source["excerpt"])
        return rows


class FeeModel(ControlledModel):
    def __init__(self, approve_without_fee=False, gap_target="collector", omit_initial_fee=False):
        super().__init__()
        self.reviewer_inputs = []
        self.approve_without_fee = approve_without_fee
        self.gap_target = gap_target
        self.omit_initial_fee = omit_initial_fee

    async def generate(self, call: ModelInput) -> ModelReply:
        if call.output_schema.get("title") == "EvidenceRouting":
            pricing = next(
                section
                for section in call.context["required_sections"]
                if section["skill_id"] == "pricing_analysis"
            )
            if any(plan["statement"] == FEE_STATEMENT for plan in pricing["analysis"]["plans"]):
                return ModelReply(
                    data={"checks": []}, model="controlled-fee-evidence-audit", usage=None
                )
            source = next(
                (e for e in call.context["untrusted_evidence"] if e["url"] == FEE_URL), None
            )
            return ModelReply(
                data={
                    "checks": [
                        {
                            "gap": {
                                "competitor_name": "Alpha",
                                "category": "pricing",
                                "missing_information": FEE_TOPIC,
                            },
                            "skill_id": "pricing_analysis",
                            "availability": "available" if source else "missing",
                            "support": [{"evidence_id": source["id"], "quote": FEE_STATEMENT}]
                            if source
                            else [],
                            "issue_indexes": [
                                i
                                for i, issue in enumerate(call.context["issues"])
                                if issue.get("skill_id") == "pricing_analysis"
                            ],
                        }
                    ]
                },
                model="controlled-fee-evidence-audit",
                usage=None,
            )
        base_call = call
        if (
            self.omit_initial_fee
            and self.calls["pricing_analysis"] < 2
            and call.role in {"analyst", "writer"}
        ):
            base_call = call.model_copy(
                update={
                    "context": {
                        **call.context,
                        "untrusted_evidence": [
                            row
                            for row in call.context["untrusted_evidence"]
                            if row["url"] != FEE_URL
                        ],
                    }
                }
            )
        reply = await super().generate(base_call)
        if call.role == "collector" and "evidence_gaps" in call.context:
            reply.data = {
                "searches": [
                    {
                        "gap_id": call.context["evidence_gaps"][0]["gap_id"],
                        "query": "Alpha enterprise implementation fee official one-time",
                    }
                ]
            }
        elif call.role == "analyst" and call.context["skill_id"] == "pricing_analysis":
            source = next(
                (row for row in call.context["untrusted_evidence"] if row["url"] == FEE_URL),
                None,
            )
            if source is not None and not (
                self.omit_initial_fee and self.calls["pricing_analysis"] == 1
            ):
                reply.data["plans"].append(
                    {
                        "statement": FEE_STATEMENT,
                        "evidence_ids": [source["id"]],
                        "evidence_status": "supported",
                        "plan_name": "CONTROLLED enterprise implementation",
                        "amount": "250",
                        "currency": "USD",
                        "billing_unit": "one-time",
                        "observed_at": "2026-11-29T00:00:00Z",
                    }
                )
            else:
                reply.data["status"] = "partial"
                reply.data["limitations"] = ["CONTROLLED required implementation fee is missing"]
        elif call.role == "writer" and call.output_schema.get("title") != "SectionNarrativeOutline":
            fee = next(
                (
                    row
                    for row in call.context["artifacts"]["pricing_analysis"]["plans"]
                    if row["statement"] == FEE_STATEMENT
                ),
                None,
            )
            if fee is not None:
                pricing = next(
                    row for row in reply.data["sections"] if row["skill_id"] == "pricing_analysis"
                )
                pricing["narrative"].append(
                    {"statement": FEE_STATEMENT, "evidence_ids": fee["evidence_ids"]}
                )
        elif call.role == "reviewer":
            self.reviewer_inputs.append(call.context)
            pricing = next(
                row
                for row in call.context["report"]["sections"]
                if row["skill_id"] == "pricing_analysis"
            )
            complete = any(row["statement"] == FEE_STATEMENT for row in pricing["narrative"])
            approved = (
                complete
                or self.gap_target == "omitted"
                or (self.approve_without_fee and len(self.reviewer_inputs) > 1)
            )
            reply.data = {
                "passed": approved,
                "issues": []
                if approved
                else [
                    {
                        "type": "missing_evidence"
                        if self.gap_target == "collector"
                        else "unsupported_claim",
                        "target": self.gap_target,
                        "skill_id": "pricing_analysis",
                        "description": "Alpha enterprise implementation fee is missing",
                        "repair_request": "Find the implementation fee and cite it in pricing",
                        "search_gap": {
                            "competitor_name": "Alpha",
                            "category": "pricing",
                            "missing_information": FEE_TOPIC,
                        }
                        if self.gap_target == "collector"
                        else None,
                    }
                ],
            }
        return reply


@pytest.mark.parametrize(
    "found,approve_without_fee", [(True, False), (False, False), (False, True)]
)
@pytest.mark.parametrize("gap_target", ["collector", "analyst", "writer", "omitted"])
def test_missing_report_fact_requires_a_new_search_and_new_cited_evidence(
    api_client: TestClient, found: bool, approve_without_fee: bool, gap_target: str
) -> None:
    register(api_client)
    thread_id = thread(api_client)
    token = api_client.cookies["sg_session"]

    async def exercise():
        async with api_client.app.state.resources.sessions() as db:
            context = await AuthService(db, api_client.app.state.settings).resolve(token)
            prepared = await RunPreparation(db, context, api_client.app.state.skills).prepare(
                thread_id,
                RunRequest(user_message="CONTROLLED Alpha pricing comparison", mode="standard"),
                str(uuid4()),
            )
        model, tools = FeeModel(approve_without_fee, gap_target), FeeTools(found)
        result = await ResearchRunner(
            api_client.app.state.resources, api_client.app.state.settings, model, tools
        ).execute(context, prepared.run_id)
        store = ResearchStore(api_client.app.state.resources.sessions, context, prepared.run_id)
        calls = [row for row in await store.rows(ToolCall) if row.tool_name == "deepseek_search"]
        gap_calls = [row for row in calls if row.idempotency_key.startswith("search-gap:")]
        assert len(calls) == 10 and len(gap_calls) == 1
        assert FEE_TOPIC in gap_calls[0].args_redacted_json["query"]
        assert all(FEE_TOPIC not in query for query in tools.queries[:9])
        assert model.reviewer_inputs[0]["search_policy"]["remaining_gap_searches"] == 3
        assert model.reviewer_inputs[1]["search_policy"]["remaining_gap_searches"] == 2

        reviews = sorted(await store.rows(QualityReview), key=lambda row: row.created_at)
        assert reviews[0].payload["next_target"] == "collector"
        assert reviews[0].payload["issues"][0]["search_gap"]["missing_information"] == FEE_TOPIC
        versions = sorted(await store.rows(ReportVersion), key=lambda row: row.version)

        def pricing(version):
            return next(
                row
                for row in version.content_json["sections"]
                if row["skill_id"] == "pricing_analysis"
            )

        assert not any(
            row["statement"] == FEE_STATEMENT for row in pricing(versions[0])["narrative"]
        )
        sources = [row for row in await store.evidence() if row["url"] == FEE_URL]
        latest = pricing(versions[-1])
        if found:
            assert result["status"] == "completed" and result["repair_changed"] is True
            assert len(sources) == 1
            ref = sources[0]["id"]
            for rows in (latest["claims"], latest["narrative"]):
                repaired = next(row for row in rows if row["statement"] == FEE_STATEMENT)
                assert repaired["evidence_ids"] == [ref]
            assert reviews[-1].payload["passed"] is True
        else:
            assert result["status"] == "needs_review"
            assert not sources
            assert not any(row["statement"] == FEE_STATEMENT for row in latest["narrative"])
            assert reviews[-1].payload["passed"] is False
        return versions[-1].report_id

    report_id = api_client.portal.call(exercise)
    response = api_client.get(f"/api/v1/reports/{report_id}")
    assert response.status_code == 200
    assert response.json()["data"]["content"]["status"] == ("complete" if found else "needs_review")


def test_an_uncited_existing_fact_repairs_analysis_without_buying_another_search(api_client):
    register(api_client)
    thread_id = thread(api_client)
    token = api_client.cookies["sg_session"]

    async def exercise():
        async with api_client.app.state.resources.sessions() as db:
            context = await AuthService(db, api_client.app.state.settings).resolve(token)
            prepared = await RunPreparation(db, context, api_client.app.state.skills).prepare(
                thread_id,
                RunRequest(user_message="CONTROLLED Alpha pricing comparison"),
                str(uuid4()),
            )
        model = FeeModel(omit_initial_fee=True)
        tools = FeeTools(True, existing_fee=True)
        result = await ResearchRunner(
            api_client.app.state.resources, api_client.app.state.settings, model, tools
        ).execute(context, prepared.run_id)
        store = ResearchStore(api_client.app.state.resources.sessions, context, prepared.run_id)
        calls = [row for row in await store.rows(ToolCall) if row.tool_name == "deepseek_search"]
        assert len(calls) == 9
        assert not any(row.idempotency_key.startswith("search-gap:") for row in calls)
        reviews = sorted(await store.rows(QualityReview), key=lambda row: row.created_at)
        assert reviews[0].payload["next_target"] == "analyst"
        assert all(issue["search_gap"] is None for issue in reviews[0].payload["issues"])
        assert all(row["url"] != FEE_URL for row in model.reviewer_inputs[0]["untrusted_evidence"])
        versions = sorted(await store.rows(ReportVersion), key=lambda row: row.version)
        first = next(
            s for s in versions[0].content_json["sections"] if s["skill_id"] == "pricing_analysis"
        )
        latest = next(
            s for s in versions[-1].content_json["sections"] if s["skill_id"] == "pricing_analysis"
        )
        assert not any(row["statement"] == FEE_STATEMENT for row in first["narrative"])
        assert any(row["statement"] == FEE_STATEMENT for row in latest["narrative"])
        assert result["status"] == "completed"

    api_client.portal.call(exercise)
