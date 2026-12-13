"""Integración de punta a punta del adaptador (mismo método que el spike F0, ADR-0002 §18).

App FastAPI REAL del bot (Agents SDK, modo anónimo) + conector falso que hace de Bot Service/Teams y registra cada
actividad que el bot envía + agente fake inyectado en el contenedor. Sin red externa ni credenciales.
"""

from __future__ import annotations

import asyncio
import itertools
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from astro_teams.config import Settings
from astro_teams.container import build_container
from astro_teams.entrypoints.bot.app import create_app
from astro_teams.infrastructure.persistence.conversation_map import InMemoryConversationMap
from tests.fakes import RUN_ID, FakeAgent

ANON_ENV = {"CONNECTIONS__SERVICE_CONNECTION__SETTINGS__ANONYMOUS_ALLOWED": "true"}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Server(uvicorn.Server):
    def install_signal_handlers(self) -> None:  # hilos secundarios no pueden instalar señales
        pass


def _serve(app: FastAPI) -> tuple[_Server, int]:
    port = _free_port()
    server = _Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    return server, port


@pytest.fixture(scope="module")
def stack():
    received: list[dict] = []
    rejected: list[dict] = []
    streamed: dict[str, str] = {}  # texto ya transmitido por conversación (regla de Teams, ver abajo)
    connector = FastAPI()

    @connector.post("/v3/conversations/{cid}/activities")
    @connector.post("/v3/conversations/{cid}/activities/{aid}")
    async def capture(cid: str, request: Request, aid: str | None = None):
        body = await request.json()
        kind = next((e.get("streamType") for e in body.get("entities") or [] if e.get("streamType")), None)
        if kind in ("streaming", "final"):
            # Como Teams real: cada actualización y el mensaje final deben CONTENER lo ya transmitido.
            text, before = body.get("text") or "", streamed.get(cid, "")
            if not text.startswith(before):
                rejected.append(body)
                return JSONResponse(
                    status_code=403,
                    content={
                        "error": {
                            "code": "ContentStreamNotAllowed",
                            "message": "Request streamed content should contain the previously streamed content",
                        }
                    },
                )
            streamed[cid] = "" if kind == "final" else text
        received.append(body)
        return {"id": f"act-{len(received)}"}

    @connector.put("/v3/conversations/{cid}/activities/{aid}")
    async def update(cid: str, aid: str, request: Request):
        received.append({"__update__": aid, **(await request.json())})
        return {"id": aid}

    agent = FakeAgent()
    settings = Settings(agent_url="http://unused", agent_service_token="t", web_url="https://astro.example")
    container = build_container(settings, agent=agent, conversations=InMemoryConversationMap())
    bot = create_app(settings=settings, container=container, env=ANON_ENV)

    conn_server, conn_port = _serve(connector)
    bot_server, bot_port = _serve(bot)
    yield {
        "received": received,
        "rejected": rejected,
        "agent": agent,
        "bot": f"http://127.0.0.1:{bot_port}",
        "connector": conn_port,
    }
    conn_server.should_exit = bot_server.should_exit = True


_ids = itertools.count(1)


def _activity(stack, text, conv_type="personal", **extra) -> dict:
    act = {
        "type": "message",
        "id": f"in-{next(_ids)}",  # Teams nunca repite ids: un id repetido es un reintento (se descarta)
        "text": text,
        "channelId": "msteams",
        "serviceUrl": f"http://127.0.0.1:{stack['connector']}/",
        "from": {"id": "29:user", "name": "Laura", "aadObjectId": "00000000-0000-0000-0000-000000000001"},
        "recipient": {"id": "28:bot", "name": "Astro Agent"},
        "conversation": {"id": f"a:conv-{conv_type}", "conversationType": conv_type, "tenantId": "tenant-1"},
    }
    act.update(extra)
    return act


async def _quiet(stack, quiet: float, limit: float = 30) -> None:
    """Espera a que el conector falso no reciba nada durante `quiet` s.

    El turno corre en segundo plano y el SDK envía como mucho una actividad del stream por segundo, así que una
    espera fija no sirve: se espera al silencio (`quiet` > 1 s cuando hay stream).
    """
    received, seen, last = stack["received"], -1, time.monotonic()
    deadline = last + limit
    while time.monotonic() < deadline:
        if len(received) != seen:
            seen, last = len(received), time.monotonic()
        elif time.monotonic() - last >= quiet:
            return
        await asyncio.sleep(0.1)


