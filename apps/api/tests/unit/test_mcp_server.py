import asyncio
import io
import json
import os
import socket
import subprocess
import sys

import httpx
import pytest

from app.agent.tools.registry import FetchArgs, SearchArgs, ToolRegistry
from app.core.config import ROOT, Settings
from app.mcp.server import MCPServer, serve


def request(method, params=None, request_id=1):
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return message


def initialize_params(version="2025-06-18"):
    return {
        "protocolVersion": version,
        "capabilities": {},
        "clientInfo": {"name": "spyglass-test", "version": "1"},
    }


async def initialized_server(client, key="fixture-search-key"):
    server = MCPServer(
        ToolRegistry(client, Settings(_env_file=None, app_env="test", deepseek3_api_key=key))
    )
    response = await server.handle(request("initialize", initialize_params()))
    assert "result" in response
    assert await server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    return server


def no_network(request):
    pytest.fail("This request must not reach HTTP transport")


@pytest.fixture
async def public_dns(monkeypatch):
    async def getaddrinfo(host, port, **kwargs):
        assert host == "fixture.example"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", getaddrinfo)


@pytest.mark.parametrize("version", ["2024-11-05", "2025-03-26", "2025-06-18", "unknown-version"])
async def test_initialize_negotiates_supported_protocol_and_requires_notification(version):
    async with httpx.AsyncClient(transport=httpx.MockTransport(no_network)) as client:
        server = MCPServer(ToolRegistry(client, Settings(_env_file=None, app_env="test")))
        assert await server.handle(request("ping", request_id="ping")) == {
            "jsonrpc": "2.0",
            "id": "ping",
            "result": {},
        }
        response = await server.handle(request("tools/list"))
        assert response["error"]["code"] == -32002
        response = await server.handle(request("initialize", initialize_params(version)))
        result = response["result"]
        assert result["protocolVersion"] == (
            "2025-06-18" if version == "unknown-version" else version
        )
        assert result["capabilities"] == {"tools": {"listChanged": False}}
        assert result["serverInfo"]["name"] == "spyglass"
        response = await server.handle(request("tools/list"))
        assert response["error"]["code"] == -32002
        await server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
        response = await server.handle(request("tools/list"))
        assert "result" in response


async def test_list_exposes_only_stateless_tools_with_registry_schemas():
    async with httpx.AsyncClient(transport=httpx.MockTransport(no_network)) as client:
        server = await initialized_server(client)
        response = await server.handle(request("tools/list"))
    tools = {tool["name"]: tool for tool in response["result"]["tools"]}
    assert set(tools) == {"deepseek_search", "web_fetch"}
    assert tools["deepseek_search"]["inputSchema"] == SearchArgs.model_json_schema()
    assert tools["web_fetch"]["inputSchema"] == FetchArgs.model_json_schema()
    schema = tools["deepseek_search"]["inputSchema"]
    assert schema["required"] == ["query"]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["query"]["type"] == "string"
    assert schema["properties"]["count"] == {
        "default": 5,
        "minimum": 1,
        "maximum": 20,
        "title": "Count",
        "type": "integer",
    }
    assert schema["properties"]["need_content"]["type"] == "boolean"
    assert tools["web_fetch"]["inputSchema"]["required"] == ["url"]


@pytest.mark.parametrize("options", [{}, {"count": 20, "need_content": True}])
async def test_search_call_uses_real_registry_and_mock_http(public_dns, options):
    seen = []

    def handler(req):
        seen.append(req)
        assert req.method == "POST"
        assert str(req.url) == "https://api.deepseek.com/v1/tools/search"
        assert req.headers["Authorization"] == "Bearer fixture-search-key"
        assert (
            json.loads(req.content)
            == {"query": "竞品 pricing", "count": 5, "need_content": False} | options
        )
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "url": "https://fixture.example/pricing",
                        "title": "Fixture pricing",
                        "summary": "Summary fixture",
                        "content": "Full fixture" if options else "",
                        "date": "2026-11-28T00:00:00Z",
                        "rerank_score": 2.4,
                        "authority": 4,
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        server = await initialized_server(client)
        response = await server.handle(
            request(
                "tools/call",
                {
                    "name": "deepseek_search",
                    "arguments": {"query": "竞品 pricing"} | options,
                },
                request_id="search-1",
            )
        )
    assert response["id"] == "search-1"
    assert response["result"]["isError"] is False
    content = response["result"]["content"][0]
    assert content["type"] == "text"
    rows = json.loads(content["text"])
    assert rows[0]["excerpt"] == ("Full fixture" if options else "Summary fixture")
    assert rows[0]["search_result"]["source_confidence"] == 0.86
    assert len(seen) == 1


