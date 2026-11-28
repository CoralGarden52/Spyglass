"""Idempotent scope recommendations before a research Run is created."""

from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.agents.prompts import INTAKE, PROMPT_VERSION, WRITING_STYLE
from app.agent.runtime.contracts import ModelInput, ModelProvider
from app.application.auth import TenantContext
from app.domain.errors import DomainError
from app.domain.research_brief import IntakeDraft, IntakeOptions, IntakeRequest, IntakeResponse
from app.infrastructure.providers.chat import ProviderError
from app.infrastructure.workspace_commands import CommandReceipt


class ResearchIntakeService:
    def __init__(self, db: AsyncSession, context: TenantContext, model: ModelProvider):
        self.db, self.context, self.model = db, context, model

    async def prepare(self, payload: IntakeRequest, key: str) -> IntakeResponse:
        receipt = CommandReceipt(self.db, self.context, "research:intake", key)
        previous = await receipt.previous(payload)
        if previous is not None:
            return IntakeResponse.model_validate(previous)
        try:
            result = await self.model.generate(
                ModelInput(
                    role="planner",
                    instructions=INTAKE + "\n" + WRITING_STYLE,
                    context={
                        "request": payload.model_dump(mode="json"),
                        "as_of_utc": datetime.now(UTC).date().isoformat(),
                    },
                    output_schema=IntakeDraft.model_json_schema(),
                    prompt_version="intake-" + PROMPT_VERSION,
                )
            )
        except ProviderError as exc:
            raise DomainError(503, str(exc), "研究范围识别失败，请重试或调整研究需求") from None
        try:
            draft = IntakeDraft.model_validate(result.data)
            # Form defaults are fixed; only the user writes supplementary context.
            draft = draft.model_copy(
                update={
                    **{
                        name: IntakeDraft.model_fields[name].default
                        for name in ("perspective", "market", "target_user", "freshness")
                    },
                    "dimensions": IntakeOptions().dimensions if draft.intent == "research" else [],
                    "extra": "",
                }
            )
            response = IntakeResponse(data=draft)
        except ValidationError:
            raise DomainError(
                502, "intake_invalid_scope", "未生成有效的研究范围和竞品建议，请调整需求后重试"
            ) from None
        await receipt.save(response)
        return response
