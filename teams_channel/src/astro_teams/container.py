"""Composition root del canal: el único lugar que conoce adaptadores concretos."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from astro_teams.application.ports import AgentGatewayPort, ConversationMapPort
from astro_teams.application.run_ledger import RunLedger
from astro_teams.application.use_cases.handle_command import HandleCommandUseCase
from astro_teams.application.use_cases.handle_feedback import HandleFeedbackUseCase
from astro_teams.application.use_cases.handle_message import HandleMessageUseCase
from astro_teams.config import Settings
from astro_teams.infrastructure.agent.http_sse_gateway import HttpSseAgentGateway
from astro_teams.infrastructure.persistence.conversation_map import InMemoryConversationMap, PgConversationMap

log = logging.getLogger("teams.container")


@dataclass
class Container:
    settings: Settings
    agent: AgentGatewayPort
    conversations: ConversationMapPort
    ledger: RunLedger
    handle_message: HandleMessageUseCase
    handle_command: HandleCommandUseCase
    handle_feedback: HandleFeedbackUseCase

    async def aclose(self) -> None:
        for res in (self.agent, self.conversations):
            close = getattr(res, "aclose", None)
            if close:
                await close()


def build_container(
    settings: Settings,
    agent: AgentGatewayPort | None = None,
    conversations: ConversationMapPort | None = None,
) -> Container:
    """Los tests inyectan fakes de los puertos; en producción se arman los adaptadores reales."""
    if agent is None:
        if not settings.agent_service_token:
            log.warning("AGENT_SERVICE_TOKEN vacío: el agente rechazará las llamadas del canal")
        agent = HttpSseAgentGateway(settings.agent_url, settings.agent_service_token)
    if conversations is None:
        if settings.teams_database_url:
            conversations = PgConversationMap(settings.teams_database_url)
        else:
            log.warning("TEAMS_DATABASE_URL vacío: mapa de conversaciones EN MEMORIA (se pierde al reiniciar)")
            conversations = InMemoryConversationMap()
    ledger = RunLedger()
    web_url = settings.web_url or None
    return Container(
        settings=settings,
        agent=agent,
        conversations=conversations,
        ledger=ledger,
        handle_message=HandleMessageUseCase(agent, conversations, ledger),
        handle_command=HandleCommandUseCase(agent, conversations, web_url),
        handle_feedback=HandleFeedbackUseCase(agent, ledger, conversations),
    )
