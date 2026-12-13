"""Puertos del agente. Los casos de uso dependen solo de estos protocolos.

El RAG es un servicio externo (RagPort): el agente lo usa, no lo implementa.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

from astro_agent.domain.models import ChatTurn, Evidence, UserProfile

T = TypeVar("T", bound=BaseModel)


# ---------- LLM del agente (planner, result check, memoria) ----------


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ToolOutcome:
    call_id: str
    content: str
    is_error: bool = False


@dataclass(frozen=True)
class PlannerStep:
    tool_calls: list[ToolCall] = field(default_factory=list)
    text: str = ""
    refused: bool = False

    @property
    def done(self) -> bool:
        return not self.tool_calls


class PlannerSession(Protocol):
    async def next_step(self) -> PlannerStep: ...
    def add_tool_outcomes(self, outcomes: Sequence[ToolOutcome]) -> None: ...
    def add_feedback(self, text: str) -> None: ...


class LLMPort(Protocol):
    model_name: str

    def start_planning(
        self, system: str, history: Sequence[ChatTurn], question: str, tools: Sequence[ToolSpec]
    ) -> PlannerSession: ...

    async def structured(self, system: str, prompt: str, schema: type[T]) -> T: ...


class EmbeddingsPort(Protocol):
    """Solo para la memoria del usuario (recuerdos). El conocimiento se vectoriza en el RAG."""

    async def embed(self, texts: Sequence[str], kind: str = "passage") -> list[list[float]]: ...


# ---------- Servicio RAG ----------


@dataclass(frozen=True)
class Retrieval:
    evidence: list[Evidence]
    fallback_used: bool


@dataclass(frozen=True)
class Augmented:
    system: str
    prompt: str
    view: dict[str, Any]


@dataclass(frozen=True)
class GenerationEvent:
    type: str  # generation_start | token | citations
    data: dict[str, Any]


class RagPort(Protocol):
    async def retrieve(
        self, query: str, stance: str | None, year_gte: int | None, session_id: str | None, k: int = 6
    ) -> Retrieval: ...

    async def list_stances(self) -> list[str]: ...

    async def augment(
        self, question: str, evidence: Sequence[Evidence], history: Sequence[ChatTurn], style: str, caveat: str
    ) -> Augmented: ...

    def generate(self, system: str, prompt: str, evidence: Sequence[Evidence]) -> AsyncIterator[GenerationEvent]: ...

    async def ingest_live(
        self, session_id: str, question: str, answer: str, turn: int, external: Sequence[Evidence]
    ) -> dict[str, Any]: ...

    async def stats(self, session_id: str | None = None) -> dict[str, Any]: ...


# ---------- Fuentes externas (MCP) ----------


class SourceNotConfigured(Exception):  # noqa: N818 - nombre de dominio
    """La fuente existe pero no está configurada (p. ej. falta el token): no es un error del agente."""


class ScientificSearchPort(Protocol):
    async def search_openalex(self, query: str, since_year: int | None, limit: int) -> list[Evidence]: ...
    async def search_ads(self, query: str, limit: int) -> list[Evidence]: ...

    async def list_tools(self) -> list[dict[str, str]]:
        """Herramientas que expone la fuente externa, en vivo: [{"name", "description"}]."""
        ...


# ---------- Canales de entrada (Teams, …) ----------


@dataclass(frozen=True)
class ChannelPrincipal:
    """Usuario declarado por un canal de confianza (ya autenticado por su plataforma, p. ej. Teams)."""

    channel: str  # "teams"
    tenant_id: str
    external_id: str  # aadObjectId en Teams
    display_name: str | None = None


class ChannelIdentityRepository(Protocol):
    """Vincula la identidad de un canal con un user_id interno (crea el usuario sombra la primera vez)."""

    async def resolve(self, principal: ChannelPrincipal) -> str: ...


class FeedbackPort(Protocol):
    """Registra la valoración del usuario sobre un turno (run_id del run raíz)."""

    async def record(self, run_id: str, score: int, comment: str | None, user_id: str, channel: str) -> bool:
        """Devuelve False si el feedback no se pudo registrar (p. ej. trazas desactivadas)."""
        ...


# ---------- Memoria del agente ----------


class UserMemoryRepository(Protocol):
    async def get_profile(self, user_id: str) -> UserProfile: ...
    async def save_profile(self, profile: UserProfile) -> None: ...
    async def add_memories(self, user_id: str, memories: Sequence[tuple[str, list[float]]]) -> None: ...
    async def search_memories(self, user_id: str, embedding: list[float], limit: int) -> list[str]: ...
    async def forget_user(self, user_id: str) -> None: ...


class ConversationRepository(Protocol):
    async def ensure(self, conversation_id: str, user_id: str, title: str) -> None: ...
    async def recent_turns(self, conversation_id: str, limit: int) -> list[ChatTurn]: ...
    async def append(self, conversation_id: str, role: str, content: dict[str, Any]) -> int | None:
        """Guarda el mensaje y devuelve su id."""
        ...

    async def save_report(self, message_id: int, report: dict[str, Any]) -> None:
        """Informe del turno (eventos del ciclo) asociado a la respuesta."""
        ...

    async def count_turns(self, conversation_id: str) -> int: ...
    async def list_for_user(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]: ...
    async def messages(self, conversation_id: str, user_id: str) -> list[dict[str, Any]]: ...
    async def delete(self, conversation_id: str, user_id: str) -> None: ...


class InteractionArchivePort(Protocol):
    """Memoria episódica: registro completo de cada conversación (S3 interactions/*.json)."""

    async def append_turn(self, user_id: str, conversation_id: str, turn: dict[str, Any]) -> str: ...


# ---------- Trazas ----------


class Span(Protocol):
    def end(self, outputs: dict[str, Any] | None = None) -> None: ...


class Tracer(Protocol):
    enabled: bool

    def span(
        self,
        name: str,
        run_type: str = "chain",
        inputs: dict[str, Any] | None = None,
        *,
        run_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> AbstractAsyncContextManager[Span]: ...

    def propagation_headers(self) -> dict[str, str]:
        """Headers para continuar la traza actual en otro servicio (RAG)."""
        ...
