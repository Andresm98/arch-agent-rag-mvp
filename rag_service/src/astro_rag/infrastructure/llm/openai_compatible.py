"""Adaptador LLMPort del RAG: API compatible con OpenAI (OpenAI por defecto, NVIDIA, etc.)."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any, TypeVar

from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)
THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


class OpenAICompatibleLLM:
    def __init__(
        self,
        client: AsyncOpenAI,
        model: str,
        max_tokens: int = 8000,
        token_param: str = "max_completion_tokens",
        temperature: float | None = None,
        json_mode: bool = True,
    ) -> None:
        self._client = client
        self.model_name = model
        self._max_tokens = max_tokens
        self._token_param = token_param
        self._temperature = temperature
        self._json_mode = json_mode

    def _gen(self, **extra: Any) -> dict[str, Any]:
        params: dict[str, Any] = {"model": self.model_name, self._token_param: self._max_tokens, **extra}
        if self._temperature is not None:
            params["temperature"] = self._temperature
        return params

    async def structured(self, system: str, prompt: str, schema: type[T]) -> T:
        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": f"{system}\n\nResponde ÚNICAMENTE con un objeto JSON válido que cumpla este JSON Schema:\n"
                f"{json.dumps(schema.model_json_schema(), ensure_ascii=False)}",
            },
            {"role": "user", "content": prompt},
        ]
        fmt = {"response_format": {"type": "json_object"}} if self._json_mode else {}
        last_error = ""
        for _ in range(2):
            response = await self._client.chat.completions.create(messages=messages, **self._gen(**fmt))
            text = THINK_RE.sub("", response.choices[0].message.content or "").strip()
            try:
                return schema.model_validate_json(text[text.find("{") : text.rfind("}") + 1])
            except (ValidationError, ValueError) as exc:
                last_error = str(exc)
                messages += [
                    {"role": "assistant", "content": text},
                    {"role": "user", "content": f"JSON inválido: {last_error[:400]}. Devuelve solo el JSON."},
                ]
        raise RuntimeError(f"El modelo no produjo JSON válido: {last_error[:300]}")

    async def stream_text(self, system: str, prompt: str) -> AsyncIterator[str]:
        stream = await self._client.chat.completions.create(
            messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            **self._gen(stream=True),
        )
        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content
