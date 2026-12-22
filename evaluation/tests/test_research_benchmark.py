"""Scoring counterexamples and frozen dataset integrity, independent of provider quality."""

import json
from collections import Counter

import pytest
from evaluation.research.adapters import controlled_extract, route_skills
from evaluation.research.cli import annotate
from evaluation.research.contracts import RUBRIC, TARGETS, Observation, digest
from evaluation.research.datasets import freeze, generate, load
from evaluation.research.environment import ROOT
from evaluation.research.metrics import distribution, report_quality, score
from evaluation.research.pipeline import comparable_report

from app.agent.skills.registry import SkillRegistry


def first(module):
    return next(case for case in generate() if case.module == module)


def observation(case, prediction, **kwargs):
    return Observation(
        case_id=case.id,
        case_hash=case.checksum,
        status="completed",
        execution="controlled_pipeline",
        prediction=prediction,
        latency_ms=100,
        **kwargs,
    )


def test_frozen_counts_integrity_and_split_groups(tmp_path):
    manifest = freeze(tmp_path)
    _, cases = load(tmp_path)
    assert Counter(case.module for case in cases) == TARGETS
    assert len(cases) == 840
    assert len({case.id for case in cases}) == 840
    for group in {case.group for case in cases}:
        assert len({case.split for case in cases if case.group == group}) == 1
    assert manifest["version"] == "spyglass-research-v1"
    with pytest.raises(FileExistsError):
        freeze(tmp_path)
    path = tmp_path / "claims.jsonl"
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="checksum"):
        load(tmp_path)


def test_independent_skill_policy_matches_all_frozen_combinations():
    registry = SkillRegistry.from_directory(ROOT / "extensions/skills")
    cases = [case for case in generate() if case.module == "skills"]
    rows = [observation(case, route_skills(registry, case.input)) for case in cases]
    assert score(cases, rows)["skills"]["correct"] == 100


def test_missing_predictions_and_invalid_variants_are_not_success():
    case = first("intent")
    assert score([case], [])["intent"]["intent_accuracy"] == 0
    with pytest.raises(ValueError, match="variant"):
        score([case], [observation(case, case.expected, variant="unexpected")])
    row = observation(case, case.expected)
    with pytest.raises(ValueError, match="duplicate"):
        score([case], [row, row])
    with pytest.raises(ValueError, match="mismatch"):
        score([case], [row.model_copy(update={"case_hash": "modified"})])


def test_claims_need_correct_fact_and_a_quote_that_contains_the_whole_fact():
    case = first("claims")
    prediction = controlled_extract(case.input)
    assert score([case], [observation(case, prediction)])["claims"]["citation_correctness"] == 1
    prediction["fact"]["value"] += 1
    result = score([case], [observation(case, prediction)])["claims"]
    assert result["fact_accuracy"] == 0 and result["citation_correctness"] == 0
    prediction = controlled_extract(case.input)
    prediction["citations"][0]["quote"] = "{"
    assert score([case], [observation(case, prediction)])["claims"]["citation_correctness"] == 0


def test_search_uses_fixed_denominator_and_requires_semantic_labels():
    case = first("search")
    results = [{"url": "https://source.example/page", "usable": True, "relevant": True}] * 2
    result = score([case], [observation(case, {"results": results})])["search"]
    assert result["precision_at_5"] == 0.4
    assert result["effective_source_rate_at_5"] == 0.2
    results[0] = {**results[0], "relevant": None}
    result = score([case], [observation(case, {"results": results})])["search"]
    assert result["precision_at_5"] is None and result["pending_relevance_n"] == 1


def test_unannotated_report_cannot_pass():
    case = first("reports")
    result = score([case], [observation(case, {"run_status": "completed"})])["reports"]
    assert result["task_success_rate"] is None and result["pending_annotation_n"] == 1
    prediction = {
        "rubric": dict.fromkeys(RUBRIC, 3),
        "required_checks_passed": True,
        "critical_error_count": 0,
    }
    assert score([case], [observation(case, prediction)])["reports"]["task_success_rate"] == 1
    prediction["critical_error_count"] = 1
    assert score([case], [observation(case, prediction)])["reports"]["task_success_rate"] == 0


