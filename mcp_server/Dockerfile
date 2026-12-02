# Servidor MCP (Streamable HTTP en :8001/mcp). Solo se expone en la red interna.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd -m app

USER app
EXPOSE 8001
CMD ["astro-mcp"]
