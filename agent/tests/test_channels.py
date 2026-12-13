"""ADR-0002: contratos del agente para canales de confianza (Teams) sin red ni Supabase."""

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from astro_agent.application.ports import ChannelPrincipal, PlannerStep
from astro_agent.application.use_cases.ask_agent import AskAgentCommand
from astro_agent.application.use_cases.describe_capabilities import DescribeCapabilitiesUseCase
from astro_agent.entrypoints.api.auth import (
    CompositeAuth,
    Principal,
    ServiceChannelAuth,
    parse_principal,
)

from .fakes import FakePlanner, FakeScience, ev
from .test_ask_agent import build

TOKEN = "s3cr3t-token-de-servicio"


class FakeIdentities:
    def __init__(self) -> None:
        self.seen: list[ChannelPrincipal] = []

    async def resolve(self, principal: ChannelPrincipal) -> str:
        self.seen.append(principal)
        return f"user-{principal.external_id}"


class StubWebAuth:
    def applies(self, request) -> bool:
        return True

    async def authenticate(self, request) -> Principal:
        return Principal("web-user", "web")


def make_request(headers: dict[str, str]) -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "method": "POST", "path": "/api/chat", "headers": raw})


def channel_headers(token: str = TOKEN, principal: str = "teams:tenant-1:oid-1") -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "X-Channel-Principal": principal, "X-Channel-Display-Name": "Laura"}


# ---------- parse_principal ----------


def test_parse_principal_ok_and_normalizes_channel():
    p = parse_principal("Teams:tenant-1:00000000-aaaa", " Laura ")
    assert p == ChannelPrincipal("teams", "tenant-1", "00000000-aaaa", "Laura")


@pytest.mark.parametrize("raw", ["teams", "teams:tenant", "teams::oid", ":t:o", ""])
def test_parse_principal_rejects_malformed(raw):
    with pytest.raises(HTTPException) as exc:
        parse_principal(raw)
    assert exc.value.status_code == 400


# ---------- ServiceChannelAuth / CompositeAuth ----------


async def test_service_auth_resolves_shadow_user():
    ids = FakeIdentities()
    auth = ServiceChannelAuth(TOKEN, {"teams"}, ids)
    principal = await auth.authenticate(make_request(channel_headers()))
    assert principal == Principal("user-oid-1", "teams")
    assert ids.seen[0].display_name == "Laura" and ids.seen[0].tenant_id == "tenant-1"


@pytest.mark.parametrize("configured", [None, ""])
async def test_service_auth_disabled_without_token(configured):
    auth = ServiceChannelAuth(configured, {"teams"}, FakeIdentities())
    with pytest.raises(HTTPException) as exc:
        await auth.authenticate(make_request(channel_headers(token="")))
    assert exc.value.status_code == 401


async def test_service_auth_rejects_wrong_token():
    auth = ServiceChannelAuth(TOKEN, {"teams"}, FakeIdentities())
    with pytest.raises(HTTPException) as exc:
        await auth.authenticate(make_request(channel_headers(token="otro")))
    assert exc.value.status_code == 401


async def test_service_auth_rejects_untrusted_channel():
    auth = ServiceChannelAuth(TOKEN, {"teams"}, FakeIdentities())
    with pytest.raises(HTTPException) as exc:
        await auth.authenticate(make_request(channel_headers(principal="slack:t:o")))
    assert exc.value.status_code == 403


async def test_composite_uses_web_auth_without_channel_header():
    auth = CompositeAuth(ServiceChannelAuth(TOKEN, {"teams"}, FakeIdentities()), StubWebAuth())
    assert await auth.authenticate(make_request({"Authorization": "Bearer jwt"})) == Principal("web-user", "web")
    assert (await auth.authenticate(make_request(channel_headers()))).channel == "teams"


# ---------- Capacidades ----------


async def test_capabilities_lists_agent_tools_and_live_mcp_tools():
    caps = await DescribeCapabilitiesUseCase(FakeScience([]), {"planner": "m", "light": "n"}).execute()
    assert {t["name"] for t in caps["agent_tools"]} == {"search_kb", "search_openalex", "search_ads", "recall_user"}
    assert caps["mcp_servers"][0]["status"] == "connected"
    assert [t["name"] for t in caps["mcp_servers"][0]["tools"]] == ["search_openalex", "search_ads"]
    assert caps["models"] == {"planner": "m", "light": "n"}


