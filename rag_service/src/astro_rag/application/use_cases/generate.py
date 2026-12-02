"""G · Generation: el LLM redacta en streaming y se validan las citas contra la evidencia."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass

from astro_rag.application.ports import LLMPort, Tracer
from astro_rag.domain.models import Evidence

CITATION_RE = re.compile(r"\[([^\[\]\s]+)\]")


@dataclass(frozen=True)
class GenerationEvent:
    type: str  # token | citations
    data: dict


def validate_citations(answer: str, evidence: Sequence[Evidence]) -> list[dict]:
    """Solo sobreviven las citas que existen en la evidencia (y no son de conversación)."""
    by_ref: dict[str, Evidence] = {}
    for e in evidence:
        if e.origin != "conversation":
            by_ref.setdefault(e.ref, e)
    cited = dict.fromkeys(m for m in CITATION_RE.findall(answer) if m in by_ref)
    return [
        {"ref": r, "title": by_ref[r].title, "url": by_ref[r].url, "year": by_ref[r].year, "origin": by_ref[r].origin}
        for r in cited
    ]


class GenerateUseCase:
    def __init__(self, llm: LLMPort, tracer: Tracer) -> None:
        self._llm = llm
        self._tracer = tracer

    @property
    def model_name(self) -> str:
        return self._llm.model_name

    async def stream(self, system: str, prompt: str, evidence: Sequence[Evidence]) -> AsyncIterator[GenerationEvent]:
        async with self._tracer.span("rag.generate", "llm", {"system": system, "prompt": prompt}) as span:
            parts: list[str] = []
            async for token in self._llm.stream_text(system, prompt):
                parts.append(token)
                yield GenerationEvent("token", {"text": token})
            answer = "".join(parts)
            citations = validate_citations(answer, evidence)
            span.end({"answer": answer, "citations": [c["ref"] for c in citations]})
            yield GenerationEvent("citations", {"items": citations, "answer_chars": len(answer)})
