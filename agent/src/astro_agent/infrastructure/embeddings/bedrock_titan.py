"""Adaptador EmbeddingsPort: Amazon Titan Text Embeddings V2."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence

import boto3


class BedrockTitanEmbeddings:
    def __init__(self, region: str, model_id: str = "amazon.titan-embed-text-v2:0", dimensions: int = 1024) -> None:
        self._client = boto3.client("bedrock-runtime", region_name=region)
        self._model_id = model_id
        self._dimensions = dimensions
        self._sem = asyncio.Semaphore(8)

    async def embed(self, texts: Sequence[str], kind: str = "passage") -> list[list[float]]:
        return list(await asyncio.gather(*(self._embed_one(t) for t in texts)))

    async def _embed_one(self, text: str) -> list[float]:
        async with self._sem:
            return await asyncio.to_thread(self._invoke, text)

    def _invoke(self, text: str) -> list[float]:
        body = json.dumps({"inputText": text[:30000], "dimensions": self._dimensions, "normalize": True})
        response = self._client.invoke_model(modelId=self._model_id, body=body)
        return json.loads(response["body"].read())["embedding"]
