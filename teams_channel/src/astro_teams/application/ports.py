"""Puertos del canal. Los casos de uso dependen SOLO de estos protocolos (hexagonal, ADR-0002 §5.1)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, Protocol

from astro_teams.domain.models import AgentEvent, ChannelPrincipal, CitationView, TurnView

# ───────────────────────────── Agente ─────────────────────────────


class AgentError(Exception):
    """Fallo al hablar con el agente. `user_message` es lo que se le muestra a la persona."""

    user_message = "El agente no está disponible en este momento. Inténtalo de nuevo en unos minutos."


class AgentUnauthorized(AgentError):
    """401 (token de servicio inválido) o 403 (canal no confiable para el agente)."""

    user_message = "El canal no está autorizado ante el agente. Avisa al administrador."


class AgentRateLimited(AgentError):
    user_message = "Hiciste muchas consultas seguidas ⏳. Espera un minuto y vuelve a intentarlo."


class AgentNotFound(AgentError):
    user_message = "No encontré esa conversación. Empecemos una nueva con `nuevo`."


class AgentGatewayPort(Protocol):
    """El agente visto desde el canal: el mismo contrato HTTP que usa la web (ADR-0002 §6)."""

    def chat(self, who: ChannelPrincipal, question: str, conversation_id: str | None) -> AsyncIterator[AgentEvent]: ...

    async def capabilities(self, who: ChannelPrincipal) -> dict[str, Any]: ...

    async def profile(self, who: ChannelPrincipal) -> dict[str, Any]: ...

    async def forget(self, who: ChannelPrincipal) -> None: ...

    async def conversations(self, who: ChannelPrincipal) -> list[dict[str, Any]]: ...

    async def feedback(self, who: ChannelPrincipal, run_id: str, score: int, comment: str | None) -> None: ...


# ───────────────────────────── Mapa de conversaciones ─────────────────────────────


class ConversationMapPort(Protocol):
    """Chat de Teams → conversación activa del agente (tabla `channel_conversations`, ADR-0002 §6.3)."""

    async def get(self, channel: str, external_conversation_id: str) -> str | None: ...

    async def set(
        self,
        channel: str,
        external_conversation_id: str,
        conversation_id: str,
        conversation_ref: dict[str, Any] | None = None,
    ) -> None: ...

    async def clear(self, channel: str, external_conversation_id: str) -> None: ...

    async def remember_run(self, channel: str, external_conversation_id: str, run_id: str) -> None:
        """Guarda el `run_id` del último turno (columna `last_run_id`) para enlazar el 👍/👎."""
        ...

    async def last_run(self, channel: str, external_conversation_id: str) -> str | None: ...


# ───────────────────────────── Respuesta en el canal ─────────────────────────────


class ChannelReplyPort(Protocol):
    """Cómo se pinta un turno en el canal. Teams decide si hace streaming (1:1) o mensaje completo (grupos).

    Los métodos son semánticos: el adaptador elige tarjetas, formato y límites de su plataforma.
    """

    async def informative(self, text: str) -> None: ...

    async def text_chunk(self, text: str) -> None: ...

    async def finish(
        self,
        text: str,
        citations: list[CitationView],
        turn: TurnView,
        *,
        streamed_citations: list[CitationView] | None = None,
    ) -> str | None:
        """Cierra la respuesta. Devuelve el id de la actividad final si el canal lo conoce (para el feedback).

        `text`/`citations`: respuesta completa y validada (para canales sin streaming). `streamed_citations`: citas en
        la numeración que ya se transmitió; un canal con streaming debe usarlas y NO reescribir el texto enviado.
        """
        ...

    async def fail(self, message: str) -> None: ...

    async def say(self, text: str) -> None: ...

    async def show_capabilities(self, caps: dict[str, Any]) -> None: ...

    async def show_profile(self, profile: dict[str, Any]) -> None: ...

    async def show_history(self, items: list[dict[str, Any]], active_id: str | None) -> None: ...

    async def ask_forget_confirmation(self) -> None: ...

    async def show_help(self, web_url: str | None) -> None: ...
