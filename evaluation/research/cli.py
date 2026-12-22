"""Versioned datasets, real execution, explicit annotations and reproducible scoring."""

import argparse
import asyncio
import hashlib
import json
import platform
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

from app.agent.skills.registry import SkillRegistry
from app.agent.tools.registry import ToolRegistry
from app.core.config import Settings
from app.core.event_loop import database_event_loop
from app.domain.errors import DomainError
from app.infrastructure.providers.chat import ChatProvider, ProviderError
from app.infrastructure.search_admission import RedisSearchAdmission
from evaluation.research.adapters import execute_simple
from evaluation.research.contracts import TARGETS, Observation, digest
from evaluation.research.datasets import freeze, load
from evaluation.research.environment import ROOT, isolated_database
from evaluation.research.metrics import report_quality, score
from evaluation.research.pipeline import (
    Environment,
    MeasuredModel,
    execute_pipeline,
    fee_fixture_check,
)

DEFAULT_DATA = ROOT / "evaluation/data/research-v1"


def save_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_summary(output, metadata, cases, observations):
    result = {
        "metadata": metadata,
        "scorer_sha256": hashlib.sha256(
            Path(__file__).with_name("metrics.py").read_bytes()
        ).hexdigest(),
        "metrics": score(cases, observations),
    }
    save_json(output / "summary.json", result)
    lines = [
        "# Spyglass Research Benchmark",
        "",
        f"Mode: {metadata['mode']}",
        "",
        f"Executed cases: {len(cases)}; observations: {len(observations)}",
        "",
        "Scores describe the executed subset. Null values have not been measured/annotated.",
        "",
        "| Module | Metric | Value |",
        "| --- | --- | --- |",
    ]
    for module, values in result["metrics"].items():
        for key, value in values.items():
            lines.append(f"| {module} | {key} | {json.dumps(value, ensure_ascii=False)} |")
    (output / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


async def run_cases(settings, args, cases, metadata):
    from tests.integration.test_report_gap_research import FEE_STATEMENT, FeeModel, FeeTools
    from tests.runtime_fixtures import ControlledModel, ControlledTools

    controlled = args.mode == "controlled"
    env = Environment(settings, SkillRegistry.from_directory(ROOT / "extensions/skills"))
    observations = []
    try:
        await env.open()
        async with httpx.AsyncClient() as client:
            provider = ChatProvider(
                client,
                settings.active_model_base_url,
                settings.active_model_key.get_secret_value(),
                settings.active_model_name,
                settings.llm_max_concurrency,
                settings.llm_request_timeout_seconds,
                role_budgets=settings.llm_role_max_tokens,
                thinking=None
                if settings.llm_thinking == "provider_default"
                else settings.llm_thinking,
            )
            admission = RedisSearchAdmission(
                env.resources.redis,
                settings.rate_limit_namespace,
                settings.deepseek3_api_key.get_secret_value(),
            )
            live_tools = ToolRegistry(client, settings, search_admission=admission)
            for index, case in enumerate(cases):
                variants = {
                    "parallel": ["sequential", "parallel"],
                    "reviewer": ["repair_disabled", "repair_enabled"],
                }.get(case.module, ["default"])
                if case.module in {"parallel", "reviewer"} and index % 2:
                    variants.reverse()
                for variant in variants:
                    base = (
                        FeeModel()
                        if controlled and case.module in {"reports", "reviewer"}
                        else (ControlledModel() if controlled else provider)
                    )
                    tools = (
                        FeeTools(True)
                        if controlled and case.module in {"reports", "reviewer"}
                        else (ControlledTools() if controlled else live_tools)
                    )
                    model = MeasuredModel(
                        base,
                        1 if variant == "sequential" else 3,
                        case.input if case.module == "recovery" else None,
                    )
                    started = time.perf_counter()
                    print(f"{case.id} {variant} {args.mode}", flush=True)
                    try:
                        if case.module in {"reports", "reviewer", "parallel", "recovery"}:
                            prediction, elapsed, run_id = await execute_pipeline(
                                case, env, model, tools, controlled, variant
                            )
                        else:
                            prediction = await execute_simple(
                                case.module, case.input, env, model, tools, controlled
                            )
                            elapsed, run_id = (time.perf_counter() - started) * 1000, None
                        prediction["experiment"] = {
                            "case_hash": case.checksum,
                            "configuration": metadata["configuration"],
                            "comparison": "repair_budget_0_vs_configured"
                            if case.module == "reviewer"
                            else "provider_capacity_1_vs_3"
                            if case.module == "parallel"
                            else "single",
                        }
                        prediction["models"] = sorted(model.models)
                        execution = (
                            "production_rule"
                            if case.module == "skills"
                            else (
                                "controlled_pipeline"
                                if controlled
                                else "live_search"
                                if case.module == "search"
                                else "live_model"
                            )
                        )
                        failed = (
                            bool(prediction.get("run_error_code"))
                            if case.module == "reviewer"
                            else (prediction.get("run_status", "completed") != "completed")
                        )
                        row = Observation(
                            case_id=case.id,
                            case_hash=case.checksum,
                            variant=variant,
                            status="error" if failed else "completed",
                            execution=execution,
                            prediction=prediction,
                            latency_ms=elapsed,
                            total_tokens=model.tokens(),
                            run_id=run_id,
                            error_code=prediction.get("run_error_code") or "pipeline_incomplete"
                            if failed
                            else None,
                        )
                        new_rows = [row]
                        if case.module == "reviewer":
                            versions = prediction["report_versions"]
                            content = versions[-1]["content"]
                            annotated = {
                                **prediction,
                                "selected_report": content,
                                "selected_version": versions[-1]["version"],
                            }
                            if controlled:
                                checks = fee_fixture_check(
                                    content,
                                    prediction["evidence"],
                                    prediction["search_calls"],
                                    FEE_STATEMENT,
                                )
                                annotated["fixture_checks"] = checks
                                annotated["error_ids"] = (
                                    [] if checks["pricing_contains_cited_fee"] else ["missing_fee"]
                                )
                                annotated["annotation_kind"] = "controlled_fixture_exact_fact"
                            new_rows = [row.model_copy(update={"prediction": annotated})]
                    except Exception as exc:
                        # Persist only an error type/code, never provider bodies or credentials.
                        error_code = (
                            exc.code
                            if isinstance(exc, DomainError)
                            else (
                                str(exc) if isinstance(exc, ProviderError) else type(exc).__name__
                            )
                        )
                        new_rows = [
                            Observation(
                                case_id=case.id,
                                case_hash=case.checksum,
                                variant=variant,
                                status="error",
                                execution="controlled_pipeline" if controlled else "live_model",
                                latency_ms=(time.perf_counter() - started) * 1000,
                                error_code=error_code,
                                total_tokens=model.tokens(),
                            )
                        ]
                        print(f"  error={error_code}", flush=True)
                    with (args.output / "observations.jsonl").open("a", encoding="utf-8") as stream:
                        for row in new_rows:
                            stream.write(row.model_dump_json() + "\n")
                    observations.extend(new_rows)
                    write_summary(args.output, metadata, cases, observations)
    finally:
        await env.resources.close()
    return observations


def annotate(rows, path):
    indexed = {(row.case_id, row.variant): row for row in rows}
    seen = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        key = item["case_id"], item.get("variant", "default")
        if key in seen:
            raise ValueError("duplicate_annotation")
        seen.add(key)
        row = indexed[key]
        if item["prediction_hash"] != digest(row.prediction) or not item["annotator"].strip():
            raise ValueError("annotation_prediction_mismatch")
        allowed = {
            "rubric",
            "error_ids",
            "required_checks_passed",
            "critical_error_count",
            "relevance_by_url",
        }
        if not set(item["labels"]) <= allowed:
            raise ValueError("invalid_annotation_fields")
        labels = dict(item["labels"])
        if "rubric" in labels and report_quality(labels) is None:
            raise ValueError("missing_rubric_annotation")
        if (
            "required_checks_passed" in labels
            and type(labels["required_checks_passed"]) is not bool
        ):
            raise ValueError("invalid_required_checks_annotation")
        if "critical_error_count" in labels and (
            type(labels["critical_error_count"]) is not int or labels["critical_error_count"] < 0
        ):
            raise ValueError("invalid_critical_error_annotation")
        if "error_ids" in labels and (
            not isinstance(labels["error_ids"], list)
            or any(not isinstance(item, str) or not item.strip() for item in labels["error_ids"])
            or len(labels["error_ids"]) != len(set(labels["error_ids"]))
        ):
            raise ValueError("invalid_error_ids_annotation")
        if "relevance_by_url" in labels:
            by_url = labels.pop("relevance_by_url")
            results = row.prediction["results"]
            if set(by_url) != {r["url"] for r in results} or any(
                type(v) is not bool for v in by_url.values()
            ):
                raise ValueError("incomplete_relevance_annotation")
            labels["results"] = [{**r, "relevant": by_url[r["url"]]} for r in results]
        indexed[key] = row.model_copy(
            update={"prediction": {**row.prediction, **labels, "annotator": item["annotator"]}}
        )
    return list(indexed.values())


def annotation_template(output, cases, rows):
    indexed = {case.id: case for case in cases}
    path = output / "annotations.template.jsonl"
    if path.exists():
        raise FileExistsError("annotation_template_already_exists")
    items = []
    for row in rows:
        module = indexed[row.case_id].module
        if module not in {"search", "reports", "reviewer"} or row.status == "error":
            continue
        labels = (
            {"relevance_by_url": {hit["url"]: None for hit in row.prediction["results"]}}
            if (module == "search")
            else {
                "rubric": dict.fromkeys(
                    (
                        "scope",
                        "completeness",
                        "grounding",
                        "comparison",
                        "actionability",
                        "clarity",
                    ),
                    None,
                ),
                "required_checks_passed": None,
                "critical_error_count": None,
            }
        )
        if module == "reviewer":
            labels["error_ids"] = None
        items.append(
            {
                "case_id": row.case_id,
                "variant": row.variant,
                "prediction_hash": digest(row.prediction),
                "annotator": "",
                "criteria": indexed[row.case_id].expected,
                "labels": labels,
            }
        )
    path.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items), encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=["freeze", "validate", "run", "score", "annotation-template"]
    )
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--mode", choices=["controlled", "live"], default="controlled")
    parser.add_argument("--modules", nargs="+", choices=list(TARGETS), default=list(TARGETS))
    parser.add_argument(
        "--limit", type=int, default=1, help="Cases per module; 0 means full dataset"
    )
    parser.add_argument("--case-id", action="append", default=[])
    parser.add_argument("--split", choices=["dev", "test", "all"], default="all")
    parser.add_argument(
        "--output", type=Path, default=ROOT / ".artifacts/research-benchmark/latest"
    )
    parser.add_argument("--annotations", type=Path)
    args = parser.parse_args()
    if args.limit < 0:
        parser.error("--limit must be nonnegative")
    if args.command == "freeze":
        freeze(args.dataset)
        print(f"Frozen dataset: {args.dataset}")
        return
    manifest, all_cases = load(args.dataset)
    if args.command == "validate":
        print(
            json.dumps(
                {
                    "version": manifest["version"],
                    "cases": len(all_cases),
                    "targets": manifest["targets"],
                }
            )
        )
        return
    if args.command in {"score", "annotation-template"}:
        cases = [
            type(all_cases[0]).model_validate_json(line)
            for line in (args.output / "cases.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        rows = [
            Observation.model_validate_json(line)
            for line in (args.output / "observations.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        metadata = json.loads((args.output / "metadata.json").read_text(encoding="utf-8"))
        frozen = {case.id: case.checksum for case in all_cases}
        if metadata["dataset"] != manifest or any(
            case.checksum != frozen.get(case.id) for case in cases
        ):
            raise ValueError("scoring_dataset_mismatch")
        if args.command == "annotation-template":
            annotation_template(args.output, cases, rows)
            return
        if args.annotations:
            rows = annotate(rows, args.annotations)
            metadata["annotation_sha256"] = hashlib.sha256(
                args.annotations.read_bytes()
            ).hexdigest()
        write_summary(args.output, metadata, cases, rows)
        return
    if (args.output / "metadata.json").exists():
        parser.error("output already exists; choose a new directory")
    selected = []
    for module in args.modules:
        subset = [
            c
            for c in all_cases
            if c.module == module
            and (args.split == "all" or c.split == args.split)
            and (not args.case_id or c.id in args.case_id)
        ]
        selected.extend(subset[: args.limit] if args.limit else subset)
    if not selected:
        parser.error("no matching cases")
    args.output.mkdir(parents=True, exist_ok=True)
    settings = Settings()
    configuration = {
        "model": settings.active_model_name,
        "thinking": settings.llm_thinking,
        "role_budgets": settings.llm_role_max_tokens,
        "repairs": settings.research_max_repairs,
        "source_sha256": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((ROOT / "apps/api/app").rglob("*.py"))
        },
        "benchmark_source_sha256": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((ROOT / "evaluation/research").glob("*.py"))
        },
        "skill_checksums": {
            d.manifest.id: d.checksum
            for d in SkillRegistry.from_directory(ROOT / "extensions/skills").all()
        },
    }
    metadata = {
        "schema_version": 1,
        "created_at": datetime.now(UTC).isoformat(),
        "mode": args.mode,
        "dataset": manifest,
        "configuration": digest(configuration),
        "runtime": configuration,
        "python": platform.python_version(),
        "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT)
        .decode()
        .strip(),
        "boundaries": [
            "Disposable PostgreSQL database; real Redis; no application background workers",
            "Controlled providers validate contracts, not real-world report quality",
            "Reviewer ablation uses separate runs with repair budget 0/configured; "
            "model randomness remains",
            "Parallel pairs compare model provider capacity 1/3 with equivalent report outputs",
        ],
    }
    save_json(args.output / "metadata.json", metadata)
    (args.output / "cases.jsonl").write_text(
        "".join(c.model_dump_json() + "\n" for c in selected), encoding="utf-8"
    )
    # Resume's configuration gate is satisfied with explicit non-network fixture credentials.
    if args.mode == "controlled":
        settings = Settings(
            **{
                **settings.model_dump(),
                "llm_provider": "deepseek",
                "deepseek_api_key": "controlled-fixture",
                "deepseek3_api_key": "controlled-fixture",
            }
        )
    with (
        isolated_database(settings) as isolated,
        asyncio.Runner(loop_factory=database_event_loop) as runner,
    ):
        rows = runner.run(run_cases(isolated, args, selected, metadata))
    print(f"Saved {len(rows)} observations: {args.output / 'summary.md'}", flush=True)
    if any(row.status == "error" for row in rows):
        raise SystemExit(1)
