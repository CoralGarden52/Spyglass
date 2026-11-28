"""S3b core selection, real graph scheduling and immutable historical snapshots."""

import asyncio
import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
import yaml
from langgraph.checkpoint.memory import InMemorySaver

from app.agent.agents.analysis import AnalysisNodes
from app.agent.agents.collection import CollectionNodes
from app.agent.agents.reporting import ReportingNodes
from app.agent.runtime.context import NodeContext
from app.agent.runtime.graph import build_graph
from app.agent.skills.contracts import SCHEMAS, schema_document
from app.agent.skills.models import ADVANCED_IDS, CORE_IDS, SCENARIO_IDS, Selection, SkillView
from app.agent.skills.registry import SkillRegistry
from app.agent.skills.resolver import resolve
from app.core.config import ROOT
from app.domain.errors import DomainError
from app.infrastructure.database.skills import SkillVersion
from app.infrastructure.research_store import ResearchStore
from app.infrastructure.run_read_repository import RunReadRepository


@pytest.fixture(scope="module")
def registry():
    return SkillRegistry.from_directory(ROOT / "extensions/skills")


@pytest.fixture
def configs(registry):
    return {
        item.manifest.id: SkillView(
            **item.manifest.model_dump(),
            manifest_checksum=item.checksum,
            is_system_required=item.manifest.id in CORE_IDS,
            enabled=True,
            revision=0,
            config_version=item.manifest.version,
            config=SCHEMAS[item.manifest.config_schema]().model_dump(mode="json"),
        )
        for item in registry.all()
    }


@pytest.mark.parametrize("scenario", SCENARIO_IDS)
@pytest.mark.parametrize("mode", ["quick", "standard", "deep"])
@pytest.mark.parametrize("selection", ["manual", "auto"])
def test_market_is_required_once_in_every_scenario_mode_and_selection(
    registry, configs, scenario, mode, selection
):
    result = resolve(
        registry,
        Selection(mode=mode, scenario_skill_id=scenario, advanced_skill_selection=selection),
        configs,
    )
    assert {item.id for item in result.skills if item.kind == "core"} == set(CORE_IDS)
    market = [item for item in result.skills if item.id == "market_landscape"]
    assert len(market) == 1
    assert market[0].kind == "core"
    assert market[0].selection_source == "required"
    assert market[0].version == "0.6.0"
    recommended = registry.get(scenario).manifest.recommended_advanced[mode]
    assert {item.id for item in result.skills if item.kind == "advanced"} == (
        set(recommended) if selection == "auto" else set()
    )
    assert "market_landscape" not in ADVANCED_IDS
    manifest = registry.get("market_landscape").manifest
    assert manifest.requires == ("normalized_evidence",)
    assert manifest.applies_to == ("analyst",)
    assert manifest.input_schema == "EvidenceInput"
    assert manifest.output_schema == "MarketResult"


@pytest.mark.parametrize("missing", [None, "product_capability", "market_landscape"])
async def test_frozen_resolver_enforces_the_five_new_core_skills(registry, missing):
    definitions = {
        key: {"kind": registry.get(key).manifest.kind, "version": "0.6.0"}
        for key in ("general_analysis", *CORE_IDS)
        if key != missing
    }
    node = CollectionNodes(SimpleNamespace(definitions=definitions))
    if missing is None:
        assert await node.resolver({}) == {"status": "running"}
    else:
        with pytest.raises(ValueError, match="invalid_frozen_skills"):
            await node.resolver({})


