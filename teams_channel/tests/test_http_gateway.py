import json

import httpx
import pytest

from astro_teams.application.ports import AgentError, AgentNotFound, AgentRateLimited, AgentUnauthorized
from astro_teams.infrastructure.agent.http_sse_gateway import HttpSseAgentGateway, SseParser
from tests.fakes import CAPABILITIES, WHO


def test_sse_parser_handles_multiline_comments_and_crlf():
    p = SseParser()
    lines = [
        ": keepalive",
        "event: token\r",
        'data: {"text":',
        'data: "hola"}',
        "",
        "event: done",
        'data: {"run_id": "r"}',
    ]
    events = p.feed(lines) + p.close()
    assert [(e.type, e.data) for e in events] == [("token", {"text": "hola"}), ("done", {"run_id": "r"})]


def test_sse_parser_discards_invalid_json():
    p = SseParser()
    assert p.feed(["event: x", "data: {no json", ""]) == []


def _sse(*pairs: tuple[str, dict]) -> bytes:
    return "".join(f"event: {t}\ndata: {json.dumps(d)}\n\n" for t, d in pairs).encode()


def _gateway(handler) -> HttpSseAgentGateway:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://api:8000")
    return HttpSseAgentGateway("http://api:8000", "svc-token", http=client)


async def test_chat_sends_channel_auth_and_parses_stream():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        seen["path"] = request.url.path
        body = _sse(
            ("conversation", {"conversation_id": "c1"}), ("token", {"text": "Hola"}), ("done", {"run_id": "r1"})
        )
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    gw = _gateway(handler)
    events = [e async for e in gw.chat(WHO, "¿Qué es H0?", None)]
    assert [e.type for e in events] == ["conversation", "token", "done"]
    assert seen["path"] == "/api/chat"
    assert seen["body"] == {"question": "¿Qué es H0?", "conversation_id": None}
    assert seen["headers"]["authorization"] == "Bearer svc-token"
    assert seen["headers"]["x-channel-principal"] == f"teams:{WHO.tenant_id}:{WHO.external_id}"
    assert seen["headers"]["x-channel-display-name"] == "Laura"


@pytest.mark.parametrize(
    ("status", "exc"),
    [
        (401, AgentUnauthorized),
        (403, AgentUnauthorized),
        (429, AgentRateLimited),
        (404, AgentNotFound),
        (500, AgentError),
    ],
)
async def test_chat_maps_http_errors(status, exc):
    gw = _gateway(lambda r: httpx.Response(status, json={"detail": "x"}))
    with pytest.raises(exc):
        [e async for e in gw.chat(WHO, "pregunta", None)]


async def test_network_error_becomes_agent_error():
    def handler(request):
        raise httpx.ConnectError("boom")

    gw = _gateway(handler)
    with pytest.raises(AgentError):
        await gw.capabilities(WHO)


async def test_json_endpoints_follow_contract():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, request.content and json.loads(request.content)))
        if request.url.path == "/api/agent/capabilities":
            return httpx.Response(200, json=CAPABILITIES)
        if request.url.path == "/api/conversations":
            return httpx.Response(200, json={"items": [{"id": "c1"}]})
        return httpx.Response(204)

    gw = _gateway(handler)
    assert (await gw.capabilities(WHO))["mcp_servers"][0]["name"] == "astro-mcp"
    assert await gw.conversations(WHO) == [{"id": "c1"}]
    await gw.forget(WHO)
    await gw.feedback(WHO, "run-1", 1, "útil")
    assert ("DELETE", "/api/me/memory", b"") in [(m, p, c or b"") for m, p, c in calls]
    assert ("POST", "/api/feedback", {"run_id": "run-1", "score": 1, "comment": "útil"}) in calls
