"""Adaptador RagPort: cliente HTTP del servicio RAG (red interna de Docker).

Propaga los headers de trazas (LangSmith) para que agente y RAG formen un solo árbol de ejecución.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

import httpx

from astro_agent.application.ports import Augmented, GenerationEvent, Retrieval, Tracer
from astro_agent.domain.models import ChatTurn, Evidence


class HttpRagClient:
    def __init__(self, base_url: str, tracer: Tracer, timeout: float = 180) -> None:
        self._http = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout)
        self._tracer = tracer

    def _headers(self) -> dict[str, str]:
        return self._tracer.propagation_headers()

    async def retrieve(
        self, query: str, stance: str | None, year_gte: int | None, session_id: str | None, k: int = 6
    ) -> Retrieval:
        r = await self._http.post(
            "/retrieve",
            json={"query": query, "stance": stance, "year_gte": year_gte, "session_id": session_id, "k": k},
            headers=self._headers(),
        )
        r.raise_for_status()
        body = r.json()
        return Retrieval([Evidence(**e) for e in body["results"]], body["fallback_used"])

    async def list_stances(self) -> list[str]:
        r = await self._http.get("/stances")
        r.raise_for_status()
        return r.json()["stances"]

    async def augment(
        self, question: str, evidence: Sequence[Evidence], history: Sequence[ChatTurn], style: str, caveat: str
    ) -> Augmented:
        r = await self._http.post(
            "/augment",
            json={
                "question": question,
                "evidence": [e.to_dict() for e in evidence],
                "history": [{"role": t.role, "content": t.content} for t in history],
                "style": style,
                "caveat": caveat,
            },
            headers=self._headers(),
        )
        r.raise_for_status()
        body = r.json()
        return Augmented(body["system"], body["prompt"], body["view"])

    async def generate(self, system: str, prompt: str, evidence: Sequence[Evidence]) -> AsyncIterator[GenerationEvent]:
        payload = {"system": system, "prompt": prompt, "evidence": [e.to_dict() for e in evidence]}
        async with self._http.stream("POST", "/generate", json=payload, headers=self._headers()) as r:
            r.raise_for_status()
            event: str | None = None
            async for line in r.aiter_lines():
                if line.startswith("event: "):
                    event = line[7:]
                elif line.startswith("data: ") and event:
                    yield GenerationEvent(event, json.loads(line[6:]))

    async def ingest_live(
        self, session_id: str, question: str, answer: str, turn: int, external: Sequence[Evidence]
    ) -> dict[str, Any]:
        r = await self._http.post(
            "/ingest/live",
            json={
                "session_id": session_id,
                "question": question,
                "answer": answer,
                "turn": turn,
                "external": [e.to_dict() for e in external],
            },
            headers=self._headers(),
        )
        r.raise_for_status()
        return r.json()

    async def stats(self, session_id: str | None = None) -> dict[str, Any]:
        r = await self._http.get("/stats", params={"session_id": session_id} if session_id else None)
        r.raise_for_status()
        return r.json()
