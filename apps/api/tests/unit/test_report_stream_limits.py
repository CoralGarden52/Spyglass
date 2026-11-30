import json

import httpx
import pytest

from app.agent.runtime.contracts import ModelInput
from app.infrastructure.providers.chat import ChatProvider, ProviderError


async def generate(body, content_type):
    async def handler(request):
        return httpx.Response(200, content=body, headers={"content-type": content_type})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await ChatProvider(
            client, "https://model.example", "fixture", "fixture", 1, 5
        ).generate(ModelInput(role="writer", instructions="JSON", context={}, output_schema={}))


@pytest.mark.parametrize("content_type", ["text/event-stream", "application/octet-stream"])
async def test_per_token_stream_envelopes_do_not_truncate_a_small_report(content_type):
    content = json.dumps({"report": "x" * 10000})
    body = "".join(
        "data: "
        + json.dumps({"choices": [{"delta": {"content": char}}], "metadata": "x" * 180})
        + "\n\n"
        for char in content
    ).encode()
    assert 2_000_000 < len(body) < 8_000_000
    assert (await generate(body, content_type)).data == {"report": "x" * 10000}


@pytest.mark.parametrize("kind", ["json", "stream_content", "stream_envelopes"])
async def test_model_response_and_stream_envelope_limits_remain_bounded(kind):
    if kind == "json":
        body = b" " * 2_000_001
        content_type = "application/json"
    else:
        frame = {"choices": [{"delta": {"content": "x" * 2_000_001}}]}
        if kind == "stream_envelopes":
            frame = {"metadata": "x" * 8_000_001}
        body = ("data: " + json.dumps(frame) + "\n\n").encode()
        content_type = "text/event-stream"
    with pytest.raises(ProviderError, match="response_too_large"):
        await generate(body, content_type)
