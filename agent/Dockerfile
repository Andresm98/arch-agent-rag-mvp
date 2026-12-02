# Servicio del agente.
#   target `runtime` (por defecto): API del agente.
#   target `studio`: servidor de LangGraph Studio (`langgraph dev`) sobre el mismo código.
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY pyproject.toml langgraph.json ./
COPY src ./src
COPY scripts ./scripts
RUN pip install --no-cache-dir . && useradd -m app

# ---- LangGraph Studio (solo desarrollo: docker compose --profile studio up)
FROM base AS studio
RUN pip install --no-cache-dir "langgraph-cli[inmem]>=0.4,<0.5" \
 && mkdir -p /app/.langgraph_api && chown -R app:app /app/.langgraph_api
USER app
EXPOSE 2024
CMD ["langgraph", "dev", "--host", "0.0.0.0", "--port", "2024", "--no-browser", "--no-reload", "--config", "/app/langgraph.json"]

# ---- API del agente (imagen por defecto)
FROM base AS runtime
USER app
EXPOSE 8000
CMD ["uvicorn", "astro_agent.entrypoints.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
