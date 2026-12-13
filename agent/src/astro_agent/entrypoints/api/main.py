"""Adaptador de entrada HTTP: FastAPI + Server-Sent Events."""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from astro_agent.application.use_cases.ask_agent import AskAgentCommand
from astro_agent.config import get_settings
from astro_agent.container import Container, build_container
from astro_agent.entrypoints.api.auth import CompositeAuth, Principal, ServiceChannelAuth, SupabaseJwtAuth

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.container = await build_container(get_settings())
    app.state.auth = build_auth(app.state.container)
    yield


app = FastAPI(title="Astro Agentic RAG", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",")],
    allow_methods=["*"],
    allow_headers=["*"],
)


def container(request: Request) -> Container:
    return request.app.state.container


def build_auth(c: Container) -> CompositeAuth:
    """Canales de confianza primero (si traen X-Channel-Principal), luego el JWT web de Supabase."""
    trusted = {ch.strip().lower() for ch in c.settings.trusted_channels.split(",") if ch.strip()}
    return CompositeAuth(
        ServiceChannelAuth(c.settings.agent_service_token, trusted, c.identities),
        SupabaseJwtAuth(c.db),
    )


async def current_principal(request: Request) -> Principal:
    return await request.app.state.auth.authenticate(request)


async def current_user(principal: Principal = Depends(current_principal)) -> str:
    return principal.user_id


_hits: dict[str, deque[float]] = defaultdict(deque)


def rate_limit(principal: Principal = Depends(current_principal), c: Container = Depends(container)) -> Principal:
    now, window = time.monotonic(), _hits[principal.user_id]
    while window and now - window[0] > 60:
        window.popleft()
    if len(window) >= c.settings.rate_limit_per_minute:
        raise HTTPException(429, "Demasiadas consultas, espera un minuto")
    window.append(now)
    return principal


class ChatRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    conversation_id: str | None = None


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.post("/api/chat")
async def chat(body: ChatRequest, principal: Principal = Depends(rate_limit), c: Container = Depends(container)):
    cmd = AskAgentCommand(
        principal.user_id, body.conversation_id or str(uuid.uuid4()), body.question, channel=principal.channel
    )

    async def events() -> AsyncIterator[str]:
        yield _sse("conversation", {"conversation_id": cmd.conversation_id})
        try:
            async for ev in c.ask_agent.execute(cmd):
                yield _sse(ev.type, {**ev.data, "phase": ev.phase.value if ev.phase else None})
        except PermissionError:
            yield _sse("error", {"message": "Conversación no encontrada"})
        except Exception:
            log.exception("chat failed")
            yield _sse("error", {"message": "Error interno del agente"})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/rag/stats")
async def rag_stats(
    conversation_id: str | None = None, _: str = Depends(current_user), c: Container = Depends(container)
) -> dict:
    """Estado del servicio RAG (índice global + conocimiento de la sesión) y modelos del agente."""
    s = c.settings
    rag = await c.rag.stats(conversation_id)
    return {
        **rag,
        "agent": {
            "planner": s.openai_model if s.llm_provider == "openai" else s.llm_provider,
            "light": s.openai_light_model if s.llm_provider == "openai" else s.llm_provider,
            "max_iterations": s.max_agent_iterations,
            "tracing": c.tracing,
            "langsmith_project": s.langsmith_project if c.tracing == "langsmith" else None,
            "interactions": f"s3://{s.interactions_bucket}/{s.interactions_prefix}" if s.interactions_bucket else None,
        },
    }


@app.get("/api/agent/graph")
async def agent_graph(_: str = Depends(current_user), c: Container = Depends(container)) -> dict:
    """Grafo LangGraph del agente (Mermaid generado por LangGraph): nodos y aristas reales del turno."""
    return {"mermaid": c.ask_agent.graph_mermaid(), "tracing": c.tracing}


@app.get("/api/agent/capabilities")
async def agent_capabilities(_: str = Depends(current_user), c: Container = Depends(container)) -> dict:
    """Herramientas del agente + servidores MCP (descubiertos en vivo) + modelos. Lo usan la web y Teams (/tools)."""
    return await c.capabilities.execute()


class FeedbackRequest(BaseModel):
    run_id: uuid.UUID
    score: int = Field(ge=0, le=1)  # 1 = 👍 · 0 = 👎
    comment: str | None = Field(default=None, max_length=1000)


@app.post("/api/feedback", status_code=204)
async def feedback(
    body: FeedbackRequest, principal: Principal = Depends(current_principal), c: Container = Depends(container)
) -> None:
    """Valoración de un turno (run_id del evento `done`) → feedback en LangSmith."""
    await c.feedback.record(str(body.run_id), body.score, body.comment, principal.user_id, principal.channel)


# ---------- Historial de chats ----------


@app.get("/api/conversations")
async def list_conversations(user_id: str = Depends(current_user), c: Container = Depends(container)) -> dict:
    return {"items": await c.conversations.list_for_user(user_id)}


@app.get("/api/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: str, user_id: str = Depends(current_user), c: Container = Depends(container)
) -> dict:
    try:
        return {"id": conversation_id, "messages": await c.conversations.messages(conversation_id, user_id)}
    except PermissionError as exc:
        raise HTTPException(404, "Conversación no encontrada") from exc


@app.delete("/api/conversations/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: str, user_id: str = Depends(current_user), c: Container = Depends(container)
) -> None:
    try:
        await c.conversations.delete(conversation_id, user_id)
    except PermissionError as exc:
        raise HTTPException(404, "Conversación no encontrada") from exc


@app.get("/api/me/profile")
async def my_profile(user_id: str = Depends(current_user), c: Container = Depends(container)) -> dict:
    return (await c.memory.get_profile(user_id)).to_dict()


@app.delete("/api/me/memory", status_code=204)
async def forget_me(user_id: str = Depends(current_user), c: Container = Depends(container)) -> None:
    await c.memory.forget_user(user_id)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