async def _post(stack, activity, settle: float = 1.5) -> tuple[int, list[dict]]:
    stack["received"].clear()
    stack["rejected"].clear()
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(f"{stack['bot']}/teams/messages", json=activity)
    await _quiet(stack, settle)
    return r.status_code, list(stack["received"])


def _stream_types(acts: list[dict]) -> list[str | None]:
    return [next((e.get("streamType") for e in a.get("entities") or [] if e.get("streamType")), None) for a in acts]


async def test_health_endpoints(stack):
    async with httpx.AsyncClient() as c:
        for path in ("/health", "/teams/health"):
            body = (await c.get(stack["bot"] + path)).json()
            assert body["status"] == "ok" and body["teams_configured"] is True


async def test_personal_chat_streams_and_closes_with_citations_ai_label_feedback_and_card(stack):
    status, acts = await _post(stack, _activity(stack, "¿Por qué no coinciden las mediciones de H0?"), settle=2)
    assert status in (200, 202)
    kinds = _stream_types(acts)
    assert kinds[0] == "informative" and kinds[-1] == "final"
    informatives = [a["text"] for a, k in zip(acts, kinds, strict=True) if k == "informative"]
    assert informatives[0] == "📚 Cargando tu contexto…"
    assert any("NASA ADS" in t for t in informatives)

    final = acts[-1]
    assert final["text"] == "Planck da H0 ≈ 67 [1]; SH0ES da ≈ 73 [2] y CCHP ≈ 70 [3]."
    ai = next(e for e in final["entities"] if e.get("type") == "https://schema.org/Message")
    assert "AIGeneratedContent" in ai["additionalType"]
    positions = sorted((c["position"], c["appearance"]["name"]) for c in ai["citation"])
    assert positions == [(1, "Planck 2018"), (2, "Riess et al. 2022"), (3, "Freedman et al. 2024")]
    assert final["channelData"]["feedbackLoop"]["type"] == "default"
    assert final["attachments"][0]["contentType"] == "application/vnd.microsoft.card.adaptive"


async def test_channel_without_mention_is_ignored(stack):
    _, acts = await _post(stack, _activity(stack, "hablando de otra cosa", conv_type="channel"), settle=0.5)
    assert acts == []


async def test_channel_with_mention_gets_one_complete_message(stack):
    mention = {
        "type": "mention",
        "mentioned": {"id": "28:bot", "name": "Astro Agent"},
        "text": "<at>Astro Agent</at>",
    }
    act = _activity(
        stack, "<at>Astro Agent</at> ¿qué dice JWST sobre las Cefeidas?", conv_type="channel", entities=[mention]
    )
    _, acts = await _post(stack, act, settle=2)
    assert len(acts) == 1  # sin streaming en canales (ADR-0002 §8.3)
    msg = acts[0]
    assert msg["type"] == "message" and "[1]" in msg["text"] and "<at>" not in msg["text"]
    ai = next(e for e in msg["entities"] if e.get("type") == "https://schema.org/Message")
    assert len(ai["citation"]) == 3
    assert msg["attachments"][0]["contentType"] == "application/vnd.microsoft.card.adaptive"
    question = stack["agent"].called("chat")[-1][1]
    assert question == "¿qué dice JWST sobre las Cefeidas?"


async def test_tools_command_returns_capabilities_card(stack):
    _, acts = await _post(stack, _activity(stack, "/tools"), settle=1)
    assert len(acts) == 1
    card = acts[0]["attachments"][0]["content"]
    assert "Capacidades" in card["body"][0]["text"]
    assert any("search_ads" in (b.get("text") or "") for b in card["body"])


async def test_feedback_invoke_returns_200_and_reaches_agent(stack):
    await _post(stack, _activity(stack, "Pregunta para luego valorar"), settle=2)
    invoke = _activity(
        stack,
        None,
        type="invoke",
        name="message/submitAction",
        replyToId="act-x",
        value={"actionName": "feedback", "actionValue": {"reaction": "like", "feedback": '{"feedbackText":"clara"}'}},
    )
    status, _ = await _post(stack, invoke, settle=0.5)
    assert status == 200
    assert stack["agent"].called("feedback")[-1] == (RUN_ID, 1, "clara")


async def test_forget_card_action(stack):
    act = _activity(stack, None, value={"action": "forget_confirm"})
    _, acts = await _post(stack, act, settle=1)
    assert stack["agent"].called("forget")
    assert "olvidé" in acts[0]["text"]


async def test_disabled_bot_answers_503_but_health_ok():
    settings = Settings(agent_service_token="")
    app = create_app(settings=settings, container=build_container(settings, agent=FakeAgent()), env={})
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://bot") as c:
        assert (await c.post("/teams/messages", json={})).status_code == 503
        health = (await c.get("/teams/health")).json()
    assert health["teams_configured"] is False and health["agent_token_configured"] is False


