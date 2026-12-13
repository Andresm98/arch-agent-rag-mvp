from astro_teams.application.ports import AgentRateLimited
from astro_teams.application.run_ledger import RunLedger
from astro_teams.application.use_cases.handle_command import HandleCommandUseCase
from astro_teams.application.use_cases.handle_feedback import HandleFeedbackUseCase
from astro_teams.application.use_cases.handle_message import HandleMessageUseCase, IncomingMessage
from astro_teams.domain.models import AgentEvent, Command
from astro_teams.infrastructure.persistence.conversation_map import InMemoryConversationMap
from tests.fakes import CONV_ID, RUN_ID, WHO, FakeAgent, FakeReply

EXT = "a:teams-conv-1"


def _message_uc(agent: FakeAgent | None = None):
    agent = agent or FakeAgent()
    conversations = InMemoryConversationMap()
    ledger = RunLedger()
    return HandleMessageUseCase(agent, conversations, ledger), agent, conversations, ledger


# ───────────────────────────── handle_message ─────────────────────────────


async def test_full_turn_streams_phases_text_and_finishes_with_numbered_citations():
    uc, agent, conversations, ledger = _message_uc()
    reply = FakeReply()
    turn = await uc.execute(IncomingMessage(WHO, EXT, "¿Por qué no coinciden las mediciones de H0?"), reply)

    assert reply.informatives[0] == "📚 Cargando tu contexto…"  # inmediata, antes del primer evento
    assert reply.informatives.count("📚 Cargando tu contexto…") == 1
    assert "♻️ Falta evidencia: postura TRGB · refinando…" in reply.informatives
    assert "".join(reply.chunks) == "Planck da H0 ≈ 67 [1]; SH0ES da ≈ 73 [2] y CCHP ≈ 70 [3]."
    text, citations, report = reply.finished
    assert text == "Planck da H0 ≈ 67 [1]; SH0ES da ≈ 73 [2] y CCHP ≈ 70 [3]."
    assert [c.number for c in citations] == [1, 2, 3]
    assert report.run_id == RUN_ID and report.retries == 1
    # La conversación del agente queda asociada al chat de Teams y el run para el feedback.
    assert await conversations.get("teams", EXT) == CONV_ID
    assert await conversations.last_run("teams", EXT) == RUN_ID
    assert ledger.lookup(EXT, "final-activity-1") == RUN_ID
    assert turn.error is None
    assert agent.called("chat")[0][2] is None  # primer turno: el agente crea la conversación


async def test_second_turn_reuses_active_conversation():
    uc, agent, conversations, _ = _message_uc()
    await uc.execute(IncomingMessage(WHO, EXT, "Primera pregunta"), FakeReply())
    await uc.execute(IncomingMessage(WHO, EXT, "¿Y de esos papers, cuál tiene más citas?"), FakeReply())
    assert agent.called("chat")[1][2] == CONV_ID


async def test_agent_error_event_closes_with_message():
    agent = FakeAgent([AgentEvent("start", {}), AgentEvent("error", {"message": "Error interno del agente"})])
    uc, *_ = _message_uc(agent)
    reply = FakeReply()
    turn = await uc.execute(IncomingMessage(WHO, EXT, "pregunta válida"), reply)
    assert reply.failures == ["⚠️ Error interno del agente"]
    assert reply.finished is None and turn.error


async def test_rate_limit_shows_friendly_message():
    agent = FakeAgent()
    agent.fail_with = AgentRateLimited("429")
    uc, *_ = _message_uc(agent)
    reply = FakeReply()
    await uc.execute(IncomingMessage(WHO, EXT, "pregunta válida"), reply)
    assert "Espera un minuto" in reply.failures[0]
    assert reply.finished is None


async def test_too_short_question_never_reaches_agent():
    uc, agent, *_ = _message_uc()
    reply = FakeReply()
    await uc.execute(IncomingMessage(WHO, EXT, "ok"), reply)
    assert agent.calls == [] and reply.said and not reply.informatives


async def test_empty_answer_is_reported():
    agent = FakeAgent([AgentEvent("citations", {"items": [], "answer": ""}), AgentEvent("done", {"run_id": RUN_ID})])
    uc, *_ = _message_uc(agent)
    reply = FakeReply()
    await uc.execute(IncomingMessage(WHO, EXT, "pregunta válida"), reply)
    assert reply.failures and reply.finished is None


# ───────────────────────────── handle_command ─────────────────────────────


