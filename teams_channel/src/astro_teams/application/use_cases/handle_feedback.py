"""Caso de uso: 👍/👎 nativo de Teams → feedback en LangSmith a través del agente (ADR-0002 T16)."""

from __future__ import annotations

import logging

from astro_teams.application.ports import AgentError, AgentGatewayPort, ConversationMapPort
from astro_teams.application.run_ledger import RunLedger
from astro_teams.domain.models import ChannelPrincipal

log = logging.getLogger("teams.feedback")

_SCORES = {"like": 1, "dislike": 0}


class HandleFeedbackUseCase:
    def __init__(self, agent: AgentGatewayPort, ledger: RunLedger, conversations: ConversationMapPort) -> None:
        self._agent = agent
        self._ledger = ledger
        self._conversations = conversations

    async def execute(
        self,
        who: ChannelPrincipal,
        external_conversation_id: str,
        reply_to_id: str | None,
        reaction: str,
        comment: str | None,
    ) -> bool:
        """Devuelve True si el feedback llegó al agente. Nunca lanza: el usuario no debe ver errores por esto."""
        score = _SCORES.get((reaction or "").lower())
        if score is None:
            log.info("feedback descartado: reacción desconocida")
            return False
        # 1) respuesta exacta (id de la actividad) · 2) último turno en memoria · 3) last_run_id persistido
        run_id = self._ledger.lookup(external_conversation_id, reply_to_id)
        if not run_id:
            try:
                run_id = await self._conversations.last_run(who.channel, external_conversation_id)
            except Exception:  # noqa: BLE001
                log.warning("no se pudo leer last_run_id", exc_info=True)
        if not run_id:
            log.info("feedback descartado: sin run_id asociado")
            return False
        try:
            await self._agent.feedback(who, run_id, score, (comment or "").strip()[:1000] or None)
            return True
        except AgentError as exc:
            log.warning("feedback failed: %s", type(exc).__name__)
            return False