@pytest.mark.parametrize("market_kind", ["core", "advanced", None])
@pytest.mark.parametrize("interrupted", [False, True])
async def test_graph_waits_for_all_base_analyses_and_never_repeats_market(
    registry, monkeypatch, market_kind, interrupted
):
    legacy = market_kind != "core"
    selected = ("general_analysis", *CORE_IDS, *ADVANCED_IDS)
    definitions = {
        key: {
            "kind": registry.get(key).manifest.kind,
            "version": "0.5.0" if legacy else registry.get(key).manifest.version,
        }
        for key in selected
        if market_kind is not None or key != "market_landscape"
    }
    if market_kind is not None:
        definitions["market_landscape"]["kind"] = market_kind
    artifacts, started, finished, calls = {}, set(), set(), Counter()
    base = {"product_capability", "pricing_analysis", "user_sentiment"}
    if not legacy:
        base.add("market_landscape")
    ready = asyncio.Event()

    async def skill(self, key, state):
        calls[key] += 1
        if key in base:
            started.add(key)
            if started == base:
                ready.set()
            await asyncio.wait_for(ready.wait(), timeout=2)
        else:
            assert base <= finished
            if key == "strategic_recommendation":
                assert {"swot_analysis", "business_model"} <= finished
        if interrupted and key == "market_landscape" and calls[key] == 1:
            raise RuntimeError("controlled market interruption")
        artifacts[key] = SimpleNamespace(id=uuid4())
        finished.add(key)
        return str(artifacts[key].id)

    async def stage(self, state):
        return {}

    async def writer(self, state):
        assert set(state["analysis_refs"]) == set(definitions) - {"general_analysis"}
        if not legacy:
            assert state["market_ref"] == str(artifacts["market_landscape"].id)
        return {}

    async def reviewer(self, state):
        return {"status": "completed", "review_result": {"status": "complete"}}

    monkeypatch.setattr(AnalysisNodes, "skill", skill)
    for name in ("planner", "collector", "normalizer"):
        monkeypatch.setattr(CollectionNodes, name, stage)
    monkeypatch.setattr(ReportingNodes, "writer", writer)
    monkeypatch.setattr(ReportingNodes, "reviewer", reviewer)
    context = NodeContext(
        model=None,
        tools=None,
        definitions=definitions,
        store=SimpleNamespace(
            artifacts=AsyncMock(side_effect=lambda: artifacts),
            events=SimpleNamespace(start_step=AsyncMock(), finish_step=AsyncMock()),
        ),
    )
    graph = build_graph(context, InMemorySaver(), 2)
    config = {"configurable": {"thread_id": str(uuid4())}}
    if interrupted and market_kind is not None:
        with pytest.raises(RuntimeError, match="controlled market interruption"):
            await graph.ainvoke({}, config)
        saved = await graph.aget_state(config)
        assert saved.next == (("market",) if market_kind == "core" else ("synthesis",))
        result = await graph.ainvoke(None, config)
    else:
        result = await graph.ainvoke({}, config)
    assert result["status"] == "completed"
    expected = Counter(dict.fromkeys(set(definitions) - {"general_analysis"}, 1))
    if interrupted and market_kind is not None:
        expected["market_landscape"] += 1
    assert calls == expected


async def test_market_reuses_its_artifact_for_unrelated_analyst_repairs():
    saved = SimpleNamespace(id=uuid4())
    context = SimpleNamespace(
        definitions={"market_landscape": {}},
        resuming=False,
        store=SimpleNamespace(
            run=AsyncMock(), artifacts=AsyncMock(return_value={"market_landscape": saved})
        ),
        tool=AsyncMock(),
        call=AsyncMock(),
    )
    result = await AnalysisNodes(context).skill(
        "market_landscape",
        {
            "review_result": {
                "next_target": "analyst",
                "issues": [{"target": "analyst", "skill_id": "product_capability"}],
            }
        },
    )
    assert result == str(saved.id)
    context.tool.assert_not_awaited()
    context.call.assert_not_awaited()


