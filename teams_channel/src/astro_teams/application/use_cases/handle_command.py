"""Caso de uso: comandos del canal (§8.2 del ADR-0002) y acciones de las tarjetas (Action.Submit)."""

from __future__ import annotations

import logging
from typing import Any

from astro_teams.application.ports import AgentError, AgentGatewayPort, ChannelReplyPort, ConversationMapPort
from astro_teams.domain.models import ChannelPrincipal, Command

log = logging.getLogger("teams.command")

ACTION_FORGET_CONFIRM = "forget_confirm"
ACTION_FORGET_CANCEL = "forget_cancel"
ACTION_RESUME = "resume"
ACTION_NEW = "new"


class HandleCommandUseCase:
    def __init__(self, agent: AgentGatewayPort, conversations: ConversationMapPort, web_url: str | None) -> None:
        self._agent = agent
        self._conversations = conversations
        self._web_url = web_url

    async def execute(
        self,
        command: Command,
        who: ChannelPrincipal,
        external_conversation_id: str,
        reply: ChannelReplyPort,
        *,
        is_personal: bool = True,
    ) -> None:
        try:
            await self._run(command, who, external_conversation_id, reply, is_personal)
        except AgentError as exc:
            log.warning("command %s failed: %s", command.value, type(exc).__name__)
            await reply.fail(exc.user_message)

    async def _run(
        self, command: Command, who: ChannelPrincipal, ext_id: str, reply: ChannelReplyPort, is_personal: bool
    ) -> None:
        match command:
            case Command.TOOLS:
                await reply.show_capabilities(await self._agent.capabilities(who))
            case Command.PROFILE:
                if not is_personal:  # la memoria de estilo es personal: nunca en un canal compartido (§9)
                    await reply.say("🔒 Tu perfil es personal. Escríbeme `perfil` en un chat privado conmigo.")
                    return
                await reply.show_profile(await self._agent.profile(who))
            case Command.FORGET:
                if not is_personal:
                    await reply.say("🔒 Para borrar tu memoria, escríbeme `olvidar` en un chat privado conmigo.")
                    return
                await reply.ask_forget_confirmation()
            case Command.NEW:
                await self._conversations.clear(who.channel, ext_id)
                await reply.say("🆕 Listo, empezamos una conversación nueva. ¿Qué quieres analizar?")
            case Command.HISTORY:
                if not is_personal:
                    await reply.say("🔒 Tu historial es personal. Escríbeme `historial` en un chat privado conmigo.")
                    return
                items = await self._agent.conversations(who)
                await reply.show_history(items[:10], await self._conversations.get(who.channel, ext_id))
            case Command.GRAPH:
                if self._web_url:
                    url = f"{self._web_url.rstrip('/')}/arquitectura"
                    await reply.say(f"🕸️ El grafo LangGraph del agente, en vivo: [Arquitectura en vivo]({url})")
                else:
                    await reply.say("🕸️ La vista de arquitectura en vivo no está configurada en este entorno.")
            case Command.HELP:
                await reply.show_help(self._web_url)

    async def card_action(
        self, data: dict[str, Any], who: ChannelPrincipal, ext_id: str, reply: ChannelReplyPort
    ) -> bool:
        """Acciones de tarjetas. Devuelve False si la acción no es de este caso de uso."""
        action = data.get("action")
        try:
            if action == ACTION_FORGET_CONFIRM:
                await self._agent.forget(who)
                await reply.say(
                    "🧹 Listo: olvidé tu perfil de estilo y tus recuerdos. Tus conversaciones se conservan."
                )
            elif action == ACTION_FORGET_CANCEL:
                await reply.say("👌 No borré nada.")
            elif action == ACTION_RESUME and data.get("conversation_id"):
                await self._conversations.set(who.channel, ext_id, str(data["conversation_id"]))
                title = data.get("title") or "la conversación"
                await reply.say(f"↩️ Retomamos «{title}». Sigue preguntando sobre ese tema.")
            elif action == ACTION_NEW:
                await self._conversations.clear(who.channel, ext_id)
                await reply.say("🆕 Listo, empezamos una conversación nueva.")
            else:
                return False
        except AgentError as exc:
            await reply.fail(exc.user_message)
        return True