@pytest.mark.parametrize("value", [-1, 5, True, float("nan"), float("inf")])
def test_invalid_rubric_scores_rejected(value):
    with pytest.raises(ValueError):
        report_quality({"rubric": {**dict.fromkeys(RUBRIC, 3), "scope": value}})


def test_parallel_only_counts_comparable_equal_outputs_and_known_tokens():
    case = first("parallel")
    prediction = {"experiment": {"config": "same"}, "models": ["fixture"], "output_digest": "same"}
    a = observation(case, prediction, variant="sequential")
    b = observation(case, prediction, variant="parallel")
    result = score([case], [a, b])["parallel"]
    assert result["equivalent_output_pairs"] == 1 and result["token_scored_pairs"] == 0
    b = b.model_copy(update={"prediction": {**prediction, "output_digest": "different"}})
    assert score([case], [a, b])["parallel"]["equivalent_output_pairs"] == 0
    b = b.model_copy(update={"prediction": {**prediction, "experiment": {"config": "other"}}})
    assert score([case], [a, b])["parallel"]["complete_pairs"] == 0


def test_reviewer_counts_regressions_separately():
    case = first("reviewer")
    common = {"experiment": {"config": "same"}, "models": ["fixture"]}
    a = observation(case, {**common, "error_ids": ["a", "b"]}, variant="repair_disabled")
    b = observation(case, {**common, "error_ids": ["b", "c"]}, variant="repair_enabled")
    result = score([case], [a, b])["reviewer"]
    assert result["error_fix_rate"] == 0.5 and result["new_error_n"] == 1
    assert result["quality_delta"] is None


def test_recovery_requires_injection_and_checkpoint():
    case = first("recovery")
    p = {
        "fault_injected": False,
        "checkpoint_found": True,
        "recovered": True,
        "successful_calls_before": 5,
        "repeated_successful_calls": 1,
    }
    result = score([case], [observation(case, p)])["recovery"]
    assert result["recovery_success_rate"] == 0 and result["duplicate_successful_call_rate"] == 0.2


def test_annotations_are_bound_to_predictions_and_do_not_mutate_raw_rows(tmp_path):
    case = first("search")
    row = observation(case, {"results": [{"url": "https://a.example", "relevant": None}]})
    item = {
        "case_id": case.id,
        "prediction_hash": digest(row.prediction),
        "annotator": "test-reviewer",
        "labels": {"relevance_by_url": {"https://a.example": True}},
    }
    path = tmp_path / "annotations.jsonl"
    path.write_text(json.dumps(item) + "\n", encoding="utf-8")
    result = annotate([row], path)
    assert result[0].prediction["results"][0]["relevant"] is True
    assert row.prediction["results"][0]["relevant"] is None
    item["prediction_hash"] = "wrong"
    path.write_text(json.dumps(item) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="mismatch"):
        annotate([row], path)


def test_nearest_rank_percentiles_and_empty_distribution():
    assert distribution([])["p95"] is None
    assert distribution(list(range(1, 31)))["p95"] == 29


def test_comparable_reports_preserve_citation_identity():
    a, b = "00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000002"
    c = "00000000-0000-0000-0000-000000000003"
    evidence = [
        {"id": a, "url": "https://a.example", "excerpt": "fact A", "category": "product"},
        {"id": b, "url": "https://b.example", "excerpt": "fact B", "category": "pricing"},
    ]
    report = {"statement": "fact A", "evidence_ids": [a]}
    original = comparable_report(report, evidence)
    assert comparable_report({**report, "evidence_ids": [b]}, evidence) != original
    renamed = [{**row, "id": c if row["id"] == a else b} for row in evidence]
    assert comparable_report({**report, "evidence_ids": [c]}, renamed) == original