def _command_uc(web_url="https://astro.example"):
    agent, conversations = FakeAgent(), InMemoryConversationMap()
    return HandleCommandUseCase(agent, conversations, web_url), agent, conversations


async def test_tools_command_shows_capabilities_card():
    uc, agent, _ = _command_uc()
    reply = FakeReply()
    await uc.execute(Command.TOOLS, WHO, EXT, reply)
    kind, caps = reply.cards[0]
    assert kind == "capabilities" and caps["mcp_servers"][0]["tools"][1]["name"] == "search_ads"


async def test_personal_commands_are_refused_in_channels():
    uc, agent, _ = _command_uc()
    for cmd in (Command.PROFILE, Command.FORGET, Command.HISTORY):
        reply = FakeReply(is_personal=False)
        await uc.execute(cmd, WHO, EXT, reply, is_personal=False)
        assert reply.said and "🔒" in reply.said[0] and not reply.cards
    assert agent.calls == []  # nunca se consulta la memoria personal desde un canal


async def test_profile_and_forget_flow_with_confirmation():
    uc, agent, _ = _command_uc()
    reply = FakeReply()
    await uc.execute(Command.PROFILE, WHO, EXT, reply)
    await uc.execute(Command.FORGET, WHO, EXT, reply)
    assert [k for k, _ in reply.cards] == ["profile", "forget_confirmation"]
    assert agent.called("forget") == []  # olvidar exige confirmación
    assert await uc.card_action({"action": "forget_confirm"}, WHO, EXT, reply)
    assert len(agent.called("forget")) == 1


async def test_new_history_and_resume():
    uc, agent, conversations = _command_uc()
    await conversations.set("teams", EXT, "old-conv")
    reply = FakeReply()
    await uc.execute(Command.NEW, WHO, EXT, reply)
    assert await conversations.get("teams", EXT) is None
    await uc.execute(Command.HISTORY, WHO, EXT, reply)
    assert reply.cards[-1][0] == "history"
    assert await uc.card_action({"action": "resume", "conversation_id": CONV_ID, "title": "Tensión"}, WHO, EXT, reply)
    assert await conversations.get("teams", EXT) == CONV_ID


async def test_graph_and_help_use_web_url():
    uc, *_ = _command_uc()
    reply = FakeReply()
    await uc.execute(Command.GRAPH, WHO, EXT, reply)
    await uc.execute(Command.HELP, WHO, EXT, reply)
    assert "https://astro.example/arquitectura" in reply.said[0]
    assert reply.cards[-1] == ("help", "https://astro.example")


async def test_command_agent_error_is_friendly():
    uc, agent, _ = _command_uc()
    agent.fail_with = AgentRateLimited("429")
    reply = FakeReply()
    await uc.execute(Command.TOOLS, WHO, EXT, reply)
    assert reply.failures and not reply.cards


async def test_unknown_card_action_is_ignored():
    uc, *_ = _command_uc()
    assert not await uc.card_action({"action": "otra"}, WHO, EXT, FakeReply())


# ───────────────────────────── handle_feedback ─────────────────────────────


async def test_feedback_like_and_dislike_reach_agent_with_run_id():
    agent, conversations, ledger = FakeAgent(), InMemoryConversationMap(), RunLedger()
    ledger.remember(EXT, "act-9", RUN_ID)
    uc = HandleFeedbackUseCase(agent, ledger, conversations)
    assert await uc.execute(WHO, EXT, "act-9", "like", "muy clara")
    assert await uc.execute(WHO, EXT, "act-9", "dislike", None)
    assert agent.called("feedback") == [(RUN_ID, 1, "muy clara"), (RUN_ID, 0, None)]


async def test_feedback_falls_back_to_persisted_last_run():
    agent, conversations = FakeAgent(), InMemoryConversationMap()
    await conversations.set("teams", EXT, CONV_ID)
    await conversations.remember_run("teams", EXT, RUN_ID)
    uc = HandleFeedbackUseCase(agent, RunLedger(), conversations)  # ledger vacío: simula reinicio del canal
    assert await uc.execute(WHO, EXT, "otra-actividad", "like", None)
    assert agent.called("feedback")[0][0] == RUN_ID


async def test_feedback_without_run_or_unknown_reaction_is_dropped():
    agent, conversations = FakeAgent(), InMemoryConversationMap()
    uc = HandleFeedbackUseCase(agent, RunLedger(), conversations)
    assert not await uc.execute(WHO, EXT, None, "like", None)
    assert not await uc.execute(WHO, EXT, None, "meh", None)
    assert agent.called("feedback") == []
