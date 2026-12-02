"""Indexado: documento → texto → metadatos (LLM) → chunks → embeddings → pgvector."""

from __future__ import annotations

import hashlib
import logging

from pydantic import BaseModel

from astro_rag.application.ports import EmbeddingsPort, KnowledgeRepository, LLMPort, SourceDocument, TextExtractorPort
from astro_rag.application.prompts import METADATA_SYSTEM
from astro_rag.domain.chunking import split_text
from astro_rag.domain.models import GLOBAL_SCOPE, Chunk, DocumentMetadata, SourceType

log = logging.getLogger(__name__)


class _MetadataSchema(BaseModel):
    title: str
    year: int | None = None
    source_type: SourceType
    topic: str
    stance: str | None = None
    arxiv_id: str | None = None
    doi: str | None = None


class IngestDocumentUseCase:
    def __init__(
        self,
        extractor: TextExtractorPort,
        llm: LLMPort,
        embeddings: EmbeddingsPort,
        knowledge: KnowledgeRepository,
        embed_batch: int = 32,
    ) -> None:
        self._extractor = extractor
        self._llm = llm
        self._embeddings = embeddings
        self._knowledge = knowledge
        self._batch = embed_batch

    async def execute(self, doc: SourceDocument, origin: str) -> None:
        text = self._extractor.extract(doc.filename, doc.data)
        if not text.strip():
            raise ValueError(f"{doc.key}: no se pudo extraer texto")

        meta = await self._llm.structured(METADATA_SYSTEM, text[:8000], _MetadataSchema)
        pieces = split_text(text)
        vectors: list[list[float]] = []
        for i in range(0, len(pieces), self._batch):
            vectors += await self._embeddings.embed(pieces[i : i + self._batch])

        chunks = [Chunk(i, p, v) for i, (p, v) in enumerate(zip(pieces, vectors, strict=True))]
        await self._knowledge.upsert_document(
            doc.key,
            doc.version,
            hashlib.sha256(doc.data).hexdigest(),
            DocumentMetadata(**meta.model_dump()),
            chunks,
            origin,
            GLOBAL_SCOPE,
        )
        log.info("indexado %s: %d chunks (%s / %s)", doc.key, len(chunks), meta.topic, meta.stance)
