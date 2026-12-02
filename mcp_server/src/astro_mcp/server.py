"""Servidor MCP con fuentes científicas externas: OpenAlex y NASA ADS.

Corre como servicio aparte (red interna de Docker) y expone Streamable HTTP en /mcp.
Contrato de respuesta de cada herramienta (JSON):
  {"status": "ok" | "not_configured" | "unavailable", "items": [...], "message": "..."}
"""

from __future__ import annotations

import json
import os

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

OPENALEX_API = "https://api.openalex.org/works"
ADS_API = "https://api.adsabs.harvard.edu/v1/search/query"
MAX_ADS_TERMS = 6
# La latencia de ADS varía de <1 s a >10 s según la consulta: si tarda, el agente sigue con otras fuentes.
ADS_TIMEOUT_S = 6
HEADERS = {"User-Agent": "astro-agent-mvp/0.1 (research prototype)"}

server = MCPServer(
    name="astro-sources",
    instructions="Búsqueda de literatura científica de astrofísica (OpenAlex, que incluye arXiv, y NASA ADS).",
)


def _result(status: str, items: list | None = None, message: str = "") -> str:
    return json.dumps({"status": status, "items": items or [], "message": message}, ensure_ascii=False)


def _abstract(inverted: dict[str, list[int]] | None) -> str:
    """OpenAlex entrega el abstract como índice invertido {palabra: [posiciones]}."""
    if not inverted:
        return ""
    words = sorted((pos, word) for word, positions in inverted.items() for pos in positions)
    return " ".join(w for _, w in words)


@server.tool()
async def search_openalex(query: str, since_year: int | None = None, limit: int = 6) -> str:
    """Busca literatura científica (artículos y preprints de arXiv) en OpenAlex, por relevancia."""
    params = {
        "search": query,
        "per-page": str(min(limit, 20)),
        "select": "id,doi,title,publication_year,cited_by_count,ids,primary_location,abstract_inverted_index,type",
    }
    if since_year:
        params["filter"] = f"from_publication_date:{since_year}-01-01"
    try:
        async with httpx.AsyncClient(timeout=10, headers=HEADERS) as http:
            resp = await http.get(OPENALEX_API, params=params)
            resp.raise_for_status()
    except httpx.HTTPError as exc:
        return _result("unavailable", message=f"OpenAlex no disponible: {exc}")

    items = []
    for w in resp.json().get("results", []):
        arxiv = (w.get("ids") or {}).get("arxiv")
        arxiv_id = arxiv.rsplit("/", 1)[-1] if arxiv else None
        landing = (w.get("primary_location") or {}).get("landing_page_url")
        items.append(
            {
                "id": arxiv_id or w["id"].rsplit("/", 1)[-1],  # cita estable: arXiv ID si existe, si no el W-id
                "title": w.get("title") or "(sin título)",
                "abstract": _abstract(w.get("abstract_inverted_index"))[:2000],
                "year": w.get("publication_year"),
                "citations": w.get("cited_by_count", 0),
                "type": w.get("type"),
                "url": f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else (landing or w.get("doi") or w["id"]),
            }
        )
    return _result("ok", items)


@server.tool()
async def search_ads(query: str, limit: int = 6) -> str:
    """Busca papers revisados por pares en NASA ADS, ordenados por citas."""
    token = os.environ.get("ADS_API_TOKEN")
    if not token:
        return _result("not_configured", message="NASA ADS requiere ADS_API_TOKEN")

    # ADS hace AND de todos los términos: las consultas largas son lentas y suelen dar 0 resultados.
    terms = query.split()[:MAX_ADS_TERMS]
    params = {
        "q": f"{' '.join(terms)} property:refereed",
        "fl": "bibcode,title,year,abstract,citation_count,doi",
        "rows": str(limit),
        "sort": "citation_count desc",
    }
    try:
        async with httpx.AsyncClient(timeout=ADS_TIMEOUT_S, headers=HEADERS) as http:
            resp = await http.get(ADS_API, params=params, headers={"Authorization": f"Bearer {token}"})
            resp.raise_for_status()
    except httpx.HTTPError as exc:
        return _result("unavailable", message=f"ADS no disponible: {exc}")

    items = [
        {
            "id": d["bibcode"],
            "title": (d.get("title") or ["(sin título)"])[0],
            "abstract": d.get("abstract", ""),
            "year": int(d["year"]) if d.get("year") else None,
            "citations": d.get("citation_count", 0),
            "url": f"https://ui.adsabs.harvard.edu/abs/{d['bibcode']}",
        }
        for d in resp.json().get("response", {}).get("docs", [])
    ]
    return _result("ok", items)


def main() -> None:
    allowed = os.environ.get("MCP_ALLOWED_HOSTS", "mcp-server:8001,localhost:8001,127.0.0.1:8001")
    server.run(
        "streamable-http",
        host=os.environ.get("MCP_HOST", "0.0.0.0"),
        port=int(os.environ.get("MCP_PORT", "8001")),
        stateless_http=True,
        transport_security=TransportSecuritySettings(allowed_hosts=allowed.split(",")),
    )


if __name__ == "__main__":
    main()
