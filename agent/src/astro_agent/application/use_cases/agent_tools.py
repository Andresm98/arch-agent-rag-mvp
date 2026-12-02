"""Herramientas del planner. Cada una delega en un puerto: el agente orquesta, no implementa.

search_kb       → servicio RAG (R · Retrieval: base global + conocimiento de la sesión)
search_openalex → servidor MCP (literatura reciente, incluye preprints de arXiv)
search_ads      → servidor MCP (NASA ADS, papers revisados)
recall_user     → memoria del agente (recuerdos del usuario)
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Any

from astro_agent.application.ports import (
    EmbeddingsPort,
    RagPort,
    ScientificSearchPort,
    SourceNotConfigured,
    ToolCall,
    ToolOutcome,
    ToolSpec,
    UserMemoryRepository,
)
from astro_agent.domain.models import Evidence

log = logging.getLogger(__name__)

# Fuente de cada herramienta, tal como aparece en el diagrama (Tools & Sources).
TOOL_SOURCES = {
    "search_kb": "rag",
    "search_openalex": "mcp_openalex",
    "search_ads": "mcp_ads",
    "recall_user": "memory",
}


def build_tool_specs(stances: list[str]) -> list[ToolSpec]:
    """Las posturas válidas salen del RAG: el modelo no puede inventar filtros."""
    stance_schema: dict[str, Any] = {"type": "string", "description": "Opcional. Postura a filtrar."}
    if stances:
        stance_schema["enum"] = stances
        stance_schema["description"] = "Opcional. Úsalo solo para buscar una postura que falte."
    search_kb = ToolSpec(
        name="search_kb",
        description=(
            "Servicio RAG: busca en la base de conocimiento curada y en lo aprendido en esta conversación. "
            "Úsala primero y sin filtros; luego filtra por postura para cubrir las que falten."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Consulta en inglés, específica."},
                "stance": stance_schema,
                "year_gte": {"type": "integer", "description": "Opcional. Año mínimo."},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    )
    return [search_kb, *_STATIC_SPECS]


_STATIC_SPECS: list[ToolSpec] = [
    ToolSpec(
        name="search_openalex",
        description="Literatura científica reciente vía OpenAlex (incluye preprints de arXiv). Úsala si la base no alcanza.",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Consulta en inglés."},
                "since_year": {"type": "integer", "description": "Opcional. Año mínimo de publicación."},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    ),
    ToolSpec(
        name="search_ads",
        description=(
            "Papers revisados por pares en NASA ADS (incluye conteo de citas). ADS combina TODOS los términos "
            'con AND: usa 2-5 palabras clave (p. ej. "Hubble tension review"); las frases largas no devuelven nada.'
        ),
        input_schema={
            "type": "object",
            "properties": {"query": {"type": "string", "description": "2-5 palabras clave en inglés."}},
            "required": ["query"],
            "additionalProperties": False,
        },
    ),
    ToolSpec(
        name="recall_user",
        description="Recupera recuerdos personales del usuario actual relevantes para la consulta.",
        input_schema={
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
            "additionalProperties": False,
        },
    ),
]


@dataclass
class ToolTrace:
    call: ToolCall
    found: list[Evidence]
    status: str = "ok"  # ok | error | not_configured
    error: str | None = None
    fallback_used: bool = False


class ToolExecutor:
    """Ejecuta tool calls del planner y acumula la evidencia citable."""

    def __init__(
        self,
        user_id: str,
        session_id: str,
        rag: RagPort,
        embeddings: EmbeddingsPort,
        memory: UserMemoryRepository,
        science: ScientificSearchPort,
        results_per_tool: int = 6,
    ) -> None:
        self._user_id = user_id
        self._session_id = session_id
        self._rag = rag
        self._embeddings = embeddings
        self._memory = memory
        self._science = science
        self._k = results_per_tool
        # Clave por (ref, contenido): varios chunks del mismo paper comparten ref y deben conservarse todos.
        self.evidence: dict[tuple[str, int], Evidence] = {}
        self.trace: dict[str, ToolTrace] = {}
        # Caché por turno: la misma herramienta con los mismos argumentos no vuelve a la red.
        self._cache: dict[str, tuple[str, list[Evidence], bool]] = {}

    @property
    def by_ref(self) -> dict[str, Evidence]:
        refs: dict[str, Evidence] = {}
        for ev in self.evidence.values():
            refs.setdefault(ev.ref, ev)
        return refs

    @property
    def external_evidence(self) -> list[Evidence]:
        """Lo descubierto fuera de la base (MCP): alimenta el RAG en vivo al final del turno."""
        return [e for e in self.evidence.values() if e.origin in ("openalex", "ads")]

    async def run_all(self, calls: list[ToolCall]) -> list[ToolOutcome]:
        return list(await asyncio.gather(*(self._run(c) for c in calls)))

    async def _run(self, call: ToolCall) -> ToolOutcome:
        try:
            key = call.name + json.dumps(_normalize(call.arguments), sort_keys=True, ensure_ascii=False)
            if key in self._cache:
                payload, found, fallback = self._cache[key]
                payload = "(Consulta repetida: mismo resultado que antes.)\n\n" + payload
            else:
                payload, found, fallback = await self._dispatch(call.name, call.arguments)
                self._cache[key] = (payload, found, fallback)
            self.trace[call.id] = ToolTrace(call, found, fallback_used=fallback)
            return ToolOutcome(call_id=call.id, content=payload)
        except SourceNotConfigured as exc:
            self.trace[call.id] = ToolTrace(call, [], status="not_configured", error=str(exc))
            return ToolOutcome(
                call_id=call.id, content=f"Fuente no configurada: {exc}. No vuelvas a usarla.", is_error=True
            )
        except Exception as exc:  # el error vuelve al modelo como tool_result con is_error
            log.exception("tool %s failed", call.name)
            self.trace[call.id] = ToolTrace(call, [], status="error", error=str(exc)[:200])
            return ToolOutcome(call_id=call.id, content=f"Error en {call.name}: {exc}", is_error=True)

    async def _dispatch(self, name: str, args: dict[str, Any]) -> tuple[str, list[Evidence], bool]:
        query = str(args.get("query", ""))
        match name:
            case "search_kb":
                stance, year = args.get("stance"), args.get("year_gte")
                result = await self._rag.retrieve(query, stance, year, self._session_id, self._k)
                note = ""
                if result.fallback_used:
                    note = f"(Sin resultados con stance={stance}, year_gte={year}; se muestran sin filtros.)\n\n"
                return note + self._register(result.evidence), result.evidence, result.fallback_used
            case "search_openalex":
                found = await self._science.search_openalex(query, args.get("since_year"), self._k)
            case "search_ads":
                found = await self._science.search_ads(query, self._k)
            case "recall_user":
                [vec] = await self._embeddings.embed([query], kind="query")
                memories = await self._memory.search_memories(self._user_id, vec, 5)
                return json.dumps({"memories": memories}, ensure_ascii=False), [], False
            case _:
                raise ValueError(f"Herramienta desconocida: {name}")
        return self._register(found), found, False

    def _register(self, found: list[Evidence]) -> str:
        for ev in found:
            self.evidence[(ev.ref, hash(ev.content))] = ev
        if not found:
            return "Sin resultados."
        return "\n\n".join(ev.as_prompt_block() for ev in found)


def _normalize(args: dict[str, Any]) -> dict[str, Any]:
    """Consultas que solo difieren en mayúsculas o espacios cuentan como la misma."""
    return {k: (" ".join(v.lower().split()) if isinstance(v, str) else v) for k, v in args.items()}
