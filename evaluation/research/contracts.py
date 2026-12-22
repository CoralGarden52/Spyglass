"""Persist inputs, labels and observations separately to prevent label leakage."""

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

Module = Literal[
    "intent", "skills", "search", "claims", "reports", "reviewer", "parallel", "recovery"
]
TARGETS: dict[str, int] = {
    "intent": 200,
    "skills": 100,
    "search": 100,
    "claims": 300,
    "reports": 50,
    "reviewer": 30,
    "parallel": 30,
    "recovery": 30,
}
RUBRIC = ("scope", "completeness", "grounding", "comparison", "actionability", "clarity")


def digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    id: str = Field(min_length=1)
    module: Module
    group: str = Field(min_length=1)
    split: Literal["dev", "test"]
    provenance: Literal["authored_template", "controlled_fact", "research_task", "fault_injection"]
    input: dict[str, Any]
    expected: dict[str, Any]

    @property
    def checksum(self) -> str:
        return digest(self.model_dump(mode="json"))


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    case_id: str
    case_hash: str
    variant: str = "default"
    status: Literal["completed", "error", "unscored"]
    execution: Literal[
        "production_rule", "live_model", "live_search", "controlled_pipeline", "imported"
    ]
    prediction: dict[str, Any] = Field(default_factory=dict)
    latency_ms: FiniteFloat = Field(ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    error_code: str | None = None
    run_id: str | None = None


def validate_observations(cases: list[Case], rows: list[Observation]) -> None:
    indexed = {case.id: case for case in cases}
    if len(indexed) != len(cases):
        raise ValueError("duplicate_case_id")
    keys: set[tuple[str, str]] = set()
    for row in rows:
        if row.case_id not in indexed or row.case_hash != indexed[row.case_id].checksum:
            raise ValueError("observation_dataset_mismatch")
        module = indexed[row.case_id].module
        variants = (
            {"repair_disabled", "repair_enabled"}
            if module == "reviewer"
            else ({"sequential", "parallel"} if module == "parallel" else {"default"})
        )
        if row.variant not in variants:
            raise ValueError("invalid_observation_variant")
        key = row.case_id, row.variant
        if key in keys:
            raise ValueError("duplicate_observation")
        keys.add(key)


def ratio(numerator: int | float, denominator: int | float) -> float | None:
    return numerator / denominator if denominator else None
