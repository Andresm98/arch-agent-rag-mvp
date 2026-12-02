"""Worker de indexado offline: sincroniza la base de conocimiento global con el bucket S3 (por ETag).

- `python -m astro_rag.entrypoints.workers.sync_worker`         → bucle cada SYNC_INTERVAL_SECONDS
- `python -m astro_rag.entrypoints.workers.sync_worker --once`  → una sola pasada
"""

from __future__ import annotations

import argparse
import asyncio
import logging

from astro_rag.application.use_cases.sync_knowledge_base import SyncKnowledgeBaseUseCase
from astro_rag.config import get_settings
from astro_rag.container import build_container
from astro_rag.infrastructure.storage.sources import S3DocumentSource

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("rag-ingest-worker")


async def run(once: bool) -> None:
    settings = get_settings()
    if not settings.docs_bucket:
        raise SystemExit("DOCS_BUCKET es obligatorio")

    c = await build_container(settings)
    source = S3DocumentSource(settings.docs_bucket, settings.docs_prefix, settings.aws_region)
    sync = SyncKnowledgeBaseUseCase(source, c.knowledge, c.ingest)
    log.info("sincronizando s3://%s/%s", settings.docs_bucket, settings.docs_prefix)

    while True:
        try:
            report = await sync.execute()
            for key, error in report.failed.items():
                log.warning("pendiente %s: %s", key, error)
        except Exception:
            log.exception("la sincronización falló; se reintenta en el próximo ciclo")
        if once:
            return
        await asyncio.sleep(settings.sync_interval_seconds)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Una sola sincronización y salir")
    asyncio.run(run(parser.parse_args().once))


if __name__ == "__main__":
    main()
