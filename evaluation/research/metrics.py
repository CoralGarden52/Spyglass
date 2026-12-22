"""Deterministic scorers; unknown annotations or token usage stay unknown."""

import json
import math
from statistics import mean
from typing import Any

from evaluation.research.contracts import RUBRIC, Case, Observation, ratio, validate_observations


def distribution(values: list[float]) -> dict[str, float | int | None]:
    ordered = sorted(values)
    return {
        "n": len(values),
        "mean": mean(values) if values else None,
        "p50": ordered[math.ceil(len(ordered) * 0.50) - 1] if values else None,
        "p95": ordered[math.ceil(len(ordered) * 0.95) - 1] if values else None,
    }


def _intent(cases: list[Case], observations: dict[str, Observation]) -> dict[str, Any]:
    matrix = {label: {"tp": 0, "fp": 0, "fn": 0} for label in ("greeting", "research")}
    correct = scope_correct = scope_total = 0
    for case in cases:
        row = observations.get(case.id)
        prediction = row.prediction if row and row.status == "completed" else {}
        gold = case.expected["intent"]
        predicted = prediction.get("intent")
        correct += predicted == gold
        for label, counts in matrix.items():
            counts["tp"] += gold == predicted == label
            counts["fp"] += predicted == label and gold != label
            counts["fn"] += gold == label and predicted != label
        if gold == "research":
            scope_total += 1
            required = {name.casefold() for name in case.expected.get("required_competitors", [])}
            actual = {str(name).casefold() for name in prediction.get("competitor_names", [])}
            scope_correct += (
                predicted == gold
                and prediction.get("scope_type") == case.expected["scope_type"]
                and required <= actual
            )
    f1 = [ratio(2 * c["tp"], 2 * c["tp"] + c["fp"] + c["fn"]) for c in matrix.values()]
    return {
        "intent_accuracy": ratio(correct, len(cases)),
        "macro_f1": mean(value if value is not None else 0 for value in f1),
        "scope_accuracy": ratio(scope_correct, scope_total),
        "scope_n": scope_total,
        "confusion_counts": matrix,
    }


def _skills(cases: list[Case], observations: dict[str, Observation]) -> dict[str, Any]:
    correct = 0
    for case in cases:
        row = observations.get(case.id)
        if row and row.status == "completed":
            correct += set(row.prediction.get("skills", [])) == set(case.expected["skills"])
    return {"skill_routing_accuracy": ratio(correct, len(cases)), "correct": correct}


def _search(cases: list[Case], observations: dict[str, Observation]) -> dict[str, Any]:
    precision = []
    effective = []
    pending = 0
    for case in cases:
        row = observations.get(case.id)
        if row is None or row.status == "error":
            precision.append(0.0)
            effective.append(0.0)
            continue
        results = row.prediction.get("results", [])[:5]
        if any(type(result.get("relevant")) is not bool for result in results):
            pending += 1
        else:
            precision.append(sum(result["relevant"] for result in results) / 5)
        seen: set[str] = set()
        usable = 0
        for result in results:
            url = result["url"]
            usable += result.get("usable") is True and url not in seen
            seen.add(url)
        effective.append(usable / 5)
    return {
        "precision_at_5": mean(precision) if precision else None,
        "relevance_scored_n": len(precision),
        "pending_relevance_n": pending,
        "effective_source_rate_at_5": mean(effective) if effective else None,
    }


def _claims(cases: list[Case], observations: dict[str, Observation]) -> dict[str, Any]:
    correct = covered = citations = valid = 0
    for case in cases:
        row = observations.get(case.id)
        if row is None or row.status != "completed":
            continue
        prediction = row.prediction
        correct += prediction.get("fact") == case.expected["fact"]
        refs = prediction.get("citations", [])
        covered += bool(refs)
        sources = {source["id"]: source["text"] for source in case.input["sources"]}
        for ref in refs:
            citations += 1
            quote = ref.get("quote", "")
            try:
                quoted_fact = json.loads(quote)
            except (json.JSONDecodeError, TypeError):
                quoted_fact = None
            valid += (
                prediction.get("fact") == case.expected["fact"]
                and quoted_fact == case.expected["fact"]
                and ref.get("source_id") in case.expected["source_ids"]
                and bool(quote.strip())
                and quote in sources.get(ref.get("source_id"), "")
            )
    return {
        "fact_accuracy": ratio(correct, len(cases)),
        "evidence_coverage": ratio(covered, len(cases)),
        "citation_correctness": ratio(valid, citations),
        "citation_n": citations,
        "valid_citation_n": valid,
        "task_kind": "frozen_fact_extraction",
    }


def report_quality(prediction: dict[str, Any]) -> float | None:
    rubric = prediction.get("rubric")
    if rubric is None:
        return None
    if set(rubric) != set(RUBRIC):
        raise ValueError("incomplete_rubric")
    if any(type(value) not in (int, float) or not 0 <= value <= 4 for value in rubric.values()):
        raise ValueError("rubric_score_out_of_range")
    return mean(rubric.values()) / 4


def _reports(cases: list[Case], observations: dict[str, Observation]) -> dict[str, Any]:
    scores = []
    passed = 0
    pending = 0
    for case in cases:
        row = observations.get(case.id)
        if row is None or row.status == "error":
            scores.append(0.0)
            continue
        quality = report_quality(row.prediction)
        if quality is None:
            pending += 1
            continue
        scores.append(quality)
        passed += (
            quality >= case.expected["pass_threshold"]
            and row.prediction.get("required_checks_passed") is True
            and row.prediction.get("critical_error_count") == 0
        )
    return {
        "task_success_rate": ratio(passed, len(scores)),
        "rubric_score": mean(scores) if scores else None,
        "quality_scored_n": len(scores),
        "pending_annotation_n": pending,
    }


