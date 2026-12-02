"""Caso de uso: reconciliar la base de conocimiento con la fuente de documentos (S3).

Liviano a propósito: sin colas ni eventos. Compara versiones (ETag) y aplica la diferencia:
  nuevo o modificado → se indexa · borrado en la fuente → se elimina del índice.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from astro_rag.application.ports import DocumentSourcePort, KnowledgeRepository
from astro_rag.application.use_cases.ingest_document import IngestDocumentUseCase

log = logging.getLogger(__name__)


@dataclass
class SyncReport:
    indexed: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    unchanged: int = 0
    failed: dict[str, str] = field(default_factory=dict)


class SyncKnowledgeBaseUseCase:
    def __init__(
        self, source: DocumentSourcePort, knowledge: KnowledgeRepository, ingest: IngestDocumentUseCase
    ) -> None:
        self._source = source
        self._knowledge = knowledge
        self._ingest = ingest

    async def execute(self) -> SyncReport:
        report = SyncReport()
        available = {ref.key: ref for ref in await self._source.list_documents()}
        indexed = await self._knowledge.list_indexed(self._source.name)

        for key, ref in available.items():
            if indexed.get(key) == ref.version:
                report.unchanged += 1
                continue
            try:
                await self._ingest.execute(await self._source.fetch(ref), origin=self._source.name)
                report.indexed.append(key)
            except Exception as exc:  # un documento roto no detiene la sincronización
                log.exception("falló la ingesta de %s", key)
                report.failed[key] = str(exc)[:200]

        for key in indexed.keys() - available.keys():
            await self._knowledge.delete_document(key)
            report.deleted.append(key)

        log.info(
            "sync %s: %d indexados, %d borrados, %d sin cambios, %d fallidos",
            self._source.name,
            len(report.indexed),
            len(report.deleted),
            report.unchanged,
            len(report.failed),
        )
        return report
