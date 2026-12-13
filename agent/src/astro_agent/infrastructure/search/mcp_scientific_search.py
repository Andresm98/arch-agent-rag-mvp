"""Adaptador ScientificSearchPort: cliente MCP hacia el servicio `mcp_server` (Streamable HTTP)."""

from __future__ import annotations

import json
from typing import Any

from mcp import Client

from astro_agent.application.ports import SourceNotConfigured
from astro_agent.domain.models import Evidence


class MCPScientificSearch:
    def __init__(self, server_url: str) -> None:
        self._url = server_url

    async def search_openalex(self, query: str, since_year: int | None, limit: int) -> list[Evidence]:
        items = await self._call("search_openalex", {"query": query, "since_year": since_year, "limit": limit})
        return [
            Evidence(
                ref=i["id"],
                title=i["title"],
                content=f"{i.get('abstract') or '(sin abstract)'}\nNúmero de citas (OpenAlex): {i.get('citations', 0)}",
                origin="openalex",
                year=i.get("year"),
                source_type="preprint" if i.get("type") == "preprint" else "paper",
                url=i.get("url"),
            )
            for i in items
        ]

    async def search_ads(self, query: str, limit: int) -> list[Evidence]:
        items = await self._call("search_ads", {"query": query, "limit": limit})
        return [
            Evidence(
                ref=i["id"],
                title=i["title"],
                content=f"{i.get('abstract', '')}\nNúmero de citas (NASA ADS): {i.get('citations', 0)}",
                origin="ads",
                year=i.get("year"),
                source_type="paper",
                url=i.get("url"),
            )
            for i in items
        ]

    async def list_tools(self) -> list[dict[str, str]]:
        """Herramientas que publica el servidor MCP (las descubre en vivo: no hay lista fija)."""
        async with Client(self._url) as client:
            result = await client.list_tools()
        return [{"name": t.name, "description": _first_line(t.description)} for t in result.tools]

    async def _call(self, tool: str, args: dict[str, Any]) -> list[dict[str, Any]]:
        async with Client(self._url) as client:
            result = await client.call_tool(tool, {k: v for k, v in args.items() if v is not None})
        if result.is_error:
            raise RuntimeError(_text(result.content))
        payload = json.loads(_text(result.content))
        match payload.get("status", "ok"):
            case "not_configured":
                raise SourceNotConfigured(payload.get("message", tool))
            case "unavailable":
                raise RuntimeError(payload.get("message", f"{tool} no disponible"))
        return payload["items"]


def _first_line(text: str | None) -> str:
    lines = (text or "").strip().splitlines()
    return lines[0] if lines else ""


def _text(content: list[Any]) -> str:
    return "".join(getattr(c, "text", "") for c in content)
