"""Adaptador del agente: HTTP + SSE contra `api` (red interna; nunca pasa por Caddy, ADR-0002 §6.1)."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Iterable
from typing import Any

import httpx

from astro_teams.application.ports import AgentError, AgentNotFound, AgentRateLimited, AgentUnauthorized
from astro_teams.domain.models import AgentEvent, ChannelPrincipal

log = logging.getLogger("teams.agent")


class SseParser:
    """Parser SSE incremental y tolerante (líneas `event:`/`data:` multilínea, comentarios, CRLF)."""

    def __init__(self) -> None:
        self._event: str | None = None
        self._data: list[str] = []

    def feed(self, lines: Iterable[str]) -> list[AgentEvent]:
        out: list[AgentEvent] = []
        for raw in lines:
            line = raw.rstrip("\r")
            if line == "":
                if ev := self._dispatch():
                    out.append(ev)
                continue
            if line.startswith(":"):
                continue
            field, _, value = line.partition(":")
            value = value[1:] if value.startswith(" ") else value
            if field == "event":
                self._event = value
            elif field == "data":
                self._data.append(value)
        return out

    def close(self) -> list[AgentEvent]:
        ev = self._dispatch()
        return [ev] if ev else []

    def _dispatch(self) -> AgentEvent | None:
        if not self._data:
            self._event = None
            return None
        payload = "\n".join(self._data)
        event_type = self._event or "message"
        self._event, self._data = None, []
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            log.warning("evento SSE con JSON inválido descartado (%s)", event_type)
            return None
        return AgentEvent(event_type, data if isinstance(data, dict) else {"value": data})


class HttpSseAgentGateway:
    """Implementa AgentGatewayPort con el contrato de la web + autenticación de canal de confianza."""

    def __init__(self, base_url: str, service_token: str, http: httpx.AsyncClient | None = None) -> None:
        self._token = service_token
        self._http = http or httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=httpx.Timeout(connect=5.0, read=180.0, write=10.0, pool=5.0),
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    def _headers(self, who: ChannelPrincipal) -> dict[str, str]:
        h = {"Authorization": f"Bearer {self._token}", "X-Channel-Principal": who.header_value}
        if who.display_name:
            # Las cabeceras HTTP son latin-1: se descarta lo que no se pueda codificar.
            h["X-Channel-Display-Name"] = who.display_name.encode("latin-1", "ignore").decode("latin-1")[:120]
        return h

    async def chat(
        self, who: ChannelPrincipal, question: str, conversation_id: str | None
    ) -> AsyncIterator[AgentEvent]:
        body = {"question": question, "conversation_id": conversation_id}
        headers = {**self._headers(who), "Accept": "text/event-stream"}
        try:
            async with self._http.stream("POST", "/api/chat", json=body, headers=headers) as r:
                if r.status_code >= 400:
                    await r.aread()
                    _raise_for(r)
                parser = SseParser()
                async for line in r.aiter_lines():
                    for ev in parser.feed([line]):
                        yield ev
                for ev in parser.close():
                    yield ev
        except httpx.HTTPError as exc:
            raise AgentError(str(type(exc).__name__)) from exc

    async def capabilities(self, who: ChannelPrincipal) -> dict[str, Any]:
        return await self._json("GET", "/api/agent/capabilities", who)

    async def profile(self, who: ChannelPrincipal) -> dict[str, Any]:
        return await self._json("GET", "/api/me/profile", who)

    async def forget(self, who: ChannelPrincipal) -> None:
        await self._json("DELETE", "/api/me/memory", who)

    async def conversations(self, who: ChannelPrincipal) -> list[dict[str, Any]]:
        res = await self._json("GET", "/api/conversations", who)
        return list(res.get("items") or [])

    async def feedback(self, who: ChannelPrincipal, run_id: str, score: int, comment: str | None) -> None:
        await self._json("POST", "/api/feedback", who, {"run_id": run_id, "score": score, "comment": comment})

    async def _json(self, method: str, path: str, who: ChannelPrincipal, body: dict | None = None) -> dict[str, Any]:
        try:
            r = await self._http.request(method, path, json=body, headers=self._headers(who))
        except httpx.HTTPError as exc:
            raise AgentError(str(type(exc).__name__)) from exc
        if r.status_code >= 400:
            _raise_for(r)
        if r.status_code == 204 or not r.content:
            return {}
        data = r.json()
        return data if isinstance(data, dict) else {"items": data}


def _raise_for(r: httpx.Response) -> None:
    log.warning("agente respondió %s en %s", r.status_code, r.request.url.path)
    if r.status_code in (401, 403):
        raise AgentUnauthorized(str(r.status_code))
    if r.status_code == 429:
        raise AgentRateLimited("429")
    if r.status_code == 404:
        raise AgentNotFound("404")
    raise AgentError(str(r.status_code))
