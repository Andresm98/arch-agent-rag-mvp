"""Caso de uso: una pregunta en el canal → un turno del agente pintado en Teams.

    Teams ─► handle_message ─► AgentGatewayPort (/api/chat SSE) ─► eventos ─► TurnView ─► ChannelReplyPort
                         └──► ConversationMapPort (conversación activa del chat)

No conoce Teams ni HTTP: solo puertos. El agente hace todo el trabajo (grafo LangGraph, RAG, MCP, memoria).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from astro_teams.application.ports import AgentError, AgentGatewayPort, ChannelReplyPort, ConversationMapPort
from astro_teams.application.run_ledger import RunLedger
from astro_teams.domain.models import (
    ChannelPrincipal,
    StreamingCitationNumberer,
    TurnView,
    number_citations,
    validate_question,
)

log = logging.getLogger("teams.message")


@dataclass(frozen=True)
class IncomingMessage:
    who: ChannelPrincipal
    external_conversation_id: str
    text: str
    conversation_ref: dict[str, Any] | None = None


class HandleMessageUseCase:
    def __init__(self, agent: AgentGatewayPort, conversations: ConversationMapPort, ledger: RunLedger) -> None:
        self._agent = agent
        self._conversations = conversations
        self._ledger = ledger

    async def execute(self, msg: IncomingMessage, reply: ChannelReplyPort) -> TurnView:
        turn = TurnView()
        if problem := validate_question(msg.text):
            await reply.say(problem)
            return turn

        channel = msg.who.channel
        active = await self._conversations.get(channel, msg.external_conversation_id)
        # Inmediata: Teams ve actividad antes de que el agente empiece a pensar (ADR-0002 T12).
        await reply.informative(turn.mark_context_shown())

        numberer = StreamingCitationNumberer()
        try:
            async for event in self._agent.chat(msg.who, msg.text, active):
                if event.type == "token":
                    chunk = numberer.feed(str(event.data.get("text", "")))
                    if chunk:
                        await reply.text_chunk(chunk)
                    continue
                if event.type == "conversation" and event.data.get("conversation_id"):
                    new_id = str(event.data["conversation_id"])
                    if new_id != active:
                        await self._conversations.set(
                            channel, msg.external_conversation_id, new_id, msg.conversation_ref
                        )
                        active = new_id
                informative = turn.apply(event)
                if informative:
                    await reply.informative(informative)
                if turn.error:
                    break
        except AgentError as exc:
            log.warning("agent call failed: %s", type(exc).__name__)
            await reply.fail(exc.user_message)
            turn.error = exc.user_message
            return turn

        if turn.error:
            await reply.fail(f"⚠️ {turn.error}")
            return turn

        tail = numberer.flush()
        if tail:
            await reply.text_chunk(tail)
        text, citations = number_citations(turn.answer, turn.citation_items)
        if not text.strip():
            await reply.fail("No pude generar una respuesta esta vez. ¿Puedes reformular la pregunta?")
            return turn
        activity_id = await reply.finish(
            text, citations, turn, streamed_citations=numberer.citations(turn.citation_items)
        )
        if turn.run_id:
            self._ledger.remember(msg.external_conversation_id, activity_id, turn.run_id)
            try:  # persistido (columna last_run_id): el 👍/👎 sobrevive a un reinicio del canal
                await self._conversations.remember_run(channel, msg.external_conversation_id, turn.run_id)
            except Exception:  # noqa: BLE001 - el feedback nunca debe romper una respuesta ya entregada
                log.warning("no se pudo guardar last_run_id", exc_info=True)
        return turn
