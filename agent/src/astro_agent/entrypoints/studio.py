"""Adaptador de entrada para LangGraph Studio (`langgraph dev`).

Studio carga `graph` (ver agent/langgraph.json): construye el agente real UNA vez (Supabase, servicio RAG,
servidor MCP, OpenAI, LangSmith) y entrega el grafo LangGraph con un runtime propio por ejecución.
Así se ve el agente operando nodo a nodo, con el estado de cada paso, contra los servicios reales.
"""

from __future__ import annotations

import asyncio

from langchain_core.runnables import RunnableConfig

from astro_agent.config import get_settings
from astro_agent.container import Container, build_container

_container: Container | None = None
_lock = asyncio.Lock()


async def _get_container() -> Container:
    global _container
    async with _lock:
        if _container is None:
            _container = await build_container(get_settings())
    return _container


async def graph(config: RunnableConfig):
    """Factory que invoca LangGraph Studio en cada ejecución."""
    container = await _get_container()
    return container.ask_agent.graph_for_run()
