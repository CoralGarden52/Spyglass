"""Large source metadata must not abort the persisted review and repair graph."""

from copy import deepcopy
from uuid import uuid4

import pytest

from app.agent.runtime.contracts import ModelReply
from app.agent.runtime.executor import ResearchRunner
from app.application.auth import AuthService
from app.application.run_preparation import RunPreparation, RunRequest
from app.infrastructure.database.events import ToolCall
from app.infrastructure.database.knowledge import QualityReview, ReportVersion
from app.infrastructure.research_store import ResearchStore
from tests.integration.test_report_gap_research import (
    FEE_STATEMENT,
    FEE_TOPIC,
    FEE_URL,
    FeeModel,
    FeeTools,
)
from tests.integration.test_skill_snapshots import thread
from tests.integration.test_skills import register

pytestmark = pytest.mark.integration


class LargeSourceTools(FeeTools):
    async def execute(self, name, arguments, allowed, evidence=None, **kwargs):
        rows = await super().execute(name, arguments, allowed, evidence, **kwargs)
        if name != "deepseek_search":
            return rows
        expanded = []
        for index in range(3):
            row = deepcopy(rows[0])
            if row["url"] != FEE_URL or index:
                row["url"] += f"?source={index}&tracking=" + "a" * 1400
                row["search_result"]["url"] = row["url"]
            expanded.append(row)
        return expanded


class LargeReviewModel(FeeModel):
    def __init__(self):
        super().__init__()
        self.batch_ids = []

    async def generate(self, call):
        if call.output_schema.get("title") == "EvidenceRequirements":
            pricing = next(
                s for s in call.context["required_sections"] if s["skill_id"] == "pricing_analysis"
            )
            complete = any(
                plan["statement"] == FEE_STATEMENT for plan in pricing["analysis"]["plans"]
            )
            return ModelReply(
                data={
                    "requirements": []
                    if complete
                    else [
                        {
                            "gap": {
                                "competitor_name": "Alpha",
                                "category": "pricing",
                                "missing_information": FEE_TOPIC,
                            },
                            "skill_id": "pricing_analysis",
                            "issue_indexes": [
                                i
                                for i, issue in enumerate(call.context["issues"])
                                if issue.get("skill_id") == "pricing_analysis"
                            ],
                        }
                    ]
                },
                model="controlled-large-review",
                usage=None,
            )
        if "requirements" in call.context:
            self.batch_ids.extend(row["id"] for row in call.context["untrusted_evidence"])
            source = next(
                (row for row in call.context["untrusted_evidence"] if row["url"] == FEE_URL), None
            )
            return ModelReply(
                data={
                    "checks": [
                        {
                            **item,
                            "availability": "available" if source else "missing",
                            "support": [{"evidence_id": source["id"], "quote": FEE_STATEMENT}]
                            if source
                            else [],
                        }
                        for item in call.context["requirements"]
                    ]
                },
                model="controlled-large-review",
                usage=None,
            )
        return await super().generate(call)


def test_large_evidence_review_collects_the_missing_fact_and_saves_a_changed_report(api_client):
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
        model, tools = LargeReviewModel(), LargeSourceTools(True)
        result = await ResearchRunner(
            api_client.app.state.resources, api_client.app.state.settings, model, tools
        ).execute(context, prepared.run_id)
        store = ResearchStore(api_client.app.state.resources.sessions, context, prepared.run_id)
        assert result["status"] == "completed"
        assert (await store.run()).error_code is None
        assert len(model.batch_ids) == len(set(model.batch_ids)) == 27
        searches = [row for row in await store.rows(ToolCall) if row.tool_name == "deepseek_search"]
        assert len(searches) == 10
        assert sum(row.idempotency_key.startswith("search-gap:") for row in searches) == 1
        reviews = sorted(await store.rows(QualityReview), key=lambda row: row.created_at)
        assert reviews[0].payload["next_target"] == "collector"
        assert reviews[-1].payload["passed"] is True
        versions = sorted(await store.rows(ReportVersion), key=lambda row: row.version)
        assert len(versions) > 1
        assert FEE_STATEMENT not in str(versions[0].content_json)
        assert FEE_STATEMENT in str(versions[-1].content_json)

    api_client.portal.call(exercise)
