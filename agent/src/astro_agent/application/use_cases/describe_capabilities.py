"""Caso de uso: qué puede hacer el agente (herramientas propias + servidores MCP en vivo).

Una sola fuente de verdad para cualquier canal: la web y Teams (`/tools`) muestran lo mismo.
Si el servidor MCP publica una herramienta nueva, aparece sola: se descubre con `list_tools()`.
"""

from __future__ import annotations

import logging
from typing import Any

from astro_agent.application.ports import ScientificSearchPort
from astro_agent.application.use_cases.agent_tools import TOOL_SOURCES, build_tool_specs

log = logging.getLogger(__name__)

MCP_SERVER_NAME = "astro-mcp"


class DescribeCapabilitiesUseCase:
    def __init__(self, science: ScientificSearchPort, models: dict[str, str]) -> None:
        self._science = science
        self._models = models

    async def execute(self) -> dict[str, Any]:
        agent_tools = [
            {"name": s.name, "description": s.description, "source": TOOL_SOURCES.get(s.name, "agent")}
            for s in build_tool_specs([])
        ]
        try:
            mcp_tools = await self._science.list_tools()
            server = {"name": MCP_SERVER_NAME, "status": "connected", "tools": mcp_tools}
        except Exception as exc:  # una fuente caída nunca rompe la respuesta
            log.warning("MCP list_tools no disponible: %s", exc)
            server = {"name": MCP_SERVER_NAME, "status": "unavailable", "tools": []}
        return {"agent_tools": agent_tools, "mcp_servers": [server], "models": dict(self._models)}
