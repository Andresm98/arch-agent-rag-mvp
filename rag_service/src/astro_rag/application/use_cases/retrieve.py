"""R · Retrieval: consulta → embedding → búsqueda vectorial (global + sesión) con filtros."""

from __future__ import annotations

from dataclasses import dataclass

from astro_rag.application.ports import EmbeddingsPort, KnowledgeRepository, Tracer
from astro_rag.domain.models import Evidence, session_scope


@dataclass
class RetrievalResult:
    evidence: list[Evidence]
    fallback_used: bool  # el filtro no devolvió nada y se repitió sin filtros


class RetrieveUseCase:
    def __init__(self, embeddings: EmbeddingsPort, knowledge: KnowledgeRepository, tracer: Tracer) -> None:
        self._embeddings = embeddings
        self._knowledge = knowledge
        self._tracer = tracer

    async def execute(
        self,
        query: str,
        k: int = 6,
        stance: str | None = None,
        year_gte: int | None = None,
        session_id: str | None = None,
    ) -> RetrievalResult:
        async with self._tracer.span(
            "rag.retrieve", "retriever", {"query": query, "stance": stance, "year_gte": year_gte, "session": session_id}
        ) as span:
            [vec] = await self._embeddings.embed([query], kind="query")
            scope = session_scope(session_id) if session_id else None
            found = await self._knowledge.search(vec, k, stance=stance, year_gte=year_gte, session_scope=scope)
            fallback = False
            if not found and (stance or year_gte):
                found = await self._knowledge.search(vec, k, session_scope=scope)
                fallback = True
            span.end({"documents": [{"ref": e.ref, "score": e.score, "scope": e.scope} for e in found]})
            return RetrievalResult(found, fallback)
