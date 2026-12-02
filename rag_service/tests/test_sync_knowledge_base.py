from astro_rag.application.ports import SourceDocument, SourceRef
from astro_rag.application.use_cases.sync_knowledge_base import SyncKnowledgeBaseUseCase


class FakeSource:
    name = "s3"

    def __init__(self, refs: list[SourceRef]) -> None:
        self._refs = refs

    async def list_documents(self) -> list[SourceRef]:
        return self._refs

    async def fetch(self, ref: SourceRef) -> SourceDocument:
        return SourceDocument(ref.key, ref.version, ref.key.rsplit("/", 1)[-1], b"texto")


class FakeIndex:
    def __init__(self, indexed: dict[str, str]) -> None:
        self.indexed = indexed
        self.deleted: list[str] = []

    async def list_indexed(self, origin: str) -> dict[str, str]:
        return dict(self.indexed)

    async def delete_document(self, key: str) -> None:
        self.deleted.append(key)


class FakeIngest:
    def __init__(self, broken: set[str] = frozenset()) -> None:
        self.ingested: list[tuple[str, str]] = []
        self._broken = broken

    async def execute(self, doc: SourceDocument, origin: str) -> None:
        if doc.key in self._broken:
            raise ValueError("PDF corrupto")
        self.ingested.append((doc.key, doc.version))


async def test_indexes_new_and_changed_skips_unchanged_and_deletes_removed():
    source = FakeSource(
        [
            SourceRef("docs/nuevo.pdf", "v1"),
            SourceRef("docs/igual.pdf", "v1"),
            SourceRef("docs/editado.pdf", "v2"),
        ]
    )
    index = FakeIndex({"docs/igual.pdf": "v1", "docs/editado.pdf": "v1", "docs/borrado.pdf": "v1"})
    ingest = FakeIngest()

    report = await SyncKnowledgeBaseUseCase(source, index, ingest).execute()

    assert sorted(report.indexed) == ["docs/editado.pdf", "docs/nuevo.pdf"]
    assert ("docs/editado.pdf", "v2") in ingest.ingested
    assert report.unchanged == 1
    assert report.deleted == index.deleted == ["docs/borrado.pdf"]


async def test_one_broken_document_does_not_stop_the_sync():
    source = FakeSource([SourceRef("docs/roto.pdf", "v1"), SourceRef("docs/ok.md", "v1")])
    ingest = FakeIngest(broken={"docs/roto.pdf"})

    report = await SyncKnowledgeBaseUseCase(source, FakeIndex({}), ingest).execute()

    assert report.indexed == ["docs/ok.md"]
    assert "docs/roto.pdf" in report.failed
