"""Adaptador de entrada: Microsoft 365 Agents SDK sobre FastAPI.

    Azure Bot Service ─► Caddy /teams/messages ─► [JwtAuthorizationMiddleware] ─► AgentApplication ─► casos de uso

El SDK valida el JWT firmado por Bot Service (emisor, audiencia = app id, tenant). Sin credenciales y con
`CONNECTIONS__SERVICE_CONNECTION__SETTINGS__ANONYMOUS_ALLOWED=true` corre en modo anónimo: SOLO para local
(Agents Playground / tests). El SDK lo trae apagado por defecto.

Arranque: `uvicorn --factory astro_teams.entrypoints.bot.app:create_app --port 3978`
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections import OrderedDict
from collections.abc import Awaitable, Mapping
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from microsoft_agents.activity import (
    Activity,
    ActivityTypes,
    ConversationUpdateTypes,
    InvokeResponse,
    load_configuration_from_env,
)
from microsoft_agents.authentication.msal import MsalConnectionManager
from microsoft_agents.hosting.core import AgentApplication, MemoryStorage, TurnContext, TurnState
from microsoft_agents.hosting.fastapi import CloudAdapter, JwtAuthorizationMiddleware, start_agent_process
from starlette.types import ASGIApp, Receive, Scope, Send

from astro_teams.application.use_cases.handle_message import IncomingMessage
from astro_teams.config import Settings, get_settings
from astro_teams.container import Container, build_container
from astro_teams.domain.models import ChannelPrincipal, parse_command
from astro_teams.infrastructure.teams.reply import TeamsReply

log = logging.getLogger("teams.app")


# ───────────────────────────── Traducción Activity → dominio ─────────────────────────────


def principal_of(activity: Activity) -> ChannelPrincipal:
    """Identidad firmada por Microsoft. En Playground/anónimo no hay aadObjectId: se usa el id del canal."""
    sender = activity.from_property
    tenant = getattr(activity.conversation, "tenant_id", None)
    if not tenant and isinstance(activity.channel_data, dict):
        tenant = (activity.channel_data.get("tenant") or {}).get("id")
    external = getattr(sender, "aad_object_id", None) or (sender.id if sender else None) or "anonymous"
    return ChannelPrincipal(
        tenant_id=str(tenant or "local"),
        external_id=str(external),
        display_name=getattr(sender, "name", None),
    )


def conversation_ref_of(activity: Activity) -> dict[str, Any] | None:
    try:
        return activity.get_conversation_reference().model_dump(mode="json", by_alias=True, exclude_none=True)
    except Exception:  # noqa: BLE001 - la referencia es opcional (mensajes proactivos, F5)
        return None


def _feedback_payload(value: Any) -> tuple[str, str | None]:
    """`{"actionName":"feedback","actionValue":{"reaction":"like","feedback":"{\\"feedbackText\\":\\"…\\"}"}}`."""
    action = (value or {}).get("actionValue") or {}
    reaction = str(action.get("reaction") or "")
    raw = action.get("feedback")
    comment = None
    if isinstance(raw, str) and raw:
        try:
            comment = (json.loads(raw) or {}).get("feedbackText")
        except (json.JSONDecodeError, AttributeError):
            comment = raw
    elif isinstance(raw, dict):
        comment = raw.get("feedbackText")
    return reaction, comment


# ───────────────────────────── Turnos largos ─────────────────────────────


class BackgroundTurns:
    """Responde a Bot Service al instante y procesa el turno del agente en segundo plano.

    Microsoft Learn: si el bot tarda más de 15 s en contestar el POST, Teams REINTENTA el mensaje (turnos
    duplicados). El turno del agente dura 25–45 s, así que el handler agenda el trabajo y devuelve de inmediato.
    El SDK cierra su cliente HTTP al terminar el request, por eso el turno en segundo plano se abre con
    `adapter.continue_conversation_with_claims` (cliente propio) usando la MISMA actividad: las respuestas salen con
    `replyToId` del mensaje del usuario y el streaming nativo sigue disponible. Además se descartan los reintentos por
    id de actividad (defensa en profundidad, ventana de 15 min).
    """

    def __init__(self, ttl_seconds: float = 900, max_seen: int = 5000) -> None:
        self._tasks: set[asyncio.Task] = set()
        self._seen: OrderedDict[str, float] = OrderedDict()
        self._ttl = ttl_seconds
        self._max = max_seen

    def is_duplicate(self, key: str | None) -> bool:
        if not key:
            return False
        now = time.monotonic()
        while self._seen and (now - next(iter(self._seen.values())) > self._ttl or len(self._seen) > self._max):
            self._seen.popitem(last=False)
        if key in self._seen:
            return True
        self._seen[key] = now
        return False

    def spawn(self, work: Awaitable[None]) -> None:
        task = asyncio.ensure_future(work)
        self._tasks.add(task)  # referencia fuerte: una tarea sin referencia puede ser recolectada a mitad
        task.add_done_callback(self._done)

    def _done(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("turno en segundo plano fallido: %s", type(task.exception()).__name__)

    async def drain(self, timeout: float = 30) -> None:
        """Al apagar: deja terminar los turnos en curso (con tope) para no cortar respuestas a medias."""
        if self._tasks:
            await asyncio.wait(set(self._tasks), timeout=timeout)

    @property
    def running(self) -> int:
        return len(self._tasks)


# ───────────────────────────── Aplicación del SDK ─────────────────────────────


def build_agent_application(
    container: Container, connections: MsalConnectionManager, turns: BackgroundTurns
) -> AgentApplication[TurnState]:
    # El adapter NO se pasa aquí (obsoleto en el SDK 1.10): lo recibe start_agent_process en cada request.
    agent = AgentApplication[TurnState](storage=MemoryStorage(), connection_manager=connections)
    settings = container.settings

    @agent.conversation_update(ConversationUpdateTypes.MEMBERS_ADDED)
    async def on_members_added(context: TurnContext, _state: TurnState):
        bot_id = context.activity.recipient.id if context.activity.recipient else None
        if any(m.id == bot_id for m in context.activity.members_added or []):
            await TeamsReply(context).show_help(settings.web_url or None)

    @agent.invoke("message/submitAction")
    async def on_feedback(context: TurnContext, _state: TurnState):
        a = context.activity
        if (a.value or {}).get("actionName") == "feedback":
            reaction, comment = _feedback_payload(a.value)
            await container.handle_feedback.execute(
                principal_of(a), a.conversation.id, a.reply_to_id, reaction, comment
            )
        # Teams exige una invokeResponse; sin ella el usuario ve un error (501).
        await context.send_activity(Activity(type=ActivityTypes.invoke_response, value=InvokeResponse(status=200)))

    @agent.message(None)  # catch-all (RouteRank.LAST): un solo punto de entrada, el ruteo es nuestro
    async def on_message(context: TurnContext, _state: TurnState):
        a = context.activity
        if turns.is_duplicate(f"{a.conversation.id}|{a.id}" if a.id else None):
            log.info("reintento de Teams descartado (actividad ya recibida)")
            return
        reply = TeamsReply(context)
        who = principal_of(a)
        ext_id = a.conversation.id

        # Acciones de Adaptive Cards (Action.Submit): llegan como message con `value` y sin texto.
        if isinstance(a.value, dict) and a.value.get("action"):
            if await container.handle_command.card_action(a.value, who, ext_id, reply):
                return

        if not reply.is_personal:
            if settings.require_mention_in_groups and not a.is_recipient_mentioned():
                return  # en canales el bot solo escucha cuando lo @mencionan (ADR-0002 T17)
            text = a.remove_recipient_mention() or ""
        else:
            text = a.text or ""
        text = text.strip()

        if command := parse_command(text):
            await container.handle_command.execute(command, who, ext_id, reply, is_personal=reply.is_personal)
            return

        incoming = IncomingMessage(who, ext_id, text, conversation_ref_of(a))

        async def agent_turn(turn_context: TurnContext) -> None:
            turn_reply = TeamsReply(turn_context)
            try:
                await container.handle_message.execute(incoming, turn_reply)
            except Exception:
                log.exception("turno del agente fallido")
                await turn_reply.fail("⚠️ Ocurrió un error inesperado. Inténtalo de nuevo.")
            finally:
                await turn_reply.ensure_closed()

        # El POST de Bot Service se responde ya; el turno sigue con su propio cliente (ver BackgroundTurns).
        turns.spawn(context.adapter.continue_conversation_with_claims(context.identity, a, agent_turn))

    @agent.error
    async def on_error(context: TurnContext, error: Exception):
        log.exception("turno de Teams fallido: %s", type(error).__name__)
        try:
            await context.send_activity("⚠️ Ocurrió un error inesperado. Inténtalo de nuevo.")
        except Exception:  # noqa: BLE001
            pass

    return agent


MESSAGES_PATH = "/teams/messages"
_CONN = "CONNECTIONS__SERVICE_CONNECTION__SETTINGS__"


def teams_configured(env: Mapping[str, str]) -> bool:
    """Hay credenciales del bot (app id) o el modo anónimo local está encendido explícitamente."""

    def val(key: str) -> str:
        return str(env.get(f"{_CONN}{key}", "") or "").strip()

    if val("ANONYMOUS_ALLOWED").lower() in ("1", "true", "yes"):
        return True
    if not val("CLIENTID"):
        return False
    # Con client secret (tipo por defecto, ADR-0002 T9) el secreto es obligatorio; otros tipos traen lo suyo.
    auth_type = val("AUTHTYPE").lower()
    return bool(val("CLIENTSECRET")) if auth_type in ("", "clientsecret", "client_secret") else True


class MessagesOnlyJwt:
    """Aplica la validación JWT del SDK SOLO a /teams/messages: los health checks no llevan token de Bot Service."""

    def __init__(self, app: ASGIApp) -> None:
        self._plain = app
        self._jwt = JwtAuthorizationMiddleware(app)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path") == MESSAGES_PATH:
            await self._jwt(scope, receive, send)
        else:
            await self._plain(scope, receive, send)


def create_app(
    settings: Settings | None = None,
    container: Container | None = None,
    env: Mapping[str, str] | None = None,
) -> FastAPI:
    """Factory (uvicorn --factory). Los tests inyectan un contenedor con fakes y un entorno propio.

    Si Teams aún no está configurado (credenciales vacías), el servicio arranca igual con el bot DESHABILITADO:
    health responde y `POST /teams/messages` devuelve 503. Así el deploy no depende de tener el tenant listo.
    """
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    env = env if env is not None else os.environ
    container = container or build_container(settings)

    config = load_configuration_from_env(env)
    turns = BackgroundTurns()
    agent = adapter = None
    if teams_configured(env):
        try:
            connections = MsalConnectionManager(config=config)
            adapter = CloudAdapter(connection_manager=connections)
            agent = build_agent_application(container, connections, turns)
        except Exception as exc:  # noqa: BLE001 - configuración inválida: se deshabilita el bot, no se cae
            log.error("bot de Teams deshabilitado: configuración inválida (%s)", type(exc).__name__)
            agent = adapter = None
    else:
        log.warning("bot de Teams deshabilitado: faltan credenciales (%sCLIENTID)", _CONN)
    enabled = agent is not None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        await turns.drain()
        await container.aclose()

    api = FastAPI(title="Astro Agent · canal Teams", lifespan=lifespan)
    if enabled:
        api.add_middleware(MessagesOnlyJwt)
    api.state.agent_configuration = config  # el middleware valida el JWT de Bot Service con esta config
    api.state.container = container
    api.state.teams_enabled = enabled
    api.state.turns = turns

    @api.post(MESSAGES_PATH)
    async def messages(request: Request):
        if not enabled:
            return JSONResponse({"error": "El bot de Teams no está configurado en este entorno"}, status_code=503)
        return await start_agent_process(request, agent, adapter)

    async def health() -> dict:
        return {
            "status": "ok",
            "teams_configured": enabled,
            "agent_token_configured": bool(settings.agent_service_token),
            "conversation_store": "postgres" if settings.teams_database_url else "memory",
            "turns_running": turns.running,
        }

    # Caddy enruta /teams/* sin reescribir la ruta: el CD usa /teams/health; /health para el contenedor.
    api.add_api_route("/health", health, methods=["GET"])
    api.add_api_route("/teams/health", health, methods=["GET"])
    return api
