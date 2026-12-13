"""Adaptadores falsos: prueban los casos de uso del agente sin red (beneficio del hexagonal)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any

from astro_agent.application.ports import (
    Augmented,
    GenerationEvent,
    PlannerStep,
    Retrieval,
    SourceNotConfigured,
    ToolCall,
    ToolOutcome,
    ToolSpec,
)
from astro_agent.domain.models import ChatTurn, Evidence, UserProfile


class FakePlanner:
    def __init__(self, steps: list[PlannerStep]) -> None:
        self._steps = steps
        self.outcomes: list[ToolOutcome] = []
        self.feedback: list[str] = []

    async def next_step(self) -> PlannerStep:
        return self._steps.pop(0) if self._steps else PlannerStep(text="listo")

    def add_tool_outcomes(self, outcomes: Sequence[ToolOutcome]) -> None:
        self.outcomes += outcomes

    def add_feedback(self, text: str) -> None:
        self.feedback.append(text)


class FakeLLM:
    model_name = "fake-llm"

    def __init__(self, planner: FakePlanner, checks: list[dict[str, Any]]) -> None:
        self.planner = planner
        self._checks = checks
        self.history_seen: list[ChatTurn] = []

    def start_planning(self, system: str, history: Sequence[ChatTurn], question: str, tools: Sequence[ToolSpec]):
        self.history_seen = list(history)
        return self.planner

    async def structured(self, system: str, prompt: str, schema):
        return schema(**self._checks.pop(0))


class FakeRag:
    """Simula el servicio RAG: R (retrieve), A (augment), G (generate) e ingesta en vivo."""

    def __init__(self, evidence: list[Evidence], answer: str) -> None:
        self._evidence = evidence
        self._answer = answer
        self.retrieve_calls: list[dict] = []
        self.augmented: dict = {}
        self.live: list[dict] = []

    async def retrieve(self, query, stance, year_gte, session_id, k=6) -> Retrieval:
        self.retrieve_calls.append({"query": query, "stance": stance, "session_id": session_id})
        found = [e for e in self._evidence if stance is None or e.stance == stance][:k]
        if not found and stance:
            return Retrieval(self._evidence[:k], True)
        return Retrieval(found, False)

    async def list_stances(self) -> list[str]:
        return sorted({e.stance for e in self._evidence if e.stance})

    async def augment(self, question, evidence, history, style, caveat) -> Augmented:
        self.augmented = {"question": question, "evidence": list(evidence), "history": list(history), "style": style}
        view = {"blocks": [{"name": "System", "chars": 1}], "approx_tokens": 10, "refs": [e.ref for e in evidence]}
        return Augmented("system", "prompt", view)

    async def generate(self, system, prompt, evidence) -> AsyncIterator[GenerationEvent]:
        yield GenerationEvent("generation_start", {"model": "fake-rag-llm"})
        for word in self._answer.split(" "):
            yield GenerationEvent("token", {"text": word + " "})
        refs = {e.ref for e in evidence}
        cited = [{"ref": r, "title": r} for r in refs if f"[{r}]" in self._answer]
        yield GenerationEvent("citations", {"items": cited})

    async def ingest_live(self, session_id, question, answer, turn, external) -> dict:
        self.live.append({"session_id": session_id, "turn": turn, "external": [e.ref for e in external]})
        return {"scope": f"session:{session_id}", "indexed": [], "external": len(external), "chunks": 1}

    async def stats(self, session_id=None) -> dict:
        return {}


class FakeEmbeddings:
    async def embed(self, texts: Sequence[str], kind: str = "passage") -> list[list[float]]:
        return [[0.0] * 4 for _ in texts]


class FakeScience:
    def __init__(self, openalex: list[Evidence], ads_configured: bool = False) -> None:
        self._openalex = openalex
        self._ads = ads_configured

    async def search_openalex(self, query, since_year, limit):
        return self._openalex

    async def search_ads(self, query, limit):
        if not self._ads:
            raise SourceNotConfigured("NASA ADS requiere ADS_API_TOKEN")
        return []

    async def list_tools(self):
        return [{"name": "search_openalex", "description": "OpenAlex"}, {"name": "search_ads", "description": "ADS"}]


class FakeMemory:
    async def get_profile(self, user_id: str) -> UserProfile:
        return UserProfile(user_id=user_id, jerga=["che"])

    async def search_memories(self, user_id, embedding, limit) -> list[str]:
        return []


class FakeConversations:
    def __init__(self, history: list[ChatTurn] | None = None) -> None:
        self.messages: list[tuple[str, dict]] = []
        self._history = history or []
        self.title: str | None = None
        self.reports: dict[int, dict] = {}

    async def ensure(self, conversation_id: str, user_id: str, title: str) -> None:
        self.title = self.title or title

    async def recent_turns(self, conversation_id: str, limit: int) -> list[ChatTurn]:
        return self._history

    async def count_turns(self, conversation_id: str) -> int:
        return sum(1 for t in self._history if t.role == "user")

    async def append(self, conversation_id: str, role: str, content: dict) -> int:
        self.messages.append((role, content))
        return len(self.messages)

    async def save_report(self, message_id: int, report: dict) -> None:
        self.reports[message_id] = report


class FakeArchive:
    def __init__(self) -> None:
        self.turns: list[dict] = []

    async def append_turn(self, user_id: str, conversation_id: str, turn: dict) -> str:
        self.turns.append(turn)
        return f"s3://bucket/interactions/{user_id}/{conversation_id}.json"


class _Span:
    def end(self, outputs=None):
        pass


class FakeTracer:
    enabled = False

    def __init__(self) -> None:
        self.spans: list[dict] = []

    @asynccontextmanager
    async def span(self, name, run_type="chain", inputs=None, *, run_id=None, metadata=None):
        self.spans.append({"name": name, "run_id": run_id, "metadata": metadata or {}})
        yield _Span()

    def propagation_headers(self) -> dict:
        return {}


def ev(ref: str, stance: str | None, origin="knowledge_base", year=2023) -> Evidence:
    return Evidence(ref, f"Paper {ref}", "contenido", origin, year, "paper", stance)


def call(name: str, **args) -> ToolCall:
    return ToolCall(id=f"call_{name}", name=name, arguments=args)
