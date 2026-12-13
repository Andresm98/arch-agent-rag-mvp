# Adaptador de canal Microsoft Teams (ADR-0002). Sin dependencias de ningún proveedor cloud.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd -m app

USER app
EXPOSE 3978
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:3978/health', timeout=2)" || exit 1
# Factory: el servicio arranca aunque Teams aún no esté configurado (bot deshabilitado, health OK).
CMD ["uvicorn", "--factory", "astro_teams.entrypoints.bot.app:create_app", "--host", "0.0.0.0", "--port", "3978", "--proxy-headers", "--forwarded-allow-ips", "*"]
