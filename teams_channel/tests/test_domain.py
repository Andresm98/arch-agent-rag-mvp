from astro_teams.domain.models import (
    AgentEvent,
    ChannelPrincipal,
    Command,
    StreamingCitationNumberer,
    TurnView,
    number_citations,
    parse_command,
    validate_question,
)
from tests.fakes import CITATION_ITEMS, RUN_ID, turn_events


def test_principal_header_has_contract_format():
    p = ChannelPrincipal(tenant_id="tid", external_id="oid")
    assert p.header_value == "teams:tid:oid"


def test_parse_command_accepts_slash_and_bare_words():
    assert parse_command("/tools") is Command.TOOLS
    assert parse_command("  Tools ") is Command.TOOLS
    assert parse_command("mcp") is Command.TOOLS
    assert parse_command("/olvidar") is Command.FORGET
    assert parse_command("ayuda") is Command.HELP


def test_parse_command_ignores_questions_and_unknown_words():
    assert parse_command("¿qué tools usas?") is None
    assert parse_command("/desconocido") is None
    assert parse_command("") is None


def test_number_citations_numbers_by_appearance_and_drops_invalid_refs():
    answer = "A [W2002] y B [W1001]; otra vez [W2002] e inventada [W9999]."
    text, cites = number_citations(answer, CITATION_ITEMS)
    assert text == "A [1] y B [2]; otra vez [1] e inventada."
    assert [(c.number, c.ref) for c in cites] == [(1, "W2002"), (2, "W1001")]
    assert cites[0].title == "Riess et al. 2022"
    assert "2022" in cites[0].abstract


def test_number_citations_keeps_plain_brackets():
    text, cites = number_citations("Ecuación [1] y nota [nota].", [])
    assert text == "Ecuación [1] y nota [nota]."
    assert cites == []


def test_streaming_numberer_never_splits_a_reference():
    n = StreamingCitationNumberer()
    out = [n.feed("Planck [W10"), n.feed("01] y SH0ES [W2"), n.feed("002]."), n.flush()]
    assert "".join(out) == "Planck [1] y SH0ES [2]."
    assert "[W" not in out[0]


def test_turn_view_emits_informatives_only_on_phase_changes_and_tools():
    turn = TurnView()
    turn.mark_context_shown()
    shown = [s for ev in turn_events() if ev.type != "token" and (s := turn.apply(ev))]
    assert shown[0] == "🧭 Planificando la búsqueda…"  # start/memory_load no repiten el contexto inicial
    assert "🔎 Buscando en la base de conocimiento…" in shown
    assert "🔎 Buscando en NASA ADS…" in shown
    assert any("Falta evidencia: postura TRGB" in s for s in shown)
    assert shown[-1] == "✍️ Redactando la respuesta…"
    assert turn.tools == ["search_kb", "search_openalex", "search_ads"]
    assert turn.retries == 1 and turn.iterations == 2 and turn.evidence == 9
    assert turn.run_id == RUN_ID
    assert turn.memory_learned and turn.live_ingested == 3
    assert len(turn.citation_items) == 3


def test_turn_view_captures_error():
    turn = TurnView()
    turn.apply(AgentEvent("error", {"message": "Conversación no encontrada"}))
    assert turn.error == "Conversación no encontrada"


def test_validate_question_contract_limits():
    assert validate_question("hi")
    assert validate_question("x" * 2001)
    assert validate_question("¿Qué es H0?") is None


def test_missing_hint_drops_redundant_prefix_and_clips():
    from astro_teams.domain.models import _missing_hint

    assert _missing_hint("Falta evidencia explícita para explicar el sesgo") == "explicar el sesgo"
    assert _missing_hint("postura TRGB") == "postura TRGB"
    assert _missing_hint(None) == ""
    assert len(_missing_hint("x" * 300)) == 80
