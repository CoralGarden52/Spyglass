import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.infrastructure.providers.chat import ProviderError
from app.infrastructure.providers.embeddings import EmbeddingProvider


def provider(client, **kwargs):
    return EmbeddingProvider(
        client, "https://embeddings.example/v1/", "test-secret", "fixture-model", **kwargs
    )


async def test_embeds_in_input_order_and_uses_openai_request():
    def handler(request):
        assert str(request.url) == "https://embeddings.example/v1/embeddings"
        assert request.headers["Authorization"] == "Bearer test-secret"
        assert json.loads(request.content) == {"model": "fixture-model", "input": ["甲", "Beta"]}
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.5] * 1024},
                    {"index": 0, "embedding": [1] * 1024},
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await provider(client).embed(["甲", "Beta"]) == [[1.0] * 1024, [0.5] * 1024]


@pytest.mark.parametrize(
    "base,key,model", [("", "key", "model"), ("url", "", "model"), ("url", "key", " ")]
)
async def test_incomplete_configuration_is_disabled_and_empty_input_is_a_noop(base, key, model):
    async with httpx.AsyncClient() as client:
        embedding = EmbeddingProvider(client, base, key, model)
        assert not embedding.enabled
        assert await embedding.embed([]) == []
        with pytest.raises(ProviderError, match="embedding_unconfigured"):
            await embedding.embed(["text"])


@pytest.mark.parametrize(
    "body,code",
    [
        ({"data": [{"embedding": [1, 2]}]}, "embedding_dimension_mismatch"),
        ({"data": []}, "embedding_count_mismatch"),
        ({"data": [{"embedding": [True] * 16}]}, "embedding_invalid_response"),
        ({"data": [{"embedding": ["1"] * 16}]}, "embedding_invalid_response"),
        ({"data": [{"index": -1, "embedding": [1] * 16}]}, "embedding_invalid_response"),
        ({"data": [{}]}, "embedding_invalid_response"),
        ({"error": "private response"}, "embedding_invalid_response"),
        ([], "embedding_invalid_response"),
    ],
)
async def test_rejects_malformed_or_wrong_dimension_vectors(body, code):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    ) as client:
        with pytest.raises(ProviderError, match=code):
            await provider(client, dimensions=16).embed(["text"])


async def test_rejects_duplicate_response_indices():
    body = {"data": [{"index": 0, "embedding": [1] * 16}] * 2}
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    ) as client:
        with pytest.raises(ProviderError, match="embedding_invalid_response"):
            await provider(client, dimensions=16).embed(["one", "two"])


@pytest.mark.parametrize(
    "raw", [b"not json", b'{"data":[{"embedding":[NaN]}]}', b'{"data":[{"embedding":[Infinity]}]}']
)
async def test_invalid_json_and_non_finite_values_are_rejected(raw):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, content=raw))
    ) as client:
        with pytest.raises(ProviderError, match="embedding_(invalid_response|dimension_mismatch)"):
            await provider(client, dimensions=1).embed(["text"])


@pytest.mark.parametrize("status", [401, 429, 500])
async def test_http_errors_do_not_leak_provider_body_or_key(status):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(status, text="test-secret private response")
        )
    ) as client:
        with pytest.raises(ProviderError, match=f"^embedding_http_{status}$"):
            await provider(client).embed(["text"])


async def test_deadline_and_transport_errors():
    async def slow(request):
        await asyncio.sleep(1)
        return httpx.Response(200)

    def broken(request):
        raise httpx.ConnectError("test-secret private transport detail")

    for handler, code in [(slow, "embedding_timeout"), (broken, "embedding_transport_error")]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(ProviderError, match=f"^{code}$"):
                await provider(client, timeout=0.01).embed(["text"])


async def test_inputs_and_batches_are_bounded():
    sizes = []

    def handler(request):
        texts = json.loads(request.content)["input"]
        assert all(len(text) <= 8192 for text in texts)
        sizes.append(len(texts))
        return httpx.Response(200, json={"data": [{"embedding": [1] * 16} for _ in texts]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert len(await provider(client, dimensions=16).embed(["x" * 10000] * 35)) == 35
    assert sizes == [32, 3]


async def test_response_body_is_bounded():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=b" " * 16_000_001)
        )
    ) as client:
        with pytest.raises(ProviderError, match="^embedding_response_too_large$"):
            await provider(client).embed(["text"])


def test_settings_defaults_dimension_bounds_and_secret_redaction(monkeypatch):
    for name in (
        "EMBEDDING_BASE_URL",
        "EMBEDDING_API_KEY",
        "EMBEDDING_MODEL",
        "EMBEDDING_DIMENSIONS",
    ):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None)
    assert settings.embedding_dimensions == 1024
    assert settings.embedding_base_url == settings.embedding_model == ""
    assert settings.embedding_api_key.get_secret_value() == ""
    assert "test-secret" not in repr(Settings(_env_file=None, embedding_api_key="test-secret"))
    for dimension in (15, 8193):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, embedding_dimensions=dimension)
