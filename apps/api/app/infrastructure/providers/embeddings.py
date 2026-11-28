"""Bounded OpenAI-compatible embeddings adapter."""

import asyncio
import json
import math
from typing import Any

import httpx

from app.infrastructure.providers.chat import ProviderError, bounded_body

_BATCH_SIZE = 32
_MAX_TEXT_CHARACTERS = 8192


class EmbeddingProvider:
    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        key: str,
        model: str,
        dimensions: int = 1024,
        timeout: float = 30,
    ):
        self.client = client
        self.base_url = base_url.strip().rstrip("/")
        self.key, self.model = key.strip(), model.strip()
        self.dimensions, self.timeout = dimensions, timeout

    @property
    def enabled(self) -> bool:
        return bool(self.base_url and self.key and self.model)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if not self.enabled:
            raise ProviderError("embedding_unconfigured")
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _BATCH_SIZE):
            batch = [text[:_MAX_TEXT_CHARACTERS] for text in texts[start : start + _BATCH_SIZE]]
            try:
                async with asyncio.timeout(self.timeout):
                    async with self.client.stream(
                        "POST",
                        self.base_url + "/embeddings",
                        headers={"Authorization": "Bearer " + self.key},
                        json={"model": self.model, "input": batch},
                    ) as response:
                        if response.status_code != 200:
                            raise ProviderError("embedding_http_" + str(response.status_code))
                        # Bound each response, including providers returning oversized vectors.
                        body = await bounded_body(response, limit=16_000_000)
                vectors.extend(self._vectors(json.loads(body), len(batch)))
            except ProviderError as exc:
                if str(exc) == "response_too_large":
                    raise ProviderError("embedding_response_too_large") from None
                raise
            except (TimeoutError, httpx.TimeoutException):
                raise ProviderError("embedding_timeout") from None
            except httpx.HTTPError:
                raise ProviderError("embedding_transport_error") from None
            except (ValueError, TypeError, KeyError, OverflowError):
                raise ProviderError("embedding_invalid_response") from None
        return vectors

    def _vectors(self, body: Any, count: int) -> list[list[float]]:
        if not isinstance(body, dict) or not isinstance(body.get("data"), list):
            raise ProviderError("embedding_invalid_response")
        if len(body["data"]) != count:
            raise ProviderError("embedding_count_mismatch")
        indexed: dict[int, list[float]] = {}
        for position, item in enumerate(body["data"]):
            if not isinstance(item, dict):
                raise ProviderError("embedding_invalid_response")
            index = item.get("index", position)
            vector = item["embedding"]
            if type(index) is not int or not 0 <= index < count or index in indexed:
                raise ProviderError("embedding_invalid_response")
            if not isinstance(vector, list):
                raise ProviderError("embedding_invalid_response")
            if len(vector) != self.dimensions:
                raise ProviderError("embedding_dimension_mismatch")
            if any(type(value) not in (int, float) or not math.isfinite(value) for value in vector):
                raise ProviderError("embedding_invalid_response")
            indexed[index] = [float(value) for value in vector]
        return [indexed[index] for index in range(count)]
