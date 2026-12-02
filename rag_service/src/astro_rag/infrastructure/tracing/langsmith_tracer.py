"""Adaptadores Tracer: LangSmith (si hay LANGSMITH_API_KEY) o no-op.

Trazas distribuidas: el agente envía los headers de su run actual (`langsmith-trace`, `baggage`)
y la API del RAG los usa como padre, así una pregunta es UN solo árbol en LangSmith que cruza servicios.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager, contextmanager
from typing import Any


class _NoopSpan:
    def end(self, outputs: dict[str, Any] | None = None) -> None:
        return None


class NoopTracer:
    enabled = False

    @asynccontextmanager
    async def span(self, name: str, run_type: str = "chain", inputs: dict[str, Any] | None = None) -> AsyncIterator:
        yield _NoopSpan()

    @contextmanager
    def continue_from(self, headers: Mapping[str, str]):
        yield


class _LangSmithSpan:
    def __init__(self, run: Any) -> None:
        self._run = run

    def end(self, outputs: dict[str, Any] | None = None) -> None:
        self._run.end(outputs=outputs or {})


class LangSmithTracer:
    enabled = True

    def __init__(self, project: str, service: str) -> None:
        self._project = project
        self._service = service

    @asynccontextmanager
    async def span(self, name: str, run_type: str = "chain", inputs: dict[str, Any] | None = None) -> AsyncIterator:
        from langsmith import trace

        async with trace(
            name, run_type=run_type, inputs=inputs or {}, project_name=self._project, tags=[self._service]
        ) as run:
            yield _LangSmithSpan(run)

    @contextmanager
    def continue_from(self, headers: Mapping[str, str]):
        """Usa el run del agente (headers entrantes) como padre de todo lo que ocurra dentro."""
        from langsmith import tracing_context

        parent = {k: v for k, v in headers.items() if k.lower() in ("langsmith-trace", "baggage")}
        with tracing_context(parent=parent or None, project_name=self._project):
            yield


def build_tracer(api_key: str | None, project: str, service: str):
    if not api_key:
        return NoopTracer()
    import os

    # wrap_openai y los spans solo se envían con el tracing activo.
    os.environ.setdefault("LANGSMITH_TRACING", "true")
    os.environ.setdefault("LANGSMITH_API_KEY", api_key)
    os.environ.setdefault("LANGSMITH_PROJECT", project)
    return LangSmithTracer(project, service)
