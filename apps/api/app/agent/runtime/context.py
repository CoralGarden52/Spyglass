from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from pydantic import BaseModel
from pydantic import ValidationError as ModelValidationError

from app.agent.agents.prompts import BRIEF_POLICY, WRITING_STYLE
from app.agent.hooks import ACTIVE_NODE, HookPoint, HookRegistry, payload_summary
from app.agent.runtime.contracts import ModelInput, ModelProvider, Role
from app.agent.runtime.evidence_context import (
    EvidenceContextBudgetError,
    evidence_context,
    review_reference_queries,
)
from app.agent.runtime.model_stream import generate_streamed
from app.agent.skills.contracts import SCHEMAS
from app.agent.tools.registry import ToolRegistry
from app.infrastructure.providers.chat import ProviderError
from app.infrastructure.research_store import ResearchStore, digest

if TYPE_CHECKING:
    from app.infrastructure.knowledge_store import KnowledgeStore


class NodeContext:
    def __init__(
        self,
        store: ResearchStore,
        model: ModelProvider,
        tools: ToolRegistry,
        definitions: dict[str, dict[str, Any]],
        research_brief: dict[str, Any] | None = None,
        *,
        knowledge: KnowledgeStore | None = None,
        hooks: HookRegistry | None = None,
    ):
        self.store, self.model, self.tools, self.definitions = store, model, tools, definitions
        self.knowledge = knowledge
        self.hooks = hooks if hooks is not None else HookRegistry()
        self.research_brief = research_brief
        self.resuming = False

    async def emit_hook(
        self,
        point: HookPoint,
        *,
        role: Role | None = None,
        tool: str | None = None,
        status: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        if not self.hooks.has_hooks(point):
            return
        await self.hooks.emit(
            point,
            {
                "run_id": str(self.store.run_id),
                "tenant_id": str(self.store.context.tenant_id),
                "node": ACTIVE_NODE.get(),
                "role": role,
                "tool": tool,
                "status": status,
                "payload": payload if payload is not None else {},
            },
        )

    async def call(
        self,
        role: Role,
        instructions: str,
        context: dict[str, Any],
        schema: type[BaseModel] | dict[str, Any],
        version: str = "research-v1",
    ) -> dict[str, Any]:
        context = {"as_of_utc": datetime.now(UTC).date().isoformat(), **context}
        if self.research_brief is not None:
            context = {**context, "research_brief": self.research_brief}
            instructions += "\n" + BRIEF_POLICY
        if isinstance(context.get("untrusted_evidence"), list):
            try:
                context = {
                    **context,
                    "untrusted_evidence": evidence_context(
                        context["untrusted_evidence"],
                        role,
                        query=self._evidence_query(role, context),
                        reference_queries=review_reference_queries(context["report"])
                        if role == "reviewer" and isinstance(context.get("report"), dict)
                        else None,
                    ),
                }
            except EvidenceContextBudgetError as exc:
                raise ProviderError(str(exc)) from exc
        document = schema.model_json_schema() if isinstance(schema, type) else schema
        started = datetime.now(UTC)
        call_id = uuid4()
        input_summary = {
            "output_schema": document.get("title"),
            "context_fields": list(context),
            "item_counts": {
                key: len(value) for key, value in context.items() if isinstance(value, (list, dict))
            },
        }
        call = ModelInput(
            role=role,
            instructions=instructions + "\n" + WRITING_STYLE,
            context=context,
            output_schema=document,
            prompt_version=version,
        )
        model, usage, output_hash, error = None, None, None, None
        try:
            await self.emit_hook("before_model", role=role, payload=payload_summary(context))
            await self.store.events.emit(
                "model.started",
                {
                    "call_id": str(call_id),
                    "role": role,
                    "prompt_version": version,
                    "output_schema": document.get("title"),
                    "input_summary": input_summary,
                    "estimated_max_tokens": call.max_tokens,
                },
            )
            reply = await generate_streamed(self.model, call, self.store.events, call_id)
            model, usage = reply.model, reply.usage
            Draft202012Validator(document, format_checker=FormatChecker()).validate(reply.data)
            validate_fact_policy(reply.data)
            contract = (
                schema if isinstance(schema, type) else SCHEMAS.get(document.get("title", ""))
            )
            if contract is not None and contract.model_json_schema() == document:
                contract.model_validate(reply.data)
            output_hash = digest(reply.data)
            return reply.data
        except (ValidationError, ModelValidationError) as exc:
            import re

            path = (
                exc.json_path if isinstance(exc, ValidationError) else str(exc.errors()[0]["loc"])
            )
            if (
                isinstance(exc, ValidationError)
                and exc.validator == "additionalProperties"
                and isinstance(exc.instance, dict)
                and isinstance(exc.schema, dict)
            ):
                extra = set(exc.instance) - set(exc.schema.get("properties", {}))
                path += ".extra_" + "_".join(sorted(extra))
            error = "schema_error:" + re.sub(r"[^A-Za-z0-9_.$\[\]]", "_", path)[:65]
            raise ProviderError(error) from None
        except ProviderError as exc:
            error = str(exc)
            model = getattr(exc, "model", None) or model
            usage = getattr(exc, "usage", None) or usage
            raise
        except asyncio.CancelledError:
            error = "cancelled"
            raise
        finally:
            await self.store.audit(
                call_id=call_id,
                kind="model",
                name=role,
                prompt_version=version,
                input_hash=digest(context),
                input_summary_json=input_summary,
                output_hash=output_hash,
                model=model,
                usage_json=usage,
                status="failed" if error else "completed",
                error_code=error,
                started_at=started,
                ended_at=datetime.now(UTC),
            )
            await self.emit_hook(
                "after_model",
                role=role,
                status=(
                    "cancelled"
                    if error == "cancelled"
                    else "completed"
                    if output_hash is not None
                    else "failed"
                ),
                payload={"output_hash": output_hash},
            )

    def _evidence_query(self, role: Role, context: dict[str, Any]) -> str:
        plan = context.get("plan", {})
        brief = context.get("research_brief", {})
        request = context.get("request", {})
        parts = []
        if role == "analyst":
            skill_id = context.get("skill_id", "")
            skill = self.definitions.get(skill_id)
            if skill is not None:
                parts.append(skill["manifest"]["name"])
            parts.extend([skill_id, context.get("skill_input", {}).get("user_request", "")])
        elif role in {"collector", "normalizer"}:
            parts.append(plan.get("scope", ""))
        else:
            parts.append(request if isinstance(request, str) else request.get("user_message", ""))
        names = [
            name for source in (context, plan, brief) for name in source.get("competitor_names", [])
        ]
        if not names:
            names = sorted(
                {
                    name
                    for row in context["untrusted_evidence"]
                    if (name := (row.get("locator") or {}).get("competitor_name"))
                }
            )
        parts.extend(names)
        parts.extend(brief.get(key, "") for key in ("subject", "domain", "extra"))
        parts.extend(brief.get("dimensions", []))
        repair = context.get("repair_issues", context.get("repair")) or []
        issues = repair.get("issues", []) if isinstance(repair, dict) else repair
        for issue in issues:
            gap = issue.get("search_gap")
            if gap is not None:
                parts.extend([gap["competitor_name"], gap["missing_information"]])
        return " ".join(dict.fromkeys(part.strip() for part in parts if part.strip()))

    async def tool(
        self,
        name: str,
        args: dict[str, Any],
        skill_id: str,
        *,
        idempotency_key: str | None = None,
    ) -> list[dict[str, Any]]:
        started = datetime.now(UTC)
        result, error = None, None
        call_id = await self.store.events.start_tool(name, args, idempotency_key=idempotency_key)
        if call_id is None:
            return []
        try:
            await self.emit_hook("before_tool", tool=name, payload=payload_summary(args))
            result = await self.tools.execute(
                name,
                args,
                self.definitions[skill_id]["allowed_tools"],
                await self.store.evidence() if name == "evidence_search" else None,
                **(
                    {"tenant_id": self.store.context.tenant_id}
                    if name == "knowledge_retrieval"
                    else {}
                ),
            )
            return result
        except asyncio.CancelledError:
            error = "cancelled"
            raise
        except Exception as exc:
            error = str(exc) if isinstance(exc, ProviderError) else "tool_rejected"
            raise ProviderError(error) from None
        finally:
            await self.store.events.finish_tool(
                call_id, name, len(result) if result is not None else None, error
            )
            await self.store.audit(
                kind="tool",
                name=name,
                prompt_version=None,
                input_hash=digest(args),
                output_hash=digest(result) if result is not None else None,
                model=None,
                usage_json=None,
                status="failed" if error else "completed",
                error_code=error,
                started_at=started,
                ended_at=datetime.now(UTC),
            )
            await self.emit_hook(
                "after_tool",
                tool=name,
                status="cancelled" if error == "cancelled" else "failed" if error else "completed",
                payload={"result_count": len(result) if result is not None else None},
            )


def empty_analysis(schema: dict[str, Any], reason: str) -> dict[str, Any]:
    value: dict[str, Any] = {
        "schema_version": 1,
        "status": "insufficient_evidence",
        "limitations": [reason],
    }
    for key, field in schema.get("properties", {}).items():
        if key not in value and field.get("type") == "array":
            value[key] = [reason] if key == "sampling_bias" else []
    Draft202012Validator(schema).validate(value)
    return value


def validate_fact_policy(value: Any) -> None:
    """Version-independent grounding/safety floor, including historical schemas."""
    if isinstance(value, dict):
        if value.get("evidence_status") in {"supported", "partial"} and not value.get(
            "evidence_ids"
        ):
            raise ProviderError("missing_evidence")
        if value.get("amount") is not None:
            import re

            if (
                not re.fullmatch("[A-Z]{3}", str(value.get("currency", "")))
                or not str(value.get("billing_unit") or "").strip()
            ):
                raise ProviderError("schema_error")
        for child in value.values():
            validate_fact_policy(child)
    elif isinstance(value, list):
        for child in value:
            validate_fact_policy(child)