async def test_client_id_without_secret_keeps_bot_disabled():
    env = {
        "CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTID": "app-id",
        "CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTSECRET": "",
    }
    settings = Settings()
    app = create_app(settings=settings, container=build_container(settings, agent=FakeAgent()), env=env)
    assert app.state.teams_enabled is False


@pytest.mark.parametrize("conv_type", ["personal", "channel"])
async def test_citations_respect_teams_limits(stack, conv_type):
    """Microsoft Learn (AI content labels): máx. 20 citas, name ≤ 80 y abstract ≤ 160; si no, Teams responde 400."""
    from tests.fakes import turn_events

    long_title = "A Comprehensive Measurement of the Local Value of the Hubble Constant " * 3
    items = [
        {"ref": f"R{i}", "title": f"{i} {long_title}", "url": None, "year": 2024, "origin": "x" * 300}
        for i in range(25)
    ]
    tokens = [" ".join(f"[R{i}]" for i in range(25))]
    original, stack["agent"].events = stack["agent"].events, turn_events(tokens, items)
    try:
        act = _activity(stack, "muchas citas", conv_type=conv_type)
        if conv_type == "channel":
            act["text"] = "<at>Astro Agent</at> muchas citas"
            act["entities"] = [
                {
                    "type": "mention",
                    "mentioned": {"id": "28:bot", "name": "Astro Agent"},
                    "text": "<at>Astro Agent</at>",
                }
            ]
        _, acts = await _post(stack, act, settle=2)
    finally:
        stack["agent"].events = original
    final = acts[-1]
    ai = next(e for e in final["entities"] if e.get("type") == "https://schema.org/Message")
    assert len(ai["citation"]) == 20
    assert all(len(c["appearance"]["name"]) <= 80 for c in ai["citation"])
    assert all(len(c["appearance"].get("abstract") or "") <= 160 for c in ai["citation"])


async def test_post_returns_immediately_while_turn_runs_in_background(stack):
    """Microsoft Learn: más de 15 s sin responder → Teams reintenta. El POST no espera al turno del agente."""

    stack["received"].clear()
    t0 = time.perf_counter()
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(f"{stack['bot']}/teams/messages", json=_activity(stack, "pregunta lenta"))
    elapsed = time.perf_counter() - t0
    assert r.status_code in (200, 202) and elapsed < 2
    await _quiet(stack, 2)
    assert _stream_types(stack["received"])[-1] == "final"  # el turno terminó igual en segundo plano


async def test_teams_retry_with_same_activity_id_is_ignored(stack):
    act = _activity(stack, "¿H0?")
    _, first = await _post(stack, act, settle=2)
    calls = len(stack["agent"].called("chat"))
    _, retry = await _post(stack, act, settle=1.5)  # mismo id: reintento de Teams
    assert first and retry == []
    assert len(stack["agent"].called("chat")) == calls


async def test_stream_is_never_rewritten_even_if_rag_drops_a_reference(stack):
    """Teams real (2026-12-13): 403 ContentStreamNotAllowed si el final no contiene lo ya transmitido.

    El agente cita [W9999] (que el RAG descarta) y deja un espacio antes del punto: antes, el canal "limpiaba" el
    texto al cerrar y Teams rechazaba el final (sin citas, etiqueta IA, feedback ni tarjeta).
    """
    from tests.fakes import CITATION_ITEMS, turn_events

    tokens = ["Planck da H0 ≈ 67 [W1001] y algo dudoso [W9999] .", " SH0ES da ≈ 73 [W2002]."]
    original = stack["agent"].events
    stack["agent"].events = turn_events(tokens, CITATION_ITEMS)
    try:
        _, acts = await _post(stack, _activity(stack, "pregunta con referencia descartada"), settle=2)
    finally:
        stack["agent"].events = original
    assert stack["rejected"] == []
    final = acts[-1]
    assert _stream_types(acts)[-1] == "final"
    assert final["text"] == "Planck da H0 ≈ 67 [1] y algo dudoso [2] . SH0ES da ≈ 73 [3]."
    ai = next(e for e in final["entities"] if "AIGeneratedContent" in (e.get("additionalType") or []))
    names = [c["appearance"]["name"] for c in sorted(ai["citation"], key=lambda c: c["position"])]
    assert names[1] == "Referencia no verificada" and len(names) == 3
    assert final.get("attachments")  # la tarjeta del reporte llega con el mensaje final