async def test_fetch_call_uses_real_safe_fetcher_robots_and_pinned_ip(public_dns):
    paths = []

    def handler(req):
        paths.append(req.url.path)
        assert req.url.host == "93.184.216.34"
        assert req.headers["Host"] == "fixture.example"
        assert req.extensions["sni_hostname"] == "fixture.example"
        if req.url.path == "/robots.txt":
            return httpx.Response(
                200, text="User-agent: *\nAllow: /", headers={"content-type": "text/plain"}
            )
        return httpx.Response(
            200,
            text="<h1>竞品资料</h1><script>hidden()</script><p>Public body</p>",
            headers={"content-type": "text/html"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        server = await initialized_server(client)
        response = await server.handle(
            request(
                "tools/call",
                {
                    "name": "web_fetch",
                    "arguments": {"url": "https://fixture.example/page"},
                },
            )
        )
    assert paths == ["/robots.txt", "/page"]
    assert json.loads(response["result"]["content"][0]["text"]) == [
        {
            "url": "https://fixture.example/page",
            "text": "竞品资料\nPublic body",
        }
    ]


async def test_missing_search_key_returns_explicit_error_without_network():
    async with httpx.AsyncClient(transport=httpx.MockTransport(no_network)) as client:
        server = await initialized_server(client, key="")
        response = await server.handle(
            request(
                "tools/call",
                {
                    "name": "deepseek_search",
                    "arguments": {"query": "fixture"},
                },
            )
        )
    assert response["error"] == {"code": -32000, "message": "DEEPSEEK3_API_KEY is not configured"}


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://10.0.0.1/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[fc00::1]/",
        "file:///etc/passwd",
        "http://fixture.example:8080/",
        "https://user:pass@fixture.example/",
    ],
)
async def test_ssrf_addresses_and_unsafe_urls_are_rejected_without_http(url):
    async with httpx.AsyncClient(transport=httpx.MockTransport(no_network)) as client:
        server = await initialized_server(client)
        response = await server.handle(
            request(
                "tools/call",
                {
                    "name": "web_fetch",
                    "arguments": {"url": url},
                },
            )
        )
    assert response["error"] == {"code": -32000, "message": "URL rejected by SafeFetcher"}


async def test_dns_resolving_to_private_address_is_rejected(monkeypatch):
    async def private_dns(host, port, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1", port))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", private_dns)
    async with httpx.AsyncClient(transport=httpx.MockTransport(no_network)) as client:
        server = await initialized_server(client)
        response = await server.handle(
            request(
                "tools/call",
                {
                    "name": "web_fetch",
                    "arguments": {"url": "https://private.example/"},
                },
            )
        )
    assert response["error"]["message"] == "URL rejected by SafeFetcher"


@pytest.mark.parametrize("deny_robots", [True, False])
async def test_robots_and_private_redirect_protection_remain_active(public_dns, deny_robots):
    paths = []

    def handler(req):
        paths.append(req.url.path)
        if req.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\n" + ("Disallow: /" if deny_robots else "Allow: /"),
                headers={"content-type": "text/plain"},
            )
        return httpx.Response(302, headers={"location": "http://127.0.0.1/private"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        server = await initialized_server(client)
        response = await server.handle(
            request(
                "tools/call",
                {
                    "name": "web_fetch",
                    "arguments": {"url": "https://fixture.example/page"},
                },
            )
        )
    assert paths == (["/robots.txt"] if deny_robots else ["/robots.txt", "/page"])
    assert response["error"]["message"] == (
        "URL denied by robots.txt" if deny_robots else "URL rejected by SafeFetcher"
    )


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"query": " "},
        {"query": "x" * 129},
        {"query": 7},
        {"query": "x", "count": 0},
        {"query": "x", "count": 21},
        {"query": "x", "count": True},
        {"query": "x", "count": "5"},
        {"query": "x", "count": 1.5},
        {"query": "x", "need_content": "true"},
        {"query": "x", "tenant_id": "private"},
        [],
    ],
)
async def test_invalid_tool_arguments_return_rpc_error_without_echo_or_network(arguments):
    async with httpx.AsyncClient(transport=httpx.MockTransport(no_network)) as client:
        server = await initialized_server(client)
        response = await server.handle(
            request(
                "tools/call",
                {
                    "name": "deepseek_search",
                    "arguments": arguments,
                },
            )
        )
    assert response["error"]["code"] == -32602
    assert "private" not in json.dumps(response)


@pytest.mark.parametrize(
    "name", ["bocha_search", "evidence_search", "knowledge_retrieval", "unknown"]
)
async def test_unexposed_tools_are_rejected(name):
    async with httpx.AsyncClient(transport=httpx.MockTransport(no_network)) as client:
        server = await initialized_server(client)
        response = await server.handle(request("tools/call", {"name": name, "arguments": {}}))
    assert response["error"] == {"code": -32602, "message": "Unknown tool"}


