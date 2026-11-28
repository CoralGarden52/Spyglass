import asyncio
import hashlib
import json
import shutil
from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.agent.agents.collection import CollectionNodes
from app.agent.runtime.context import NodeContext
from app.agent.skills.contracts import SCHEMAS, schema_document
from app.agent.skills.models import SCENARIO_IDS, Selection
from app.agent.skills.registry import SkillRegistry
from app.application.auth import AuthService
from app.application.run_preparation import RunPreparation, RunRequest
from app.core.config import ROOT
from app.domain.errors import DomainError
from app.infrastructure.database.research import Message, Run
from app.infrastructure.database.skills import SkillVersion
from app.infrastructure.research_store import ResearchStore
from app.infrastructure.skill_repository import SkillRepository
from tests.integration.test_skills import headers, register

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("crlf", [False, True])
@pytest.mark.parametrize("include_market", [False, True])
def test_s3b_catalogue_preserves_old_versions_and_frozen_run_checksums(
    api_client: TestClient, crlf: bool, include_market: bool
) -> None:
    register(api_client)
    thread_id = thread(api_client)
    token = api_client.cookies["sg_session"]
    registry = api_client.app.state.skills

    async def exercise():
        async with api_client.app.state.resources.sessions() as db:
            context = await AuthService(db, api_client.app.state.settings).resolve(token)
            prepared = await RunPreparation(db, context, registry).prepare(
                thread_id, RunRequest(user_message="S3b historical snapshot fixture"), str(uuid4())
            )
            historical = {}
            for skill_id in (*SCENARIO_IDS, "market_landscape"):
                manifest = registry.get(skill_id).manifest.model_dump(mode="json")
                manifest["version"] = "0.5.0"
                if skill_id == "market_landscape":
                    manifest["kind"] = "advanced"
                else:
                    rules = manifest["recommended_advanced"]
                    if skill_id not in {"ecommerce", "finance"}:
                        rules["standard"] = ["market_landscape"]
                    rules["deep"].insert(0, "market_landscape")
                directory = ROOT / "extensions/skills" / skill_id
                guidance = (
                    (directory / "SKILL.md")
                    .read_text("utf-8")
                    .replace("版本：0.6.0", "版本：0.5.0")
                )
                raw = yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False)
                if crlf:
                    raw, guidance = raw.replace("\n", "\r\n"), guidance.replace("\n", "\r\n")
                schemas = [
                    schema_document(manifest[key])
                    for key in ("input_schema", "output_schema", "config_schema")
                ]
                checksum = hashlib.sha256(
                    raw.encode()
                    + b"\0"
                    + guidance.encode()
                    + b"\0"
                    + json.dumps(schemas, sort_keys=True, ensure_ascii=False).encode()
                ).hexdigest()
                row = SkillVersion(
                    id=skill_id,
                    version="0.5.0",
                    kind=manifest["kind"],
                    manifest_checksum=checksum,
                    instructions=guidance,
                    is_system_required=False,
                    metadata_json={
                        "manifest": manifest,
                        "input_json_schema": schemas[0],
                        "output_json_schema": schemas[1],
                        "config_json_schema": schemas[2],
                        "default_config": SCHEMAS[manifest["config_schema"]]().model_dump(),
                    },
                )
                db.add(row)
                historical[skill_id] = row
            await db.flush()
            run = await db.get(Run, prepared.run_id)
            snapshots = []
            for item in prepared.skills:
                if item.id == "market_landscape" and not include_market:
                    continue
                snapshot = item.model_dump(mode="json")
                if item.id in historical:
                    row = historical[item.id]
                    snapshot.update(
                        version=row.version, kind=row.kind, manifest_checksum=row.manifest_checksum
                    )
                    if row.kind == "advanced":
                        snapshot.update(selection_source="manual", selection_reason="Legacy choice")
                snapshots.append(snapshot)
            run.skills_snapshot_json = snapshots
            run.request_json = {
                **run.request_json,
                "advanced_skill_ids": ["market_landscape"] if include_market else [],
            }
            catalogue = await SkillRepository(db, context).ensure_catalogue(registry)
            assert all(catalogue[key].version == "0.6.0" for key in historical)
            assert await db.scalar(select(func.count()).select_from(SkillVersion)) == 20
            await db.commit()
            for key, row in historical.items():
                stored = await db.get(SkillVersion, (key, "0.5.0"))
                assert stored.manifest_checksum == row.manifest_checksum
                assert stored.instructions == row.instructions
                assert stored.metadata_json == row.metadata_json
        store = ResearchStore(api_client.app.state.resources.sessions, context, prepared.run_id)
        definitions = await store.definitions()
        assert ("market_landscape" in definitions) is include_market
        assert all(item["version"] == "0.5.0" for item in definitions.values())
        node_context = NodeContext(store, None, None, definitions)
        assert await CollectionNodes(node_context).resolver({}) == {"status": "running"}
        return prepared.run_id

    run_id = api_client.portal.call(exercise)
    response = api_client.get(f"/api/v1/runs/{run_id}")
    assert response.status_code == 200, response.text
    assert response.json()["data"]["selection"]["advanced_skill_ids"] == (
        ["market_landscape"] if include_market else []
    )


