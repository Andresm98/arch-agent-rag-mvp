# teams_channel · adaptador de canal Microsoft Teams

Servicio `teams-channel` del [ADR-0002](../docs/adr/0002-integracion-microsoft-teams.md). Recibe las Activities de
Teams (Microsoft 365 Agents SDK + FastAPI), habla con el agente por el **mismo contrato SSE que la web**
(`POST /api/chat`) y pinta el turno en Teams: fases como actualizaciones informativas, texto en streaming, citas
nativas, etiqueta "Generado por IA", 👍/👎 y la tarjeta *Reporte del turno*.

No conoce el grafo, el RAG ni el MCP, y **no depende de ningún proveedor cloud**: solo HTTP, SSE y Postgres
(guardarraíles G1–G6 en `pyproject.toml`, `src/astro_teams/{domain,application}/ruff.toml` y `tests/test_guardrails.py`).

```
src/astro_teams/
├─ domain/          ChannelPrincipal, Command, TurnView, numeración de citas   (Python puro)
├─ application/     puertos + casos de uso: handle_message · handle_command · handle_feedback
├─ infrastructure/  agent/ (HTTP+SSE) · persistence/ (asyncpg | memoria) · teams/ (Agents SDK) · cards/
└─ entrypoints/bot/ app.py: POST /teams/messages · GET /health · GET /teams/health
```

## Comportamiento

| Contexto | Qué hace |
|---|---|
| Chat 1:1 | Streaming: informativa inmediata → fases → texto → mensaje final con citas, etiqueta IA, 👍/👎 y reporte |
| Canal / chat grupal | Solo responde si lo @mencionan; un único mensaje completo (Teams no admite streaming ahí) |
| Comandos | `tools` · `perfil` · `olvidar` · `nuevo` · `historial` · `grafo` · `ayuda` (con o sin `/`). Los personales se rechazan en canales |
| 👍/👎 | `POST /api/feedback` con el `run_id` del turno (LangSmith) |
| Sin credenciales | Arranca igual: health `teams_configured=false` y `POST /teams/messages` → 503 |

## Variables de entorno

| Variable | Obligatoria | Descripción |
|---|---|---|
| `AGENT_URL` | sí (compose: `http://api:8000`) | Base del agente en la red interna |
| `AGENT_SERVICE_TOKEN` | sí | Token de servicio compartido con el agente (`Authorization: Bearer …`) |
| `TEAMS_DATABASE_URL` | no | Postgres (rol `teams_channel`, tabla `channel_conversations`). Vacío → mapa en memoria |
| `WEB_URL` | no | URL pública de la app web (comando `grafo`, botón de ayuda) |
| `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTID` | para Teams | App ID de la app registration (single-tenant) |
| `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTSECRET` | para Teams | Client secret |
| `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__TENANTID` | para Teams | Tenant |
| `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__ANONYMOUS_ALLOWED` | **solo local** | `true` para Agents Playground. Nunca en la nube |

## Local con Agents Playground (sin tenant)

```bash
# 1) el stack (agente, RAG, MCP) con docker compose, o solo este servicio apuntando a un agente local
uv venv -p 3.12 .venv && uv pip install -e ".[dev]"
export CONNECTIONS__SERVICE_CONNECTION__SETTINGS__ANONYMOUS_ALLOWED=true
export AGENT_URL=http://localhost:8000 AGENT_SERVICE_TOKEN=<el mismo que el agente>
uvicorn --factory astro_teams.entrypoints.bot.app:create_app --port 3978

# 2) en otra terminal: Agents Playground (emula Teams en el navegador)
npx @microsoft/m365agentsplayground -e http://localhost:3978/teams/messages -c msteams
```

## Tests y calidad

```bash
ruff check . && ruff format --check .
pytest            # sin red ni credenciales: fakes de los puertos + integración con conector falso
```

## Paquete de la app de Teams

```bash
export TEAMS_APP_ID=<GUID fijo por entorno> BOT_ID=<app id de Entra> BOT_DOMAIN=<dominio sin https>
python scripts/package_app.py          # → build/appPackage.zip (manifest.json + íconos en la raíz)
python scripts/generate_icons.py       # regenera appPackage/color.png y outline.png
```

Luego, en Teams: **Aplicaciones → Administrar sus aplicaciones → Cargar una aplicación** (tenant de desarrollo) o
el catálogo de la organización (producción, con aprobación del admin).
