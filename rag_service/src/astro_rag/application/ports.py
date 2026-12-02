"""Puertos del servicio RAG. Los casos de uso dependen solo de estos protocolos."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

from astro_rag.domain.models import Chunk, DocumentMetadata, Evidence

T = TypeVar("T", bound=BaseModel)


class LLMPort(Protocol):
    model_name: str

    async def structured(self, system: str, prompt: str, schema: type[T]) -> T: ...
    def stream_text(self, system: str, prompt: str) -> AsyncIterator[str]: ...


class EmbeddingsPort(Protocol):
    async def embed(self, texts: Sequence[str], kind: str = "passage") -> list[list[float]]:
        """kind: "query" para consultas, "passage" para documentos a indexar."""
        ...


class KnowledgeRepository(Protocol):
    async def search(
        self,
        embedding: list[float],
        limit: int,
        stance: str | None = None,
        year_gte: int | None = None,
        session_scope: str | None = None,
    ) -> list[Evidence]:
        """Busca en el conocimiento global y, si se indica, en el de la sesión."""
        ...

    async def list_indexed(self, origin: str) -> dict[str, str]: ...

    async def upsert_document(
        self,
        source_key: str,
        source_version: str,
        content_hash: str,
        metadata: DocumentMetadata,
        chunks: Sequence[Chunk],
        origin: str,
        scope: str,
        url: str | None = None,
    ) -> None: ...

    async def delete_document(self, source_key: str) -> None: ...
    async def list_stances(self) -> list[str]: ...
    async def stats(self, session_scope: str | None = None) -> dict[str, Any]: ...


@dataclass(frozen=True)
class SourceRef:
    key: str
    version: str


@dataclass(frozen=True)
class SourceDocument:
    key: str
    version: str
    filename: str
    data: bytes


class DocumentSourcePort(Protocol):
    name: str

    async def list_documents(self) -> list[SourceRef]: ...
    async def fetch(self, ref: SourceRef) -> SourceDocument: ...


class TextExtractorPort(Protocol):
    def extract(self, filename: str, data: bytes) -> str: ...


class Tracer(Protocol):
    """Trazas (LangSmith u otro). Los casos de uso abren spans sin conocer el proveedor."""

    def span(
        self, name: str, run_type: str = "chain", inputs: dict[str, Any] | None = None
    ) -> AbstractAsyncContextManager[Span]: ...


class Span(Protocol):
    def end(self, outputs: dict[str, Any] | None = None) -> None: ...