async def test_nested_search_output_is_redacted_without_changing_upstream_input(public_dns):
    private = (
        "fixture-search-key sk-fixture-secret Bearer fixture-bearer "
        "access_token=fixture-token test@example.com"
    )

    def handler(req):
        assert json.loads(req.content)["query"] == "fixture-search-key test@example.com"
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "url": "https://fixture.example/page?token=fixture-signed#private-fragment",
                        "site_icon": "https://fixture.example/icon?signature=fixture-signature",
                        "title": private,
                        "summary": private,
                        "snippet": private,
                        "content": private,
                        "site_name": private,
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        server = await initialized_server(client)
        response = await server.handle(
            request(
                "tools/call",
                {
                    "name": "deepseek_search",
                    "arguments": {"query": "fixture-search-key test@example.com"},
                },
            )
        )
    assert "result" in response
    encoded = json.dumps(response)
    for secret in (
        "fixture-search-key",
        "sk-fixture-secret",
        "fixture-bearer",
        "fixture-token",
        "test@example.com",
        "fixture-signed",
        "private-fragment",
        "fixture-signature",
    ):
        assert secret not in encoded
    assert "[redacted]" in encoded and "[email]" in encoded


@pytest.mark.parametrize("failure", ["status", "timeout", "unexpected"])
async def test_error_boundary_does_not_leak_provider_body_or_exception(failure):
    secret = "fixture-search-key sk-secret test@example.com"

    def handler(req):
        if failure == "status":
            return httpx.Response(401, json={"error": secret})
        if failure == "timeout":
            raise httpx.ReadTimeout(secret)
        raise RuntimeError(secret)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        server = await initialized_server(client)
        response = await server.handle(
            request(
                "tools/call",
                {
                    "name": "deepseek_search",
                    "arguments": {"query": "fixture"},
                },
            )
        )
    assert response["error"]["code"] == (-32603 if failure == "unexpected" else -32000)
    assert "fixture-search-key" not in json.dumps(response)
    assert "Traceback" not in json.dumps(response)


async def test_stdio_framing_parse_errors_notifications_and_recovery():
    messages = [
        "{broken-json",
        "[]",
        json.dumps(request("ping", {"x": float("nan")})),
        json.dumps(request("ping", request_id=None)),
        json.dumps(request("initialize", initialize_params())),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/unknown"}),
        json.dumps({"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "web_fetch"}}),
        json.dumps(request("tools/list", request_id=0)),
        json.dumps(request("unknown", request_id="unknown")),
        json.dumps(request("ping", [], request_id=8)),
        json.dumps(request("ping", request_id=9)),
    ]
    stdout = io.StringIO()
    async with httpx.AsyncClient(transport=httpx.MockTransport(no_network)) as client:
        server = MCPServer(ToolRegistry(client, Settings(_env_file=None, app_env="test")))
        await serve(server, io.StringIO("\n".join(messages) + "\n"), stdout)
    responses = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert len(responses) == 9
    assert [item["error"]["code"] for item in responses[:4]] == [-32700, -32600, -32700, -32600]
    assert responses[5]["id"] == 0 and len(responses[5]["result"]["tools"]) == 2
    assert responses[6]["error"]["code"] == -32601
    assert responses[7]["error"]["code"] == -32602
    assert responses[8] == {"jsonrpc": "2.0", "id": 9, "result": {}}


def test_entrypoint_subprocess_works_outside_repo_without_database_or_key(tmp_path):
    messages = [
        request("initialize", initialize_params()),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        request("tools/list", request_id=2),
        request("tools/call", {"name": "deepseek_search", "arguments": {"query": "fixture"}}, 3),
        request("tools/call", {"name": "web_fetch", "arguments": {"url": "http://127.0.0.1/"}}, 4),
        request("ping", request_id=5),
    ]
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "run_mcp.py")],
        cwd=tmp_path,
        input="".join(json.dumps(message) + "\n" for message in messages),
        capture_output=True,
        encoding="utf-8",
        timeout=15,
        check=False,
        env={
            **os.environ,
            "APP_ENV": "test",
            "DEEPSEEK3_API_KEY": "",
            "DATABASE_URL": "not-a-database-url",
            "REDIS_URL": "not-a-redis-url",
        },
    )
    assert result.returncode == 0 and result.stderr == ""
    responses = [json.loads(line) for line in result.stdout.splitlines()]
    assert [response["id"] for response in responses] == [1, 2, 3, 4, 5]
    assert len(responses[1]["result"]["tools"]) == 2
    assert responses[2]["error"]["message"] == "DEEPSEEK3_API_KEY is not configured"
    assert responses[3]["error"]["message"] == "URL rejected by SafeFetcher"
    assert responses[4]["result"] == {}
