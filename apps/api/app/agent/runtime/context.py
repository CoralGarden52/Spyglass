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

    @classmethod
    def _strip_model_notes(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return {
                k: cls._strip_model_notes(v)
                for k, v in value.items()
                if not (isinstance(k, str) and k.startswith("extra_") and k.endswith("_note"))
            }
        if isinstance(value, list):
            return [cls._strip_model_notes(item) for item in value]
        return value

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
        repairable_codes = {"model_invalid_json", "schema_error", "missing_evidence"}

        def merge_usage(extra: dict[str, int] | None) -> dict[str, int] | None:
            if not extra:
                return usage
            if not usage:
                return dict(extra)
            return {k: usage.get(k, 0) + extra.get(k, 0) for k in set(usage) | set(extra)}

        def format_validation_error(exc: ValidationError | ModelValidationError) -> tuple[str, str]:
            import re

            path = (
                exc.json_path if isinstance(exc, ValidationError) else str(exc.errors()[0]["loc"])
            )
            detail = exc.message if isinstance(exc, ValidationError) else exc.errors()[0]["msg"]
            if (
                isinstance(exc, ValidationError)
                and exc.validator == "additionalProperties"
                and isinstance(exc.instance, dict)
                and isinstance(exc.schema, dict)
            ):
                extra = set(exc.instance) - set(exc.schema.get("properties", {}))
                path += ".extra_" + "_".join(sorted(extra))
                detail = f"Remove undeclared fields: {', '.join(sorted(extra))}"
            code = "schema_error:" + re.sub(r"[^A-Za-z0-9_.$\[\]]", "_", path)[:65]
            return code, f"{code} ({detail})"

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
            current_call = call
            for attempt in range(2):
                try:
                    reply = await generate_streamed(
                        self.model, current_call, self.store.events, call_id
                    )
                    model = reply.model
                    usage = merge_usage(reply.usage)
                    cleaned_data = self._strip_model_notes(reply.data)
                    Draft202012Validator(document, format_checker=FormatChecker()).validate(
                        cleaned_data
                    )
                    validate_fact_policy(cleaned_data)
                    contract = (
                        schema
                        if isinstance(schema, type)
                        else SCHEMAS.get(document.get("title", ""))
                    )
                    if contract is not None and contract.model_json_schema() == document:
                        contract.model_validate(cleaned_data)
                    output_hash = digest(cleaned_data)
                    return cleaned_data if isinstance(cleaned_data, dict) else reply.data
                except (ValidationError, ModelValidationError) as exc:
                    code, hint = format_validation_error(exc)
                    if attempt == 0:
                        current_call = call.model_copy(
                            update={"context": {**context, "_schema_repair_feedback": hint}}
                        )
                        continue
                    error = code
                    raise ProviderError(error, model=model, usage=usage) from None
                except ProviderError as exc:
                    code = str(exc)
                    model = getattr(exc, "model", None) or model
                    usage = merge_usage(getattr(exc, "usage", None))
                    if attempt == 0 and (
                        code in repairable_codes
                        or (role == "writer" and code == "model_output_truncated")
                    ):
                        hint = (
                            "Previous output exceeded max_tokens and was truncated! Output a MUCH "
                            "more compact JSON: keep each section's narrative to 0-1 short "
                            "sentence (<=100 chars), set competitive_assessment=null, and keep "
                            "actions concise."
                            if code == "model_output_truncated"
                            else (
                                f"Previous output failed validation ({code}). "
                                "Return valid JSON matching the exact schema, with "
                                "non-empty evidence_ids for supported/partial claims and "
                                "3-letter uppercase currency + billing_unit for prices."
                            )
                        )
                        current_call = call.model_copy(
                            update={"context": {**context, "_schema_repair_feedback": hint}}
                        )
                        continue
                    error = code
                    raise ProviderError(error, model=model, usage=usage) from None
            raise ProviderError("schema_error:unexpected_retry_exit")
        except ProviderError:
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
        skill_hints = {
            "pricing_analysis": (
                "pricing plans price fee cost free pro team enterprise US$ CNY USD ¥ $ "
                "标准版 专业版 旗舰版 Plus Business per member 人/月 席/月 美元 人民币 "
                "月付 年付 套餐 价格 定价 收费 免费 商业版 企业版 额度 席位"
            ),
            "user_sentiment": (
                "review reviews rating pros cons feedback complaints Reddit Hacker News "
                "知乎 小红书 口碑 评价 反馈 缺点 优点 体验 吐槽"
            ),
            "product_capability": (
                "features capabilities integration workflow API documentation "
                "功能 特性 工作流 集成 文档 能力 架构"
            ),
            "market_landscape": (
                "market landscape competitors positioning alternatives trends "
                "市场 竞争 格局 定位 替代 趋势"
            ),
        }
        if role == "analyst":
            skill_id = context.get("skill_id", "")
            skill = self.definitions.get(skill_id)
            if skill is not None:
                parts.append(skill["manifest"]["name"])
            parts.extend(
                [
                    skill_id,
                    skill_hints.get(skill_id, ""),
                    context.get("skill_input", {}).get("user_request", ""),
                ]
            )
        elif role == "writer" and context.get("skill_id"):
            skill_id = str(context["skill_id"])
            skill = self.definitions.get(skill_id)
            if skill is not None:
                parts.append(skill["manifest"]["name"])
            parts.extend(
                [
                    skill_id,
                    skill_hints.get(skill_id, ""),
                    str(context.get("section_title", "")),
                    str(request.get("user_message", "")),
                ]
            )
        elif role == "normalizer":
            parts.extend([plan.get("scope", ""), skill_hints["user_sentiment"]])
        elif role == "collector":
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
