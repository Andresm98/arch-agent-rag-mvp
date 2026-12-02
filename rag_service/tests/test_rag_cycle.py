"""Ciclo R → A → G del servicio RAG con adaptadores falsos (sin red)."""

from contextlib import asynccontextmanager

from astro_rag.application.use_cases.augment import AugmentUseCase
from astro_rag.application.use_cases.generate import GenerateUseCase, validate_citations
from astro_rag.application.use_cases.ingest_live import IngestLiveUseCase
from astro_rag.application.use_cases.retrieve import RetrieveUseCase
from astro_rag.domain.models import Evidence, Turn


class _Span:
    def end(self, outputs=None):
        pass


class FakeTracer:
    enabled = False

    @asynccontextmanager
    async def span(self, name, run_type="chain", inputs=None):
        yield _Span()


class FakeEmbeddings:
    async def embed(self, texts, kind="passage"):
        return [[0.1] * 4 for _ in texts]


class FakeKnowledge:
    def __init__(self, evidence):
        self.evidence = evidence
        self.upserts = []
        self.calls = []

    async def search(self, embedding, limit, stance=None, year_gte=None, session_scope=None):
        self.calls.append({"stance": stance, "session_scope": session_scope})
        return [e for e in self.evidence if stance is None or e.stance == stance][:limit]

    async def upsert_document(self, **kw):
        self.upserts.append(kw)


class FakeLLM:
    model_name = "fake"

    async def stream_text(self, system, prompt):
        for t in ["Planck da 67.4 ", "[1807.06209] ", "y otro [inventado]."]:
            yield t


def ev(ref, stance=None, origin="knowledge_base"):
    return Evidence(ref, f"Paper {ref}", "contenido", origin, 2024, "paper", stance)


async def test_retrieve_searches_session_scope_and_falls_back_without_filters():
    kb = FakeKnowledge([ev("a", "early")])
    out = await RetrieveUseCase(FakeEmbeddings(), kb, FakeTracer()).execute("h0", stance="inventada", session_id="c1")
    assert out.fallback_used and [e.ref for e in out.evidence] == ["a"]
    assert kb.calls[0] == {"stance": "inventada", "session_scope": "session:c1"}


def test_augment_includes_style_history_and_evidence():
    out = AugmentUseCase().execute(
        "¿Y SH0ES?", [ev("a")], [Turn("user", "¿Qué dice Planck?"), Turn("assistant", "67.4")], style="Tono: informal"
    )
    assert "Tono: informal" in out.system
    assert "<conversation_history>" in out.prompt and "¿Qué dice Planck?" in out.prompt
    assert [b["name"].split(" ")[0] for b in out.view["blocks"]] == [
        "System",
        "Estilo",
        "Historial",
        "Evidencia",
        "Pregunta",
    ]


async def test_generate_streams_and_keeps_only_real_citations():
    evidence = [ev("1807.06209"), ev("turn-1", origin="conversation")]
    events = [e async for e in GenerateUseCase(FakeLLM(), FakeTracer()).stream("s", "p", evidence)]
    assert [e.type for e in events[:-1]] == ["token"] * 3
    assert [c["ref"] for c in events[-1].data["items"]] == ["1807.06209"]


def test_conversation_turns_are_never_citable():
    assert validate_citations("ver [turn-1]", [ev("turn-1", origin="conversation")]) == []


async def test_live_ingest_indexes_external_sources_and_turn_in_session_scope():
    kb = FakeKnowledge([])
    out = await IngestLiveUseCase(FakeEmbeddings(), kb, FakeTracer()).execute(
        "c1", [ev("W123", origin="openalex"), ev("W123", origin="openalex")], "¿Pregunta?", "Respuesta", turn=2
    )
    assert out["external"] == 1  # deduplicado por ref
    assert {u["scope"] for u in kb.upserts} == {"session:c1"}
    assert {u["origin"] for u in kb.upserts} == {"live", "conversation"}
    assert kb.upserts[-1]["source_key"] == "live/c1/turn-2"
