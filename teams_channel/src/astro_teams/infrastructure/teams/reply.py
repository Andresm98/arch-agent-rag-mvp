"""Adaptador ChannelReplyPort para Microsoft Teams (Agents SDK).

- Chat 1:1 (`personal`): streaming nativo (`context.streaming_response`): informativas, texto incremental y, al
  cerrar, citas nativas + etiqueta "Generado por IA" + 👍/👎 + tarjeta del reporte en el MISMO mensaje.
- Grupos y canales: Teams no admite streaming (verificado en el spike, ADR-0002 §18). Se acumula y se envía un
  único mensaje armando a mano las mismas entidades (`schema.org/Message` + `Claim`).
"""

from __future__ import annotations

import logging
from typing import Any

from microsoft_agents.activity import (
    Activity,
    AIEntity,
    Attachment,
    ClientCitation,
    ClientCitationAppearance,
)
from microsoft_agents.hosting.core import TurnContext
from microsoft_agents.hosting.core.app.streaming import Citation

from astro_teams.domain.models import CitationView, TurnView
from astro_teams.infrastructure.cards import builders

log = logging.getLogger("teams.reply")

TOO_LONG_MESSAGE = "⏳ La respuesta está tardando más de lo habitual; te la envío completa en un momento."
# ~28 KB por mensaje en Teams (texto + entidades + tarjeta). En UTF-8 un carácter con tilde ocupa 2 bytes:
# 12 000 caracteres ≤ 24 KB en el peor caso y dejan margen para citas y tarjeta del reporte.
MAX_TEXT_CHARS = 12_000

# Límites de citas de Teams (Microsoft Learn · "AI content labels"): más de 20 citas o campos más largos → HTTP 400
# ("Agent message with more than 20 citations" / "Error while parsing citation entity").
MAX_CITATIONS = 20
MAX_CITATION_NAME = 80
MAX_CITATION_ABSTRACT = 160
# Streaming (Microsoft Learn): una actualización informativa no puede superar 1 KB / 1000 caracteres.
MAX_INFORMATIVE_CHARS = 500


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def teams_citations(citations: list[CitationView]) -> list[CitationView]:
    """Citas dentro de los límites de Teams. El SDK 1.10 recorta el abstract a 480 (> 160) y no recorta el nombre."""
    return citations[:MAX_CITATIONS]


def _attachment(card: dict[str, Any]) -> Attachment:
    return Attachment(content_type=builders.CONTENT_TYPE, content=card)


class TeamsReply:
    def __init__(self, context: TurnContext) -> None:
        self._ctx = context
        conv = context.activity.conversation
        self.is_personal = (getattr(conv, "conversation_type", None) or "personal") == "personal"
        self._stream = context.streaming_response if self.is_personal else None
        if self._stream is not None:
            self._stream.streaming_taking_too_long_message = TOO_LONG_MESSAGE
        self._streamed = False
        self._ended = False

    # ─────────────── turno del agente ───────────────

    async def informative(self, text: str) -> None:
        if self._stream is not None:
            self._stream.queue_informative_update(_clip(text, MAX_INFORMATIVE_CHARS))
            self._streamed = True

    async def text_chunk(self, text: str) -> None:
        if self._stream is not None:
            self._stream.queue_text_chunk(text)
            self._streamed = True

    async def finish(
        self,
        text: str,
        citations: list[CitationView],
        turn: TurnView,
        *,
        streamed_citations: list[CitationView] | None = None,
    ) -> str | None:
        text = text[:MAX_TEXT_CHARS]
        report = _attachment(builders.turn_report(turn))
        if self._stream is None:
            return await self._send_complete(text, citations, report)

        s = self._stream
        s.set_generated_by_ai_label(True)
        s.set_feedback_loop(True)
        s.set_feedback_loop_type("default")
        s.set_citations(
            [
                Citation(
                    content=_clip(c.abstract or c.title, MAX_CITATION_ABSTRACT),
                    title=_clip(c.title, MAX_CITATION_NAME),
                    url=c.url,
                )
                for c in teams_citations(streamed_citations if s.get_message() else citations)
            ]
        )  # en orden: la posición n coincide con [n]
        s.add_attachment(report)
        # Teams exige que el mensaje final CONTENGA lo ya transmitido (403 ContentStreamNotAllowed): el texto enviado
        # nunca se reescribe. Solo si no salió ningún token se envía el texto completo de una vez.
        if not s.get_message():
            s.queue_text_chunk(text)
        await s.end_stream()
        self._ended = True
        return getattr(s, "_stream_id", None)

    async def fail(self, message: str) -> None:
        if self._stream is not None and self._streamed and not self._ended:
            # Hay un stream abierto: se cierra con el aviso (sin etiqueta IA ni feedback).
            self._ended = True
            try:
                sep = "\n\n" if self._stream.get_message() else ""
                self._stream.queue_text_chunk(sep + message)
                await self._stream.end_stream()
                return
            except Exception:  # noqa: BLE001 - el stream ya estaba cerrado o roto: se avisa con un mensaje aparte
                log.warning("no se pudo cerrar el stream con el aviso; se envía como mensaje")
        try:
            await self.say(message)
        except Exception:  # noqa: BLE001 - último recurso: no hay canal para avisar
            log.exception("no se pudo avisar el error al usuario")

    async def ensure_closed(self) -> None:
        """Red de seguridad: un stream abierto nunca queda colgado en Teams."""
        if self._stream is not None and self._streamed and not self._ended:
            try:
                await self.fail("⚠️ Se interrumpió la respuesta. Inténtalo de nuevo.")
            except Exception:  # noqa: BLE001 - mejor esfuerzo
                log.exception("no se pudo cerrar el stream")

    # ─────────────── mensajes y tarjetas ───────────────

    async def say(self, text: str) -> None:
        await self._ctx.send_activity(Activity(type="message", text=text, text_format="markdown"))

    async def show_capabilities(self, caps: dict[str, Any]) -> None:
        await self._card(builders.capabilities(caps))

    async def show_profile(self, profile: dict[str, Any]) -> None:
        await self._card(builders.profile(profile))

    async def show_history(self, items: list[dict[str, Any]], active_id: str | None) -> None:
        await self._card(builders.history(items, active_id))

    async def ask_forget_confirmation(self) -> None:
        await self._card(builders.forget_confirmation())

    async def show_help(self, web_url: str | None) -> None:
        await self._card(builders.help_card(web_url))

    async def _card(self, card: dict[str, Any]) -> None:
        await self._ctx.send_activity(Activity(type="message", attachments=[_attachment(card)]))

    # ─────────────── grupos y canales ───────────────

    async def _send_complete(self, text: str, citations: list[CitationView], report: Attachment) -> str | None:
        entity = AIEntity(
            citation=[
                ClientCitation(
                    position=c.number,
                    appearance=ClientCitationAppearance(
                        name=_clip(c.title, MAX_CITATION_NAME),
                        url=c.url,
                        abstract=_clip(c.abstract or c.title, MAX_CITATION_ABSTRACT),
                    ),
                )
                for c in teams_citations(citations)
            ]
            or None
        )
        activity = Activity(
            type="message",
            text=text,
            text_format="markdown",
            entities=[entity],
            attachments=[report],
            channel_data={"feedbackLoop": {"type": "default"}},
        )
        res = await self._ctx.send_activity(activity)
        self._ended = True
        return getattr(res, "id", None)