async def test_capabilities_survives_mcp_down():
    class DownScience(FakeScience):
        async def list_tools(self):
            raise ConnectionError("mcp caído")

    caps = await DescribeCapabilitiesUseCase(DownScience([]), {}).execute()
    assert caps["mcp_servers"][0] == {"name": "astro-mcp", "status": "unavailable", "tools": []}
    assert caps["agent_tools"]  # las herramientas propias se informan igual


# ---------- run_id y canal en el turno ----------


async def test_done_carries_run_id_and_trace_has_channel():
    uc, _ = build(FakePlanner([PlannerStep(text="listo")]), [{"sufficient": True}], "SH0ES [a1].", [ev("a1", "sh0es")])
    events = [e async for e in uc.execute(AskAgentCommand("u1", "c1", "¿H0?", channel="teams"))]
    done = next(e for e in events if e.type == "done")
    uuid.UUID(done.data["run_id"])  # es un UUID válido
    span = uc._tracer.spans[0]
    assert span["run_id"] == done.data["run_id"] and span["metadata"]["channel"] == "teams"


# ---------- API: /api/agent/capabilities y /api/feedback ----------


class _Feedback:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def record(self, run_id, score, comment, user_id, channel) -> bool:
        self.calls.append((run_id, score, comment, user_id, channel))
        return True


class _Container:
    def __init__(self) -> None:
        self.capabilities = DescribeCapabilitiesUseCase(FakeScience([]), {"planner": "m", "light": "n"})
        self.feedback = _Feedback()


@pytest.fixture
def client(monkeypatch):
    # main.py lee Settings al importarse (CORS): valores ficticios, nunca se conecta a Supabase.
    monkeypatch.setenv("SUPABASE_URL", "http://supabase.invalid")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "test")
    from astro_agent.config import get_settings

    get_settings.cache_clear()
    from astro_agent.entrypoints.api.main import app

    app.state.container = _Container()
    app.state.auth = CompositeAuth(ServiceChannelAuth(TOKEN, {"teams"}, FakeIdentities()), StubWebAuth())
    return TestClient(app)  # sin `with`: no corre el lifespan (no toca Supabase)


def test_api_capabilities_with_channel_auth(client):
    r = client.get("/api/agent/capabilities", headers=channel_headers())
    assert r.status_code == 200 and r.json()["mcp_servers"][0]["status"] == "connected"


def test_api_channel_auth_rejects_bad_token(client):
    assert client.get("/api/agent/capabilities", headers=channel_headers(token="x")).status_code == 401


def test_api_feedback_records_score_with_channel(client):
    run_id = str(uuid.uuid4())
    r = client.post("/api/feedback", json={"run_id": run_id, "score": 1}, headers=channel_headers())
    assert r.status_code == 204
    assert client.app.state.container.feedback.calls == [(run_id, 1, None, "user-oid-1", "teams")]


@pytest.mark.parametrize("body", [{"run_id": "no-es-uuid", "score": 1}, {"run_id": str(uuid.uuid4()), "score": 5}])
def test_api_feedback_validates_body(client, body):
    assert client.post("/api/feedback", json=body, headers=channel_headers()).status_code == 422


async def test_langsmith_feedback_sends_session_and_trace_ids(monkeypatch):
    """LangSmith ≥ 0.16: feedback sin session_id está deprecado (y falla en despliegues SmithDB)."""
    import types

    from astro_agent.infrastructure.tracing import langsmith_feedback as lf

    calls: dict = {}

    class FakeClient:
        def read_project(self, project_name):
            calls["project_name"] = project_name
            return types.SimpleNamespace(id="proj-123")

        def create_feedback(self, run_id, **kw):
            calls.setdefault("feedback", []).append((run_id, kw))

    monkeypatch.setattr("langsmith.Client", FakeClient)
    fb = lf.LangSmithFeedback("astro-agent")
    assert await fb.record("run-1", 1, None, "u1", "teams") is True
    assert await fb.record("run-2", 0, "mal", "u1", "teams") is True
    assert calls["project_name"] == "astro-agent"
    run_id, kw = calls["feedback"][0]
    assert run_id == "run-1" and kw["session_id"] == "proj-123" and kw["trace_id"] == "run-1"
    assert kw["key"] == "user_score" and kw["source_info"] == {"channel": "teams", "user_id": "u1"}
