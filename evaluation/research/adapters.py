"""Call production interfaces without exposing frozen expected answers to providers."""

import json
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from app.agent.runtime.contracts import ModelInput
from app.agent.skills.contracts import SCHEMAS
from app.agent.skills.models import Selection, SkillView
from app.agent.skills.resolver import resolve
from app.application.research_intake import ResearchIntakeService
from app.domain.research_brief import IntakeRequest


class FrozenFact(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product: str
    attribute: str
    value: int


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str
    quote: str


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fact: FrozenFact
    citations: list[Citation]


def route_skills(registry, data: dict[str, Any]) -> dict[str, Any]:
    configs = {}
    for definition in registry.all():
        m = definition.manifest
        configs[m.id] = SkillView(
            id=m.id,
            name=m.name,
            description=m.description,
            kind=m.kind,
            version=m.version,
            manifest_checksum=definition.checksum,
            is_system_required=m.kind == "core",
            enabled=m.id not in data["disabled_advanced"],
            revision=0,
            config_version=m.version,
            config=SCHEMAS[m.config_schema]().model_dump(),
            allowed_tools=list(m.allowed_tools),
            applies_to=list(m.applies_to),
            requires=list(m.requires),
            dimensions=list(m.dimensions),
        )
    resolution = resolve(registry, Selection.model_validate(data["selection"]), configs)
    return {
        "skills": [item.id for item in resolution.skills],
        "snapshots": [item.model_dump(mode="json") for item in resolution.skills],
    }


def controlled_extract(data: dict[str, Any]) -> dict[str, Any]:
    for source in data["sources"]:
        fact = json.loads(source["text"])
        if fact["product"] == data["product"] and fact["attribute"] == data["attribute"]:
            return {
                "fact": fact,
                "citations": [{"source_id": source["id"], "quote": source["text"]}],
            }
    raise ValueError("controlled_source_missing")


async def execute_simple(module, data, env, model, tools, controlled):
    if module == "skills":
        return route_skills(env.registry, data)
    if module == "intent":
        async with env.resources.sessions() as db:
            reply = await ResearchIntakeService(db, env.context, model).prepare(
                IntakeRequest.model_validate(data), str(uuid4())
            )
            return reply.data.model_dump(mode="json")
    if module == "claims":
        if controlled:
            return controlled_extract(data)
        reply = await model.generate(
            ModelInput(
                role="analyst",
                instructions="Extract the requested fact. Cite exact source text. "
                "Distinguish the product, attribute and monthly versus annual billing.",
                context=data,
                output_schema=Extraction.model_json_schema(),
                prompt_version="research-benchmark-fact-v1",
                max_tokens=1200,
            )
        )
        return Extraction.model_validate(reply.data).model_dump(mode="json")
    if module == "search":
        rows = await tools.execute(
            "deepseek_search",
            {
                "query": data["query"],
                "count": 5,
                "need_content": True,
            },
            ["deepseek_search"],
        )
        results = []
        for row in rows[:5]:
            url = row["url"]
            parsed = urlsplit(url)
            usable = (
                parsed.scheme in {"http", "https"}
                and bool(parsed.hostname)
                and bool(str(row.get("excerpt", "")).strip())
            )
            results.append({**row, "usable": usable, "relevant": None})
        return {
            "query": data["query"],
            "results": results,
            "annotation_status": "pending_relevance",
        }
    raise ValueError("not_a_simple_module")