def _pairs(cases: list[Case], rows: list[Observation], module: str) -> dict[str, Any]:
    variants = (
        ("repair_disabled", "repair_enabled")
        if module == "reviewer"
        else ("sequential", "parallel")
    )
    indexed = {(row.case_id, row.variant): row for row in rows}
    pairs = []
    for case in cases:
        a, b = (indexed.get((case.id, variant)) for variant in variants)
        if a and b and a.status != "error" and b.status != "error":
            experiment = a.prediction.get("experiment")
            if not experiment or experiment != b.prediction.get("experiment"):
                continue
            if a.execution != b.execution or a.prediction.get("models") != b.prediction.get(
                "models"
            ):
                continue
            pairs.append((a, b))
    result: dict[str, Any] = {
        "complete_pairs": len(pairs),
        "missing_or_failed_pairs": len(cases) - len(pairs),
    }
    if module == "reviewer":
        annotated = [
            (a, b)
            for a, b in pairs
            if isinstance(a.prediction.get("error_ids"), list)
            and isinstance(b.prediction.get("error_ids"), list)
        ]
        scored = [
            (a, b)
            for a, b in pairs
            if report_quality(a.prediction) is not None and report_quality(b.prediction) is not None
        ]
        fixed = total = regressions = 0
        for a, b in annotated:
            before = set(a.prediction["error_ids"])
            after = set(b.prediction["error_ids"])
            fixed += len(before - after)
            total += len(before)
            regressions += len(after - before)
        deltas = [report_quality(b.prediction) - report_quality(a.prediction) for a, b in scored]
        return {
            **result,
            "quality_scored_pairs": len(scored),
            "error_annotated_pairs": len(annotated),
            "quality_delta": mean(deltas) if deltas else None,
            "error_fix_rate": ratio(fixed, total),
            "initial_error_n": total,
            "fixed_error_n": fixed,
            "new_error_n": regressions,
        }
    equivalent = [
        (a, b)
        for a, b in pairs
        if a.prediction.get("output_digest")
        and a.prediction["output_digest"] == b.prediction.get("output_digest")
    ]
    baseline = [a.latency_ms for a, _ in equivalent]
    optimized = [b.latency_ms for _, b in equivalent]
    known = [
        (a.total_tokens, b.total_tokens)
        for a, b in equivalent
        if a.total_tokens is not None and b.total_tokens is not None
    ]
    return {
        **result,
        "equivalent_output_pairs": len(equivalent),
        "sequential_all_latency_ms": distribution([a.latency_ms for a, _ in pairs]),
        "parallel_all_latency_ms": distribution([b.latency_ms for _, b in pairs]),
        "sequential_latency_ms": distribution(baseline),
        "parallel_latency_ms": distribution(optimized),
        "latency_reduction": 1 - sum(optimized) / sum(baseline) if sum(baseline) else None,
        "token_scored_pairs": len(known),
        "sequential_total_tokens": sum(a for a, _ in known) if known else None,
        "parallel_total_tokens": sum(b for _, b in known) if known else None,
    }


def _recovery(cases: list[Case], observations: dict[str, Observation]) -> dict[str, Any]:
    success = repeats = previous = 0
    breakdown = []
    for case in cases:
        row = observations.get(case.id)
        if row and row.status == "completed":
            p = row.prediction
            success += (
                p.get("fault_injected") is True
                and p.get("checkpoint_found") is True
                and p.get("recovered") is True
            )
            repeats += p["repeated_successful_calls"]
            previous += p["successful_calls_before"]
            breakdown.append(p)
    detailed = bool(breakdown) and all("repeated_model_calls" in p for p in breakdown)
    return {
        "recovery_success_rate": ratio(success, len(cases)),
        "duplicate_successful_call_rate": ratio(repeats, previous),
        "successful_calls_before": previous,
        "repeated_successful_calls": repeats,
        "model_duplicate_call_rate": ratio(
            sum(p["repeated_model_calls"] for p in breakdown),
            sum(p["model_successful_calls_before"] for p in breakdown),
        )
        if detailed
        else None,
        "external_search_duplicate_call_rate": ratio(
            sum(p["repeated_external_search_calls"] for p in breakdown),
            sum(p["external_search_calls_before"] for p in breakdown),
        )
        if detailed
        else None,
        "repeated_tool_calls_by_name": {
            name: sum(p["repeated_tool_calls_by_name"].get(name, 0) for p in breakdown)
            for name in {name for p in breakdown for name in p["repeated_tool_calls_by_name"]}
        }
        if detailed
        else None,
    }


def score(cases: list[Case], rows: list[Observation]) -> dict[str, Any]:
    validate_observations(cases, rows)
    output = {}
    scorers = {
        "intent": _intent,
        "skills": _skills,
        "search": _search,
        "claims": _claims,
        "reports": _reports,
        "recovery": _recovery,
    }
    for module in dict.fromkeys(case.module for case in cases):
        subset = [case for case in cases if case.module == module]
        ids = {case.id for case in subset}
        observations = [row for row in rows if row.case_id in ids]
        metrics = (
            _pairs(subset, observations, module)
            if module in {"reviewer", "parallel"}
            else scorers[module](subset, {row.case_id: row for row in observations})
        )
        output[module] = {
            "selected_cases": len(subset),
            "observations": len(observations),
            "execution_kinds": sorted({row.execution for row in observations}),
            **metrics,
        }
    return output
