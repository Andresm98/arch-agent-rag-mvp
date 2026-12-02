"""Dominio del servicio RAG: conocimiento, evidencia y documentos. Sin dependencias externas."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

GLOBAL_SCOPE = "global"


def session_scope(session_id: str) -> str:
    """Alcance del conocimiento aprendido en vivo durante una conversación."""
    return f"session:{session_id}"


class SourceType(StrEnum):
    REVIEW = "review"
    PAPER = "paper"
    PREPRINT = "preprint"
    DIVULGACION = "divulgacion"
    NOTA = "nota"
    CONVERSACION = "conversacion"


@dataclass(frozen=True)
class Evidence:
    """Pieza de evidencia citable. `ref` es lo que el modelo puede citar entre corchetes."""

    ref: str
    title: str
    content: str
    origin: str  # knowledge_base | live | openalex | ads | conversation
    year: int | None = None
    source_type: str | None = None
    stance: str | None = None
    url: str | None = None
    score: float | None = None
    scope: str = GLOBAL_SCOPE

    def as_prompt_block(self) -> str:
        meta = ", ".join(
            f"{k}={v}"
            for k, v in {
                "origin": self.origin,
                "year": self.year,
                "type": self.source_type,
                "stance": self.stance,
            }.items()
            if v
        )
        return f'<evidence ref="{self.ref}" title="{self.title}" {meta}>\n{self.content}\n</evidence>'


@dataclass(frozen=True)
class DocumentMetadata:
    title: str
    year: int | None
    source_type: SourceType
    topic: str
    stance: str | None
    arxiv_id: str | None = None
    doi: str | None = None


@dataclass(frozen=True)
class Chunk:
    index: int
    content: str
    embedding: list[float]


@dataclass(frozen=True)
class Turn:
    role: str  # user | assistant
    content: str


@dataclass
class AugmentedPrompt:
    """Resultado de la fase A: el prompt listo para generar + una vista para observarlo."""

    system: str
    prompt: str
    view: dict = field(default_factory=dict)
