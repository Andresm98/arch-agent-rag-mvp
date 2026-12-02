"""Adaptador LLMPort para cualquier API compatible con OpenAI Chat Completions.

Se usa con OpenAI (por defecto) y con NVIDIA build.nvidia.com: solo cambian base_url y parámetros.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Sequence
from typing import Any, TypeVar

from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError

from astro_agent.application.ports import PlannerStep, ToolCall, ToolOutcome, ToolSpec
from astro_agent.domain.models import ChatTurn

T = TypeVar("T", bound=BaseModel)

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


class OpenAICompatibleLLM:
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str | None = None,
        max_tokens: int = 8000,
        temperature: float | None = None,
        token_param: str = "max_completion_tokens",
        json_mode: bool = True,
        light_model: str | None = None,
        traced: bool = False,
    ) -> None:
        """
        token_param: OpenAI usa `max_completion_tokens` (obligatorio en modelos de razonamiento);
                     algunos proveedores compatibles solo aceptan `max_tokens`.
        temperature: None = la del modelo (los modelos de razonamiento no admiten otra).
        json_mode:   usa response_format=json_object en `structured` si el proveedor lo soporta.
        light_model: modelo más pequeño para tareas acotadas (`structured`: result check, memoria,
                     metadatos). Planner y síntesis usan `model`.
        """
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=180, max_retries=2)
        if traced:  # cada llamada al LLM queda en LangSmith (tokens, latencia, prompts)
            from langsmith.wrappers import wrap_openai

            self._client = wrap_openai(self._client)
        self._model = model
        self._light_model = light_model or model
        self.model_name = model if self._light_model == model else f"{model} (+ {self._light_model})"
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._token_param = token_param
        self._json_mode = json_mode

    def _gen(self, model: str | None = None, **extra: Any) -> dict[str, Any]:
        params: dict[str, Any] = {"model": model or self._model, self._token_param: self._max_tokens, **extra}
        if self._temperature is not None:
            params["temperature"] = self._temperature
        return params

    def start_planning(
        self, system: str, history: Sequence[ChatTurn], question: str, tools: Sequence[ToolSpec]
    ) -> _PlannerSession:
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        messages += [{"role": t.role, "content": t.content} for t in history]
        messages.append({"role": "user", "content": question})
        return _PlannerSession(self, messages, tools)

    async def structured(self, system: str, prompt: str, schema: type[T]) -> T:
        """JSON validado con Pydantic. Portable entre modelos: no depende de modos JSON propietarios."""
        instructions = (
            f"{system}\n\nResponde ÚNICAMENTE con un objeto JSON válido (sin texto adicional ni markdown) "
            f"que cumpla este JSON Schema:\n{json.dumps(schema.model_json_schema(), ensure_ascii=False)}"
        )
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": instructions},
            {"role": "user", "content": prompt},
        ]
        last_error = ""
        for _ in range(2):
            fmt = {"response_format": {"type": "json_object"}} if self._json_mode else {}
            text = await self._complete(messages, model=self._light_model, **fmt)
            try:
                return schema.model_validate_json(_extract_json(text))
            except (ValidationError, ValueError) as exc:
                last_error = str(exc)
                messages += [
                    {"role": "assistant", "content": text},
                    {"role": "user", "content": f"JSON inválido: {last_error[:500]}. Devuelve solo el JSON corregido."},
                ]
        raise RuntimeError(f"El modelo no produjo JSON válido: {last_error[:300]}")

    async def stream_answer(self, system: str, prompt: str) -> AsyncIterator[str]:
        stream = await self._client.chat.completions.create(
            messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            **self._gen(stream=True),
        )
        in_think = False
        async for chunk in stream:
            if not chunk.choices:
                continue
            text = chunk.choices[0].delta.content or ""
            # Algunos modelos razonadores emiten <think>…</think> dentro del contenido: no se muestra.
            while text:
                if in_think:
                    end = text.find("</think>")
                    if end < 0:
                        text = ""
                    else:
                        in_think, text = False, text[end + len("</think>") :]
                else:
                    start = text.find("<think>")
                    if start < 0:
                        yield text
                        text = ""
                    else:
                        if start:
                            yield text[:start]
                        in_think, text = True, text[start + len("<think>") :]

    async def _complete(self, messages: list[dict[str, Any]], model: str | None = None, **kwargs: Any) -> str:
        response = await self._client.chat.completions.create(messages=messages, **self._gen(model, **kwargs))
        return THINK_RE.sub("", response.choices[0].message.content or "").strip()


class _PlannerSession:
    def __init__(self, llm: OpenAICompatibleLLM, messages: list[dict[str, Any]], tools: Sequence[ToolSpec]) -> None:
        self._llm = llm
        self._messages = messages
        self._tools = [
            {
                "type": "function",
                "function": {"name": t.name, "description": t.description, "parameters": t.input_schema},
            }
            for t in tools
        ]

    async def next_step(self) -> PlannerStep:
        response = await self._llm._client.chat.completions.create(
            messages=self._messages, **self._llm._gen(tools=self._tools, tool_choice="auto")
        )
        choice = response.choices[0]
        if choice.finish_reason == "content_filter":
            return PlannerStep(refused=True)

        msg = choice.message
        text = THINK_RE.sub("", msg.content or "").strip()
        calls = [
            ToolCall(id=tc.id, name=tc.function.name, arguments=_parse_args(tc.function.arguments))
            for tc in msg.tool_calls or []
        ]
        assistant: dict[str, Any] = {"role": "assistant", "content": text}
        if msg.tool_calls:
            assistant["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in msg.tool_calls
            ]
        self._messages.append(assistant)
        return PlannerStep(tool_calls=calls, text=text)

    def add_tool_outcomes(self, outcomes: Sequence[ToolOutcome]) -> None:
        for o in outcomes:
            content = f"ERROR: {o.content}" if o.is_error else o.content
            self._messages.append({"role": "tool", "tool_call_id": o.call_id, "content": content})

    def add_feedback(self, text: str) -> None:
        self._messages.append({"role": "user", "content": text})


def _parse_args(raw: str | None) -> dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        return {}


def _extract_json(text: str) -> str:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("No se encontró un objeto JSON en la respuesta")
    return text[start : end + 1]