@pytest.mark.parametrize("skill_id", (*SCENARIO_IDS, "market_landscape"))
@pytest.mark.parametrize("crlf", [False, True])
async def test_old_manifest_checksums_load_from_the_frozen_version(registry, skill_id, crlf):
    directory = ROOT / "extensions/skills" / skill_id
    manifest_text = (
        (directory / "manifest.yaml").read_text("utf-8").replace("version: 0.6.0", "version: 0.5.0")
    )
    if skill_id == "market_landscape":
        manifest_text = manifest_text.replace("kind: core", "kind: advanced")
    else:
        manifest_text = manifest_text.replace(
            "  standard: []", "  standard:\n    - market_landscape"
        )
        manifest_text = manifest_text.replace("  deep:\n", "  deep:\n    - market_landscape\n")
    manifest = yaml.safe_load(manifest_text)
    instructions = (directory / "SKILL.md").read_text("utf-8").replace("版本：0.6.0", "版本：0.5.0")
    schemas = [
        schema_document(manifest[key]) for key in ("input_schema", "output_schema", "config_schema")
    ]
    if crlf:
        manifest_text = manifest_text.replace("\n", "\r\n")
        instructions = instructions.replace("\n", "\r\n")
    checksum = hashlib.sha256(
        manifest_text.encode()
        + b"\0"
        + instructions.encode()
        + b"\0"
        + json.dumps(schemas, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    assert checksum != registry.get(skill_id).checksum
    snapshot = {
        "id": skill_id,
        "version": "0.5.0",
        "kind": manifest["kind"],
        "manifest_checksum": checksum,
    }
    saved = SkillVersion(
        id=skill_id,
        version="0.5.0",
        manifest_checksum=checksum,
        instructions=instructions,
        metadata_json={
            "manifest": manifest,
            "input_json_schema": schemas[0],
            "output_json_schema": schemas[1],
        },
    )
    db, sessions = AsyncMock(), MagicMock()
    db.scalar.return_value = SimpleNamespace(skills_snapshot_json=[snapshot])
    db.get.return_value = saved
    sessions.return_value.__aenter__.return_value = db
    store = ResearchStore(sessions, SimpleNamespace(tenant_id=uuid4()), uuid4())
    loaded = (await store.definitions())[skill_id]
    db.get.assert_awaited_once_with(SkillVersion, (skill_id, "0.5.0"))
    assert loaded["manifest_checksum"] == checksum
    assert loaded["manifest"] == manifest
    assert loaded["instructions"] == instructions
    snapshot["manifest_checksum"] = registry.get(skill_id).checksum
    with pytest.raises(DomainError, match="skill_snapshot_invalid"):
        await store.definitions()


@pytest.mark.parametrize("mode", ["quick", "standard", "deep"])
async def test_each_mode_builds_the_market_chapter_even_without_evidence(registry, configs, mode):
    resolution = resolve(registry, Selection(mode=mode), configs)
    definitions = {
        item.id: {
            **item.model_dump(),
            "manifest": registry.get(item.id).manifest.model_dump(),
        }
        for item in resolution.skills
    }
    store = SimpleNamespace(
        artifacts=AsyncMock(return_value={}),
        claims=AsyncMock(return_value=[]),
        rows=AsyncMock(return_value=[]),
    )
    nodes = ReportingNodes(SimpleNamespace(store=store, definitions=definitions), 2)
    draft = await nodes.build_draft()
    market = [section for section in draft.sections if section.skill_id == "market_landscape"]
    assert len(market) == 1
    assert market[0].heading == "市场概况与竞争格局"
    assert market[0].status == "insufficient_evidence"


@pytest.mark.parametrize(
    "advanced", [[], ["market_landscape", "business_model", "strategic_recommendation"]]
)
async def test_old_run_selection_is_readable_without_changing_the_saved_request(advanced):
    request = {"advanced_skill_ids": advanced.copy(), "user_message": "Historical fixture"}
    row = SimpleNamespace(
        id=uuid4(),
        tenant_id=uuid4(),
        thread_id=uuid4(),
        project_id=uuid4(),
        status="failed",
        error_code="process_restarted",
        requested_at=datetime.now(UTC),
        started_at=None,
        finished_at=None,
        usage_json=None,
        request_json=request,
    )
    db = SimpleNamespace(scalar=AsyncMock(return_value=None))
    result = await RunReadRepository(db, SimpleNamespace(tenant_id=row.tenant_id)).view(row)
    assert result.selection.advanced_skill_ids == advanced
    assert request == {"advanced_skill_ids": advanced, "user_message": "Historical fixture"}
