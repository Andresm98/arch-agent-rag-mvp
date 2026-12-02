"""Tests del servidor MCP en proceso (sin red: se simulan las APIs externas)."""

import json

import httpx
import pytest
from mcp import Client

from astro_mcp import server as srv

OPENALEX = {
    "results": [
        {
            "id": "https://openalex.org/W1",
            "title": "Status of the Hubble Constant with JWST",
            "publication_year": 2024,
            "cited_by_count": 42,
            "ids": {"arxiv": "https://arxiv.org/abs/2408.06153"},
            "abstract_inverted_index": {"TRGB": [0], "distances": [1], "agree": [2]},
            "type": "preprint",
        },
        {
            "id": "https://openalex.org/W2",
            "title": "Sin arXiv",
            "publication_year": 2025,
            "ids": {},
            "primary_location": {"landing_page_url": "https://journal.org/x"},
        },
    ]
}


@pytest.fixture
def fake_http(monkeypatch):
    def install(handler):
        real = httpx.AsyncClient

        def factory(*args, **kwargs):
            return real(*args, transport=httpx.MockTransport(handler), **kwargs)

        monkeypatch.setattr(srv.httpx, "AsyncClient", factory)

    return install


async def call(tool: str, args: dict) -> dict:
    async with Client(srv.server) as client:
        result = await client.call_tool(tool, args)
    return json.loads("".join(c.text for c in result.content))


async def test_lists_both_tools():
    async with Client(srv.server) as client:
        names = {t.name for t in (await client.list_tools()).tools}
    assert names == {"search_openalex", "search_ads"}


async def test_openalex_rebuilds_abstract_and_prefers_arxiv_id(fake_http):
    seen = {}

    def handler(req):
        seen["filter"] = req.url.params.get("filter")
        return httpx.Response(200, json=OPENALEX)

    fake_http(handler)
    out = await call("search_openalex", {"query": "hubble", "since_year": 2024})
    assert out["status"] == "ok" and seen["filter"] == "from_publication_date:2024-01-01"
    first, second = out["items"]
    assert first["id"] == "2408.06153" and first["abstract"] == "TRGB distances agree"
    assert first["url"] == "https://arxiv.org/abs/2408.06153"
    assert second["id"] == "W2" and second["url"] == "https://journal.org/x"


async def test_openalex_reports_unavailable(fake_http):
    fake_http(lambda req: httpx.Response(503))
    out = await call("search_openalex", {"query": "hubble"})
    assert out["status"] == "unavailable" and out["items"] == []


async def test_ads_without_token_is_not_configured(monkeypatch):
    monkeypatch.delenv("ADS_API_TOKEN", raising=False)
    out = await call("search_ads", {"query": "hubble"})
    assert out["status"] == "not_configured"


async def test_ads_trims_long_queries(fake_http, monkeypatch):
    monkeypatch.setenv("ADS_API_TOKEN", "x")
    seen = {}

    def handler(req):
        seen["q"] = req.url.params["q"]
        return httpx.Response(200, json={"response": {"docs": []}})

    fake_http(handler)
    await call("search_ads", {"query": "a b c d e f g h i j"})
    assert seen["q"] == "a b c d e f property:refereed"
