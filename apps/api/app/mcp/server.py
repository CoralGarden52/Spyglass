"""Minimal newline-delimited MCP stdio transport; stdout is protocol-only."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
from io import TextIOWrapper
from typing import Any, TextIO, cast
from urllib.parse import urlsplit, urlunsplit

import httpx
from pydantic import BaseModel, SecretStr, ValidationError

from app.agent.tools.registry import FetchArgs, SearchArgs, ToolRegistry
from app.core.config import Settings
from app.infrastructure.event_store import public_model_content
from app.infrastructure.providers.chat import ProviderError

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
TOOL_DESCRIPTIONS = {
    "deepseek_search": "Search public sources with DeepSeek Search. Requires DEEPSEEK3_API_KEY.",
    "web_fetch": "Read a public webpage with SSRF, redirect, size and robots.txt protections.",
}
TOOL_SCHEMAS: dict[str, type[BaseModel]] = {"deepseek_search": SearchArgs, "web_fetch": FetchArgs}
EMAIL_PATTERN = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")


class RPCError(Exception):
    def __init__(self, code: int, message: str):
        self.code, self.message = code, message
        super().__init__(message)


class MCPServer:
    def __init__(self, registry: ToolRegistry):
        self.registry = registry
        self.initializing = False
        self.ready = False
        self.secrets = tuple(
            value.get_secret_value()
            for name in type(registry.settings).model_fields
            if isinstance(value := getattr(registry.settings, name), SecretStr)
            and value.get_secret_value()
        )

    def public_result(self, value: Any) -> Any:
        """Redact the output copy, leaving tool inputs and source data intact."""
        if isinstance(value, str):
            for secret in sorted(self.secrets, key=len, reverse=True):
                value = value.replace(secret, "[redacted]")
            return EMAIL_PATTERN.sub("[email]", public_model_content(value))
        if isinstance(value, list):
            return [self.public_result(item) for item in value]
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                if key in {"url", "site_icon"} and isinstance(item, str):
                    # Match public_arguments' policy for signed URLs and URL credentials.
                    parsed = urlsplit(item)
                    item = urlunsplit((parsed.scheme, parsed.hostname or "", parsed.path, "", ""))
                result[key] = self.public_result(item)
            return result
        return value

    async def handle(self, message: object) -> dict[str, Any] | None:
        if (
            not isinstance(message, dict)
            or message.get("jsonrpc") != "2.0"
            or not isinstance(message.get("method"), str)
            or ("id" in message and type(message["id"]) not in {str, int})
        ):
            return self.error(None, -32600, "Invalid Request")
        if "id" not in message:
            if message["method"] == "notifications/initialized" and self.initializing:
                self.ready = True
            return None
        request_id = message["id"]
        try:
            params = message.get("params", {})
            if not isinstance(params, dict):
                raise RPCError(-32602, "Params must be an object")
            result = await self.dispatch(message["method"], params)
            return {"jsonrpc": "2.0", "id": request_id, "result": result}
        except RPCError as exc:
            return self.error(request_id, exc.code, exc.message)
        except Exception:
            # Protocol boundary: never expose exception text, input values or traceback.
            return self.error(request_id, -32603, "Internal error")

    async def dispatch(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "ping":
            return {}
        if method == "initialize":
            if self.initializing:
                raise RPCError(-32600, "Server is already initialized")
            if (
                not isinstance(params.get("protocolVersion"), str)
                or not isinstance(params.get("capabilities"), dict)
                or not isinstance(params.get("clientInfo"), dict)
                or not isinstance(params["clientInfo"].get("name"), str)
                or not isinstance(params["clientInfo"].get("version"), str)
            ):
                raise RPCError(-32602, "Invalid initialize params")
            version = params["protocolVersion"]
            self.initializing = True
            return {
                "protocolVersion": version
                if version in PROTOCOL_VERSIONS
                else PROTOCOL_VERSIONS[0],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "spyglass", "version": "0.0.1"},
            }
        if method not in {"tools/list", "tools/call"}:
            raise RPCError(-32601, "Method not found")
        if not self.ready:
            raise RPCError(-32002, "Server is not initialized")
        if method == "tools/list":
            return {
                "tools": [
                    {
                        "name": name,
                        "description": TOOL_DESCRIPTIONS[name],
                        "inputSchema": schema.model_json_schema(),
                    }
                    for name, schema in TOOL_SCHEMAS.items()
                ]
            }
        name, arguments = params.get("name"), params.get("arguments", {})
        if not isinstance(name, str) or name not in TOOL_SCHEMAS:
            raise RPCError(-32602, "Unknown tool")
        if not isinstance(arguments, dict):
            raise RPCError(-32602, "Tool arguments must be an object")
        try:
            # Strict JSON types and the same bounds/schema as the internal tools.
            parsed = TOOL_SCHEMAS[name].model_validate(arguments, strict=True)
        except ValidationError:
            raise RPCError(-32602, "Invalid tool arguments") from None
        try:
            rows = await self.registry.execute(
                name, parsed.model_dump(), allowed=list(TOOL_SCHEMAS)
            )
        except ProviderError as exc:
            if str(exc) == "search_unconfigured":
                raise RPCError(-32000, "DEEPSEEK3_API_KEY is not configured") from None
            raise RPCError(-32000, "Search provider request failed") from None
        except ValueError as exc:
            if str(exc) in {"unsafe_url", "unsafe_address"}:
                raise RPCError(-32000, "URL rejected by SafeFetcher") from None
            if str(exc) == "robots_disallowed":
                raise RPCError(-32000, "URL denied by robots.txt") from None
            raise RPCError(-32000, "Webpage request failed") from None
        except (httpx.HTTPError, TimeoutError):
            raise RPCError(-32000, "Tool request failed") from None
        return {
            "content": [
                {"type": "text", "text": json.dumps(self.public_result(rows), ensure_ascii=False)}
            ],
            "isError": False,
        }

    @staticmethod
    def error(request_id: str | int | None, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def reject_constant(value: str) -> None:
    raise ValueError("Non-finite JSON number")


async def serve(server: MCPServer, stdin: TextIO, stdout: TextIO) -> None:
    while line := await asyncio.to_thread(stdin.readline):
        response: dict[str, Any] | None
        try:
            message = json.loads(line, parse_constant=reject_constant)
        except ValueError:
            response = server.error(None, -32700, "Parse error")
        else:
            response = await server.handle(message)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False, allow_nan=False) + "\n")
            stdout.flush()


async def run() -> None:
    settings = Settings()
    async with httpx.AsyncClient(timeout=30, follow_redirects=False, trust_env=False) as client:
        await serve(MCPServer(ToolRegistry(client, settings)), sys.stdin, sys.stdout)


def main() -> None:
    cast(TextIOWrapper, sys.stdin).reconfigure(encoding="utf-8")
    cast(TextIOWrapper, sys.stdout).reconfigure(encoding="utf-8", newline="\n")
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        return
    except Exception:
        print("Spyglass MCP server failed; check local configuration.", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
