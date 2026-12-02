"""API interna del servicio RAG (solo red de Docker). Expone el ciclo R → A → G y la ingesta en vivo."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from astro_rag.config import get_settings
from astro_rag.container import Container, build_container
from astro_rag.domain.models import Evidence, Turn, session_scope

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.c = await build_container(get_settings())
    yield


app = FastAPI(title="Astro RAG service", lifespan=lifespan)


def _c(request: Request) -> Container:
    return request.app.state.c


# ---------- Contratos ----------


class EvidenceIn(BaseModel):
    ref: str
    title: str
    content: str
    origin: str
    year: int | None = None
    source_type: str | None = None
    stance: str | None = None
    url: str | None = None
    score: float | None = None
    scope: str = "global"

    def to_domain(self) -> Evidence:
        return Evidence(**self.model_dump())


class RetrieveIn(BaseModel):
    query: str
    k: int = Field(default=6, ge=1, le=20)
    stance: str | None = None
    year_gte: int | None = None
    session_id: str | None = None


class TurnIn(BaseModel):
    role: str
    content: str


class AugmentIn(BaseModel):
    question: str
    evidence: list[EvidenceIn]
    history: list[TurnIn] = []
    style: str = ""
    caveat: str = ""


class GenerateIn(BaseModel):
    system: str
    prompt: str
    evidence: list[EvidenceIn]


class LiveIngestIn(BaseModel):
    session_id: str
    question: str
    answer: str
    turn: int = 1
    external: list[EvidenceIn] = []


# ---------- Endpoints ----------


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "rag"}


@app.post("/retrieve")
async def retrieve(body: RetrieveIn, request: Request) -> dict:
    c = _c(request)
    with c.tracer.continue_from(request.headers):
        result = await c.retrieve.execute(body.query, body.k, body.stance, body.year_gte, body.session_id)
    return {"results": [e.__dict__ for e in result.evidence], "fallback_used": result.fallback_used}


@app.post("/augment")
async def augment(body: AugmentIn, request: Request) -> dict:
    c = _c(request)
    with c.tracer.continue_from(request.headers):
        async with c.tracer.span(
            "rag.augment", "prompt", {"question": body.question, "evidence": len(body.evidence)}
        ) as span:
            out = c.augment.execute(
                body.question,
                [e.to_domain() for e in body.evidence],
                [Turn(t.role, t.content) for t in body.history],
                body.style,
                body.caveat,
            )
            span.end({"approx_tokens": out.view["approx_tokens"]})
    return {"system": out.system, "prompt": out.prompt, "view": out.view}


@app.post("/generate")
async def generate(body: GenerateIn, request: Request) -> StreamingResponse:
    c = _c(request)
    headers = dict(request.headers)
    evidence = [e.to_domain() for e in body.evidence]

    async def events() -> AsyncIterator[str]:
        yield _sse("generation_start", {"model": c.generate.model_name})
        with c.tracer.continue_from(headers):
            async for ev in c.generate.stream(body.system, body.prompt, evidence):
                yield _sse(ev.type, ev.data)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.post("/ingest/live")
async def ingest_live(body: LiveIngestIn, request: Request) -> dict:
    c = _c(request)
    with c.tracer.continue_from(request.headers):
        return await c.ingest_live.execute(
            body.session_id, [e.to_domain() for e in body.external], body.question, body.answer, body.turn
        )


@app.get("/stances")
async def stances(request: Request) -> dict:
    return {"stances": await _c(request).knowledge.list_stances()}


@app.get("/stats")
async def stats(request: Request, session_id: str | None = None) -> dict:
    c = _c(request)
    s = c.settings
    return {
        "index": await c.knowledge.stats(session_scope(session_id) if session_id else None),
        "source": {"bucket": s.docs_bucket, "prefix": s.docs_prefix, "sync_interval_s": s.sync_interval_seconds},
        "models": {
            "generation": c.generate.model_name,
            "embeddings": s.openai_embeddings_model if s.llm_provider == "openai" else s.nvidia_embeddings_model,
            "dimensions": s.embeddings_dimensions,
        },
        "tracing": "langsmith" if c.tracer.enabled else "off",
    }


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
