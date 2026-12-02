"""Adaptador LLMPort: Claude en Amazon Bedrock (cliente Mantle del SDK de Anthropic)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Any, TypeVar

from anthropic import AsyncAnthropicBedrockMantle, BetaFallbackState, BetaRefusalFallbackMiddleware
from pydantic import BaseModel

from astro_agent.application.ports import PlannerStep, ToolCall, ToolOutcome, ToolSpec
from astro_agent.domain.models import ChatTurn

T = TypeVar("T", bound=BaseModel)

MAX_TOKENS = 16000


class BedrockClaudeLLM:
    def __init__(
        self,
        region: str,
        model: str,
        fallback_model: str | None = None,
        planner_effort: str = "medium",
        light_effort: str = "low",
    ) -> None:
        middleware = [BetaRefusalFallbackMiddleware([{"model": fallback_model}])] if fallback_model else None
        self._client = AsyncAnthropicBedrockMantle(aws_region=region, middleware=middleware)
        self._model = model
        self.model_name = model
        self._planner_effort = planner_effort
        self._light_effort = light_effort

    def start_planning(
        self, system: str, history: Sequence[ChatTurn], question: str, tools: Sequence[ToolSpec]
    ) -> _PlannerSession:
        messages = _alternate([*history, ChatTurn("user", question)])
        return _PlannerSession(self, system, messages, tools)

    async def structured(self, system: str, prompt: str, schema: type[T]) -> T:
        response = await self._client.beta.messages.parse(
            model=self._model,
            max_tokens=MAX_TOKENS,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_format=schema,
            output_config={"effort": self._light_effort},
        )
        if response.stop_reason == "refusal" or response.parsed_output is None:
            raise RuntimeError(f"Salida estructurada no disponible (stop_reason={response.stop_reason})")
        return response.parsed_output

    async def stream_answer(self, system: str, prompt: str) -> AsyncIterator[str]:
        async with self._client.beta.messages.stream(
            model=self._model,
            max_tokens=MAX_TOKENS,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": self._planner_effort},
        ) as stream:
            async for text in stream.text_stream:
                yield text


class _PlannerSession:
    """Mantiene el historial en formato Messages API; la app solo ve PlannerStep."""

    def __init__(
        self, llm: BedrockClaudeLLM, system: str, messages: list[dict[str, Any]], tools: Sequence[ToolSpec]
    ) -> None:
        self._llm = llm
        self._system = system
        self._messages = messages
        self._tools = [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools]
        self._fallback_state = BetaFallbackState()  # fija el modelo que aceptó, por conversación

    async def next_step(self) -> PlannerStep:
        while True:
            with self._fallback_state:
                response = await self._llm._client.beta.messages.create(
                    model=self._llm._model,
                    max_tokens=MAX_TOKENS,
                    system=self._system,
                    messages=self._messages,
                    tools=self._tools,
                    output_config={"effort": self._llm._planner_effort},
                )
            if response.stop_reason == "refusal":
                return PlannerStep(refused=True)

            # El contenido (incluidos bloques de thinking) se devuelve sin modificar.
            self._messages.append({"role": "assistant", "content": response.content})
            if response.stop_reason == "pause_turn":
                continue

            calls = [ToolCall(b.id, b.name, dict(b.input)) for b in response.content if b.type == "tool_use"]
            text = "".join(b.text for b in response.content if b.type == "text")
            return PlannerStep(tool_calls=calls, text=text)

    def add_tool_outcomes(self, outcomes: Sequence[ToolOutcome]) -> None:
        # Todos los tool_result en un único mensaje de usuario.
        self._messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": o.call_id, "content": o.content, "is_error": o.is_error}
                    for o in outcomes
                ],
            }
        )

    def add_feedback(self, text: str) -> None:
        self._messages.append({"role": "user", "content": text})


def _alternate(turns: Sequence[ChatTurn]) -> list[dict[str, Any]]:
    """Garantiza alternancia user/assistant y que el primer mensaje sea del usuario."""
    out: list[dict[str, Any]] = []
    for t in turns:
        if not out and t.role != "user":
            continue
        if out and out[-1]["role"] == t.role:
            out[-1]["content"] += "\n\n" + t.content
        else:
            out.append({"role": t.role, "content": t.content})
    return out
