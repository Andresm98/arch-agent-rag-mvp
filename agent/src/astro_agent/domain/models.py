"""Dominio del agente: usuario, memoria, decisiones y eventos del ciclo. Sin dependencias externas.

El conocimiento (documentos, chunks, embeddings) NO vive aquí: es del servicio RAG.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Phase(StrEnum):
    """Fases del ciclo de vida Agentic RAG. Cada AgentEvent declara a cuál pertenece."""

    USER = "user"
    MEMORY = "memory"  # agente: cargar perfil/recuerdos · escribir lo aprendido · archivar en S3
    PLANNER = "planner"  # agente: decide qué herramienta usar
    TOOLS = "tools"  # agente: ejecuta herramientas (RAG retrieve, MCP)
    RETRIEVAL = "retrieval"  # RAG · R: evidencia recuperada (chunks + score)
    CHECK = "check"  # agente: Result Check → refine & retry
    AUGMENTATION = "augmentation"  # RAG · A: prompt aumentado
    GENERATION = "generation"  # RAG · G: respuesta en streaming
    RESPONSE = "response"
    LIVE_INGEST = "live_ingest"  # RAG: alimentación en vivo con alcance de sesión


@dataclass(frozen=True)
class Evidence:
    """Evidencia citable que circula entre agente, RAG y MCP. `ref` es lo que se cita."""

    ref: str
    title: str
    content: str
    origin: str  # knowledge_base | live | conversation | openalex | ads
    year: int | None = None
    source_type: str | None = None
    stance: str | None = None
    url: str | None = None
    score: float | None = None
    scope: str = "global"

    def as_prompt_block(self) -> str:
        return f'<evidence ref="{self.ref}" title="{self.title}" origin={self.origin}>\n{self.content}\n</evidence>'

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class UserProfile:
    """Lo que el agente aprendió del usuario: estilo, no conocimiento científico."""

    user_id: str
    nivel: str = "intermedio"
    tono: str | None = None
    jerga: list[str] = field(default_factory=list)
    temas: list[str] = field(default_factory=list)
    preferencias: list[str] = field(default_factory=list)

    def merge(self, delta: ProfileDelta) -> UserProfile:
        def union(a: list[str], b: list[str], limit: int = 20) -> list[str]:
            seen = {x.strip().lower(): x for x in a}
            for x in b:
                seen.setdefault(x.strip().lower(), x)  # sin duplicados por mayúsculas/espacios
            return list(seen.values())[-limit:]

        return UserProfile(
            user_id=self.user_id,
            nivel=delta.nivel or self.nivel,
            tono=delta.tono or self.tono,
            jerga=union(self.jerga, delta.jerga),
            temas=union(self.temas, delta.temas),
            preferencias=union(self.preferencias, delta.preferencias),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "nivel": self.nivel,
            "tono": self.tono,
            "jerga": self.jerga,
            "temas": self.temas,
            "preferencias": self.preferencias,
        }


@dataclass(frozen=True)
class ProfileDelta:
    nivel: str | None = None
    tono: str | None = None
    jerga: list[str] = field(default_factory=list)
    temas: list[str] = field(default_factory=list)
    preferencias: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ResultCheck:
    sufficient: bool
    missing: list[str]
    next_queries: list[str]


@dataclass(frozen=True)
class ChatTurn:
    role: str  # "user" | "assistant"
    content: str


@dataclass(frozen=True)
class AgentEvent:
    """Evento que el caso de uso emite hacia el adaptador de entrada (SSE)."""

    type: str
    data: dict[str, Any] = field(default_factory=dict)
    phase: Phase | None = None
