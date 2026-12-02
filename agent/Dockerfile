# Servicio del agente. La misma imagen corre la API y el ingest-worker (cambia el comando).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
COPY scripts ./scripts
RUN pip install --no-cache-dir . && useradd -m app

USER app
EXPOSE 8000
CMD ["uvicorn", "astro_agent.entrypoints.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
