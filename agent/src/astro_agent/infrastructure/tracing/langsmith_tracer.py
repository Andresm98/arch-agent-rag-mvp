"""Adaptadores Tracer del agente: LangSmith (si hay LANGSMITH_API_KEY) o no-op.

`propagation_headers()` exporta el run actual (`langsmith-trace` + `baggage`) para que el servicio RAG
cuelgue sus spans del mismo árbol: una pregunta = una traza que cruza agente → RAG.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any


class _NoopSpan:
    def end(self, outputs: dict[str, Any] | None = None) -> None:
        return None


class NoopTracer:
    enabled = False

    @asynccontextmanager
    async def span(
        self,
        name: str,
        run_type: str = "chain",
        inputs: dict[str, Any] | None = None,
        *,
        run_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> AsyncIterator:
        yield _NoopSpan()

    def propagation_headers(self) -> dict[str, str]:
        return {}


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
    async def span(
        self,
        name: str,
        run_type: str = "chain",
        inputs: dict[str, Any] | None = None,
        *,
        run_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> AsyncIterator:
        from langsmith import trace

        async with trace(
            name,
            run_type=run_type,
            inputs=inputs or {},
            project_name=self._project,
            tags=[self._service, *([f"channel:{metadata['channel']}"] if metadata and metadata.get("channel") else [])],
            metadata=metadata or {},
            run_id=run_id,
        ) as run:
            yield _LangSmithSpan(run)

    def propagation_headers(self) -> dict[str, str]:
        from langsmith.run_helpers import get_current_run_tree

        run = get_current_run_tree()
        return run.to_headers() if run else {}


def build_tracer(api_key: str | None, project: str, service: str):
    if not api_key:
        return NoopTracer()
    # LangGraph traza cada nodo automáticamente en LangSmith cuando el tracing está activo.
    os.environ.setdefault("LANGSMITH_TRACING", "true")
    os.environ.setdefault("LANGSMITH_API_KEY", api_key)
    os.environ.setdefault("LANGSMITH_PROJECT", project)
    return LangSmithTracer(project, service)
