"""Real PostgreSQL graph contracts with controlled providers; no external API calls."""

import asyncio

import pytest
from evaluation.research.datasets import generate
from evaluation.research.environment import ROOT, isolated_database
from evaluation.research.pipeline import (
    Environment,
    MeasuredModel,
    execute_pipeline,
    fee_fixture_check,
)

from app.agent.skills.registry import SkillRegistry
from app.core.config import Settings
from app.core.event_loop import database_event_loop
from tests.integration.test_report_gap_research import FEE_STATEMENT, FeeModel, FeeTools
from tests.runtime_fixtures import ControlledModel, ControlledTools

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def benchmark_settings():
    configured = Settings()
    settings = Settings(
        **{
            **configured.model_dump(),
            "llm_provider": "deepseek",
            "deepseek_api_key": "controlled-fixture",
            "deepseek3_api_key": "controlled-fixture",
        }
    )
    with isolated_database(settings) as isolated:
        yield isolated


def test_reviewer_ablation_changes_only_enabled_repair_output(benchmark_settings):
    async def exercise():
        env = Environment(
            benchmark_settings, SkillRegistry.from_directory(ROOT / "extensions/skills")
        )
        try:
            await env.open()
            case = next(case for case in generate() if case.module == "reviewer")
            predictions = []
            for variant in ("repair_disabled", "repair_enabled"):
                prediction, _, _ = await execute_pipeline(
                    case, env, MeasuredModel(FeeModel()), FeeTools(True), True, variant
                )
                checks = fee_fixture_check(
                    prediction["report_versions"][-1]["content"],
                    prediction["evidence"],
                    prediction["search_calls"],
                    FEE_STATEMENT,
                )
                assert checks["gap_search_executed"] == (variant == "repair_enabled")
                assert checks["pricing_contains_cited_fee"] == (variant == "repair_enabled")
                assert checks["fee_evidence_count"] == (1 if variant == "repair_enabled" else 0)
                predictions.append(prediction)
            assert predictions[0]["output_digest"] != predictions[1]["output_digest"]
        finally:
            await env.resources.close()

    with asyncio.Runner(loop_factory=database_event_loop) as runner:
        runner.run(exercise())


@pytest.mark.parametrize("fault", ["runtime_error", "timeout", "cancelled"])
def test_faults_resume_real_checkpoint_without_repeating_successful_calls(
    benchmark_settings, fault
):
    async def exercise():
        env = Environment(
            benchmark_settings, SkillRegistry.from_directory(ROOT / "extensions/skills")
        )
        try:
            await env.open()
            case = next(
                case
                for case in generate()
                if case.module == "recovery"
                and case.input["fault"] == fault
                and case.input["stage"] == "writer"
            )
            prediction, _, _ = await execute_pipeline(
                case,
                env,
                MeasuredModel(ControlledModel(), fault=case.input),
                ControlledTools(),
                True,
            )
            assert prediction["fault_injected"] and prediction["checkpoint_found"]
            assert prediction["recovered"] and prediction["successful_calls_before"] > 0
            assert prediction["repeated_successful_calls"] == 0
        finally:
            await env.resources.close()

    with asyncio.Runner(loop_factory=database_event_loop) as runner:
        runner.run(exercise())
