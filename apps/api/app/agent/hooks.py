"""Optional, bounded observers for the research runtime lifecycle."""

import asyncio
import logging
from collections.abc import Callable, Coroutine, Mapping
from contextvars import ContextVar
from types import MappingProxyType
from typing import Any, Literal

HookPoint = Literal[
    "run_started",
    "run_finished",
    "before_node",
    "after_node",
    "before_model",
    "after_model",
    "before_tool",
    "after_tool",
]
HookContext = Mapping[str, Any]
Hook = Callable[[HookContext], Coroutine[Any, Any, None]]
ACTIVE_NODE: ContextVar[str | None] = ContextVar("hook_active_node", default=None)
logger = logging.getLogger(__name__)


def _readonly(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _readonly(child) for key, child in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_readonly(child) for child in value)
    return value


def payload_summary(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Expose shape and counts, never prompt, tool argument or response values."""
    return {
        "fields": list(payload),
        "item_counts": {
            key: len(value) for key, value in payload.items() if isinstance(value, (list, dict))
        },
    }


def _consume_result(task: asyncio.Task[None]) -> None:
    if not task.cancelled():
        task.exception()


class HookRegistry:
    def __init__(self, *, timeout_seconds: float = 1):
        if timeout_seconds <= 0:
            raise ValueError("hook_timeout_must_be_positive")
        self.timeout_seconds = timeout_seconds
        self._hooks: dict[HookPoint, list[tuple[str, Hook]]] = {}

    def register(self, point: HookPoint, hook: Hook, *, name: str | None = None) -> None:
        self._hooks.setdefault(point, []).append(
            (name if name is not None else getattr(hook, "__qualname__", type(hook).__name__), hook)
        )

    def has_hooks(self, point: HookPoint) -> bool:
        return bool(self._hooks.get(point))

    async def emit(self, point: HookPoint, context: HookContext) -> None:
        hooks = tuple(self._hooks.get(point, ()))
        if not hooks:
            return
        readonly = _readonly(
            {
                "schema_version": 1,
                "node": None,
                "role": None,
                "tool": None,
                "payload": {},
                **context,
                "point": point,
            }
        )
        for name, hook in hooks:
            try:
                task = asyncio.create_task(hook(readonly))
                try:
                    done, _ = await asyncio.wait({task}, timeout=self.timeout_seconds)
                except asyncio.CancelledError:
                    task.cancel()
                    task.add_done_callback(_consume_result)
                    raise
                if not done:
                    task.cancel()
                    task.add_done_callback(_consume_result)
                    logger.warning("hook_timed_out point=%s name=%s", point, name)
                    continue
                try:
                    task.result()
                except asyncio.CancelledError:
                    logger.warning("hook_failed point=%s name=%s error=CancelledError", point, name)
            except Exception as exc:
                # Exception messages may contain credentials or private provider payloads.
                logger.warning(
                    "hook_failed point=%s name=%s error=%s", point, name, type(exc).__name__
                )
