"""Adaptador de entrada HTTP: FastAPI + Server-Sent Events."""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from astro_agent.application.use_cases.ask_agent import AskAgentCommand
from astro_agent.config import get_settings
from astro_agent.container import Container, build_container

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.container = await build_container(get_settings())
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


async def current_user(authorization: str = Header(default=""), c: Container = Depends(container)) -> str:
    """Valida el JWT de Supabase Auth y devuelve el user_id."""
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(401, "Falta el token")
    try:
        res = await c.db.auth.get_user(token)
    except Exception as exc:
        raise HTTPException(401, "Token inválido") from exc
    if not res or not res.user:
        raise HTTPException(401, "Token inválido")
    return res.user.id


_hits: dict[str, deque[float]] = defaultdict(deque)


def rate_limit(user_id: str = Depends(current_user), c: Container = Depends(container)) -> str:
    now, window = time.monotonic(), _hits[user_id]
    while window and now - window[0] > 60:
        window.popleft()
    if len(window) >= c.settings.rate_limit_per_minute:
        raise HTTPException(429, "Demasiadas consultas, espera un minuto")
    window.append(now)
    return user_id


class ChatRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    conversation_id: str | None = None


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.post("/api/chat")
async def chat(body: ChatRequest, user_id: str = Depends(rate_limit), c: Container = Depends(container)):
    cmd = AskAgentCommand(user_id, body.conversation_id or str(uuid.uuid4()), body.question)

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
