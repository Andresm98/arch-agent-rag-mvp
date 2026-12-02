"""Adaptador EmbeddingsPort para APIs de embeddings compatibles con OpenAI (OpenAI, NVIDIA)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from openai import AsyncOpenAI


class OpenAICompatibleEmbeddings:
    def __init__(
        self,
        api_key: str,
        model: str,
        dimensions: int | None = None,
        base_url: str | None = None,
        batch_size: int = 64,
        query_passage_hint: bool = False,
    ) -> None:
        """query_passage_hint: algunos modelos (NVIDIA) distinguen consulta vs. documento con `input_type`."""
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=60, max_retries=2)
        self._model = model
        self._dimensions = dimensions
        self._batch = batch_size
        self._hint = query_passage_hint

    async def embed(self, texts: Sequence[str], kind: str = "passage") -> list[list[float]]:
        vectors: list[list[float]] = []
        for i in range(0, len(texts), self._batch):
            params: dict[str, Any] = {"model": self._model, "input": list(texts[i : i + self._batch])}
            if self._dimensions:
                params["dimensions"] = self._dimensions
            if self._hint:
                params["extra_body"] = {"input_type": kind, "truncate": "END"}
            response = await self._client.embeddings.create(encoding_format="float", **params)
            vectors += [d.embedding for d in sorted(response.data, key=lambda d: d.index)]
        return vectors
