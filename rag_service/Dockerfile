# Servicio RAG. La misma imagen corre la API interna (R/A/G + ingesta en vivo) y el worker de indexado.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd -m app

USER app
EXPOSE 8002
CMD ["uvicorn", "astro_rag.entrypoints.api.main:app", "--host", "0.0.0.0", "--port", "8002"]