def thread(client: TestClient) -> UUID:
    project = client.post(
        "/api/v1/research", json={"title": "Snapshot test"}, headers=headers(client)
    )
    assert project.status_code == 201
    result = client.post(
        "/api/v1/threads",
        json={"title": "Test", "project_id": project.json()["data"]["id"]},
        headers=headers(client),
    )
    assert result.status_code == 201
    return UUID(result.json()["data"]["id"])


def test_legacy_crlf_catalogue_loads_without_rewriting_history_or_breaking_runs(
    api_client: TestClient,
) -> None:
    register(api_client)
    current = api_client.app.state.skills
    legacy = []
    for definition in current.all():
        manifest = definition.manifest
        directory = ROOT / "extensions/skills" / manifest.id

        def crlf(raw: bytes) -> bytes:
            return raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")

        instructions = crlf((directory / "SKILL.md").read_bytes())
        schemas = [
            schema_document(name)
            for name in (manifest.input_schema, manifest.output_schema, manifest.config_schema)
        ]
        old_hash = hashlib.sha256(
            crlf((directory / "manifest.yaml").read_bytes())
            + b"\0"
            + instructions
            + b"\0"
            + json.dumps(schemas, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
        legacy.append(replace(definition, instructions=instructions.decode(), checksum=old_hash))
    api_client.app.state.skills = SkillRegistry(legacy)
    first = api_client.get("/api/v1/skills")
    assert first.status_code == 200
    historical = {item["id"]: item["manifest_checksum"] for item in first.json()["data"]}
    api_client.app.state.skills = current
    loaded = api_client.get("/api/v1/skills")
    assert loaded.status_code == 200
    assert {item["id"]: item["manifest_checksum"] for item in loaded.json()["data"]} == historical
    thread_id = thread(api_client)
    token = api_client.cookies["sg_session"]

    async def prepare_and_check():
        async with api_client.app.state.resources.sessions() as db:
            context = await AuthService(db, api_client.app.state.settings).resolve(token)
            prepared = await RunPreparation(db, context, current).prepare(
                thread_id, RunRequest(user_message="Line ending regression fixture"), str(uuid4())
            )
            rows = (await db.scalars(select(SkillVersion))).all()
            assert len(rows) == 13
            assert {row.id: row.manifest_checksum for row in rows} == historical
            assert all("\r\n" in row.instructions for row in rows)
        for snapshot in prepared.skills:
            assert snapshot.manifest_checksum == historical[snapshot.id]
        definitions = await ResearchStore(
            api_client.app.state.resources.sessions, context, prepared.run_id
        ).definitions()
        assert len(definitions) == 6
        assert all("\r\n" in item["instructions"] for item in definitions.values())

    api_client.portal.call(prepare_and_check)


def test_snapshot_is_atomic_frozen_and_idempotent(api_client: TestClient) -> None:
    register(api_client)
    thread_id = thread(api_client)
    token = api_client.cookies["sg_session"]
    request = RunRequest(
        user_message="Synthetic test request",
        **Selection(advanced_skill_ids=["business_model"]).model_dump(),
    )
    key = str(uuid4())

    async def prepare():
        async with api_client.app.state.resources.sessions() as db:
            context = await AuthService(db, api_client.app.state.settings).resolve(token)
            service = RunPreparation(db, context, api_client.app.state.skills)
            return await service.prepare(thread_id, request, key)

    first = api_client.portal.call(prepare)
    api_client.patch(
        "/api/v1/skills/business_model/config",
        json={"enabled": False, "expected_revision": 0},
        headers=headers(api_client),
    ).raise_for_status()
    replay = api_client.portal.call(prepare)
    assert replay == first
    assert len(first.skills) == 7
    assert all(
        s.version == api_client.app.state.skills.get(s.id).manifest.version for s in first.skills
    )

    async def inspect():
        async with api_client.app.state.resources.sessions() as db:
            assert await db.scalar(select(func.count()).select_from(Run)) == 1
            assert await db.scalar(select(func.count()).select_from(Message)) == 1
            row = await db.get(Run, first.run_id)
            assert row.skills_snapshot_json == [s.model_dump(mode="json") for s in first.skills]
            context = await AuthService(db, api_client.app.state.settings).resolve(token)
            with pytest.raises(DomainError, match="active_run_conflict"):
                await RunPreparation(db, context, api_client.app.state.skills).prepare(
                    thread_id, RunRequest(user_message="Other"), str(uuid4())
                )

    api_client.portal.call(inspect)


def test_versions_are_immutable_in_database(api_client: TestClient) -> None:
    register(api_client)
    api_client.get("/api/v1/skills").raise_for_status()

    async def mutate():
        async with api_client.app.state.resources.sessions() as db:
            with pytest.raises(DBAPIError):
                await db.execute(
                    text("UPDATE skills SET instructions = 'changed' WHERE id = 'ai_llm'")
                )
            await db.rollback()
            with pytest.raises(DBAPIError):
                await db.execute(text("DELETE FROM skills WHERE id = 'ai_llm'"))

    api_client.portal.call(mutate)


def test_version_transition_preserves_history_and_can_migrate_config(
    api_client: TestClient, tmp_path: Path
) -> None:
    register(api_client)
    api_client.patch(
        "/api/v1/skills/user_sentiment/config",
        json={"config": {"review_sample_limit": 80}, "expected_revision": 0},
        headers=headers(api_client),
    ).raise_for_status()
    before = api_client.get("/api/v1/skills/user_sentiment").json()["data"]
    root = tmp_path / "skills"
    shutil.copytree(ROOT / "extensions/skills", root)
    guidance = root / "user_sentiment/SKILL.md"
    guidance.write_text(guidance.read_text("utf-8") + "\nNew version research guidance.\n", "utf-8")
    api_client.app.state.skills = SkillRegistry.from_directory(root)
    assert api_client.get("/api/v1/skills").status_code == 409
    manifest = root / "user_sentiment/manifest.yaml"
    manifest.write_text(
        manifest.read_text("utf-8")
        .replace("version: 0.5.0", "version: 1.0.0")
        .replace("config_schema: SentimentConfig", "config_schema: AnalysisConfig"),
        "utf-8",
    )
    api_client.app.state.skills = SkillRegistry.from_directory(root)
    current = api_client.get("/api/v1/skills/user_sentiment")
    assert current.status_code == 200
    assert current.json()["data"]["config_status"] == "migration_required"
    assert current.json()["data"]["config_version"] == "0.5.0"
    historical = api_client.get("/api/v1/skills/user_sentiment?version=0.5.0").json()["data"]
    assert historical["manifest_checksum"] == before["manifest_checksum"]
    assert historical["instructions"] == before["instructions"]
    assert (
        api_client.post("/api/v1/skills/resolve", json={}, headers=headers(api_client)).json()[
            "error"
        ]["code"]
        == "skill_config_migration_required"
    )
    migrated = api_client.patch(
        "/api/v1/skills/user_sentiment/config",
        json={"config": {"max_findings": 15}, "expected_revision": 1},
        headers=headers(api_client),
    )
    assert migrated.status_code == 200
    assert migrated.json()["data"]["config_status"] == "current"
    assert migrated.json()["data"]["config_version"] == "1.0.0"
    assert (
        api_client.post("/api/v1/skills/resolve", json={}, headers=headers(api_client)).status_code
        == 200
    )


def test_concurrent_preparation_is_tenant_isolated_and_thread_serialized(
    api_client: TestClient,
) -> None:
    register(api_client)
    first_thread, second_thread = thread(api_client), thread(api_client)
    token = api_client.cookies["sg_session"]

    async def prepare(thread_id: UUID, key: str, session_token: str = token):
        async with api_client.app.state.resources.sessions() as db:
            context = await AuthService(db, api_client.app.state.settings).resolve(session_token)
            return await RunPreparation(db, context, api_client.app.state.skills).prepare(
                thread_id, RunRequest(user_message="Concurrent fixture"), key
            )

    async def concurrent():
        key = str(uuid4())
        same, replay, independent = await asyncio.gather(
            prepare(first_thread, key),
            prepare(first_thread, key),
            prepare(second_thread, str(uuid4())),
        )
        assert same == replay
        assert independent.run_id != same.run_id
        outcomes = await asyncio.gather(
            prepare(first_thread, str(uuid4())),
            prepare(first_thread, str(uuid4())),
            return_exceptions=True,
        )
        assert all(
            isinstance(outcome, DomainError) and outcome.code == "active_run_conflict"
            for outcome in outcomes
        )

    api_client.portal.call(concurrent)
    api_client.cookies.clear()
    register(api_client, "another-snapshot@example.com")
    other_token = api_client.cookies["sg_session"]

    async def forbidden():
        with pytest.raises(DomainError, match="not_found"):
            await prepare(first_thread, str(uuid4()), other_token)

    api_client.portal.call(forbidden)
