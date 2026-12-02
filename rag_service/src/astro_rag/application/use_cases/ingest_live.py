"""Alimentación EN VIVO del RAG, con alcance de sesión (conversación).

Durante una conversación el agente descubre conocimiento nuevo:
  - fuentes externas que trajo por MCP (OpenAlex, ADS)  → evidencia citable
  - el propio intercambio pregunta/respuesta             → contexto (no citable)
Se indexa al instante con scope=session:<id>: los siguientes turnos de ESA conversación lo recuperan,
pero la base global curada (S3) no se contamina.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Sequence

from astro_rag.application.ports import EmbeddingsPort, KnowledgeRepository, Tracer
from astro_rag.domain.chunking import split_text
from astro_rag.domain.models import Chunk, DocumentMetadata, Evidence, SourceType, session_scope

log = logging.getLogger(__name__)

LIVE_ORIGIN = "live"
CONVERSATION_ORIGIN = "conversation"


class IngestLiveUseCase:
    def __init__(self, embeddings: EmbeddingsPort, knowledge: KnowledgeRepository, tracer: Tracer) -> None:
        self._embeddings = embeddings
        self._knowledge = knowledge
        self._tracer = tracer

    async def execute(
        self,
        session_id: str,
        external: Sequence[Evidence],
        question: str,
        answer: str,
        turn: int,
    ) -> dict:
        scope = session_scope(session_id)
        async with self._tracer.span(
            "rag.ingest_live", "chain", {"session": session_id, "external": len(external), "turn": turn}
        ) as span:
            indexed: list[dict] = []

            # 1) Fuentes externas descubiertas en vivo (citables).
            unique = {e.ref: e for e in external if e.content.strip()}
            if unique:
                items = list(unique.values())
                vectors = await self._embeddings.embed([f"{e.title}\n\n{e.content}" for e in items])
                for e, vec in zip(items, vectors, strict=True):
                    await self._knowledge.upsert_document(
                        source_key=f"live/{session_id}/{e.ref}",
                        source_version=_hash(e.content),
                        content_hash=_hash(e.content),
                        metadata=DocumentMetadata(
                            title=e.title,
                            year=e.year,
                            source_type=SourceType(e.source_type) if e.source_type in SourceType else SourceType.PAPER,
                            topic="live",
                            stance=e.stance,
                            arxiv_id=e.ref,
                        ),
                        chunks=[Chunk(0, f"{e.title}\n\n{e.content}", vec)],
                        origin=LIVE_ORIGIN,
                        scope=scope,
                        url=e.url,
                    )
                    indexed.append({"ref": e.ref, "title": e.title, "kind": "external"})

            # 2) El turno de la conversación (contexto para preguntas de seguimiento).
            transcript = f"Pregunta del usuario: {question}\n\nRespuesta del asistente: {answer}"
            pieces = split_text(transcript)
            vectors = await self._embeddings.embed(pieces)
            await self._knowledge.upsert_document(
                source_key=f"live/{session_id}/turn-{turn}",
                source_version=_hash(transcript),
                content_hash=_hash(transcript),
                metadata=DocumentMetadata(
                    title=f"Turno {turn}: {question[:80]}",
                    year=None,
                    source_type=SourceType.CONVERSACION,
                    topic="conversation",
                    stance=None,
                ),
                chunks=[Chunk(i, p, v) for i, (p, v) in enumerate(zip(pieces, vectors, strict=True))],
                origin=CONVERSATION_ORIGIN,
                scope=scope,
            )
            indexed.append({"ref": f"turn-{turn}", "title": f"Turno {turn}", "kind": "conversation"})

            result = {"scope": scope, "indexed": indexed, "external": len(unique), "chunks": len(pieces) + len(unique)}
            span.end(result)
            log.info("[rag:live_ingest] %s: %d externas + turno %d", scope, len(unique), turn)
            return result


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
