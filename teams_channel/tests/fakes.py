"""Fakes de los puertos: los tests corren sin red, sin Teams y sin credenciales (guardarraíl G6)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from astro_teams.domain.models import AgentEvent, ChannelPrincipal, CitationView, TurnView

RUN_ID = "11111111-2222-3333-4444-555555555555"
CONV_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

ANSWER_TOKENS = ["Planck da H0 ≈ 67 [", "W100", "1]; SH0ES da ≈ 73 [W2002]", " y CCHP ≈ 70 [W3003]."]
CITATION_ITEMS = [
    {
        "ref": "W1001",
        "title": "Planck 2018",
        "url": "https://arxiv.org/abs/1807.06209",
        "year": 2018,
        "origin": "openalex",
    },
    {
        "ref": "W2002",
        "title": "Riess et al. 2022",
        "url": "https://arxiv.org/abs/2112.04510",
        "year": 2022,
        "origin": "kb",
    },
    {"ref": "W3003", "title": "Freedman et al. 2024", "url": None, "year": 2024, "origin": "kb"},
]


def turn_events(answer_tokens: list[str] | None = None, items: list[dict] | None = None) -> list[AgentEvent]:
    tokens = answer_tokens or ANSWER_TOKENS
    answer = "".join(tokens)
    return [
        AgentEvent("conversation", {"conversation_id": CONV_ID}),
        AgentEvent("start", {"phase": "user"}),
        AgentEvent("memory_load", {"phase": "memory"}),
        AgentEvent("planning", {"iteration": 1, "max_iterations": 4}),
        AgentEvent("tool_call", {"tool": "search_kb", "source": "rag"}),
        AgentEvent("tool_call", {"tool": "search_openalex", "source": "mcp"}),
        AgentEvent("tool_result", {"tool": "search_kb"}),
        AgentEvent("retrieval", {}),
        AgentEvent("check", {"sufficient": False, "missing": ["postura TRGB"], "evidence": 5, "retry": True}),
        AgentEvent("planning", {"iteration": 2, "max_iterations": 4}),
        AgentEvent("tool_call", {"tool": "search_ads", "source": "mcp"}),
        AgentEvent("check", {"sufficient": True, "missing": [], "evidence": 9, "retry": False}),
        AgentEvent("augment", {}),
        AgentEvent("generation_start", {}),
        *[AgentEvent("token", {"text": t}) for t in tokens],
        AgentEvent("citations", {"items": items if items is not None else CITATION_ITEMS, "answer": answer}),
        AgentEvent("live_ingest_start", {}),
        AgentEvent("live_ingest", {"chunks": 3}),
        AgentEvent("memory_write_start", {}),
        AgentEvent("memory_write", {"learned": True}),
        AgentEvent("archive", {"ok": True}),
        AgentEvent(
            "done",
            {
                "turn": 1,
                "iterations": 2,
                "retries": 1,
                "tool_calls": 3,
                "evidence": 9,
                "citations": 3,
                "run_id": RUN_ID,
            },
        ),
    ]


CAPABILITIES = {
    "agent_tools": [
        {"name": "search_kb", "description": "Base curada + sesión", "source": "rag"},
        {"name": "recall_user", "description": "Memoria del usuario", "source": "memory"},
    ],
    "mcp_servers": [
        {
            "name": "astro-mcp",
            "status": "connected",
            "tools": [
                {"name": "search_openalex", "description": "Papers (incluye arXiv)"},
                {"name": "search_ads", "description": "NASA ADS"},
            ],
        }
    ],
    "models": {"planner": "gpt-5.4-mini", "light": "gpt-5.4-nano"},
}


class FakeAgent:
    """AgentGatewayPort guionado. `fail_with` hace que la próxima llamada lance esa excepción."""

    def __init__(self, events: list[AgentEvent] | None = None) -> None:
        self.events = events if events is not None else turn_events()
        self.fail_with: Exception | None = None
        self.calls: list[tuple[str, Any]] = []
        self.profile_data = {
            "nivel": "principiante",
            "tono": "cercano",
            "jerga": ["bacán"],
            "temas": ["H0"],
            "preferencias": [],
        }
        self.conversation_items = [{"id": CONV_ID, "title": "Tensión de Hubble", "updated_at": "2026-12-12T10:00:00Z"}]

    def _maybe_fail(self) -> None:
        if self.fail_with:
            exc, self.fail_with = self.fail_with, None
            raise exc

    async def chat(
        self, who: ChannelPrincipal, question: str, conversation_id: str | None
    ) -> AsyncIterator[AgentEvent]:
        self.calls.append(("chat", (who, question, conversation_id)))
        self._maybe_fail()
        for ev in self.events:
            yield ev

    async def capabilities(self, who: ChannelPrincipal) -> dict[str, Any]:
        self.calls.append(("capabilities", who))
        self._maybe_fail()
        return CAPABILITIES

    async def profile(self, who: ChannelPrincipal) -> dict[str, Any]:
        self.calls.append(("profile", who))
        self._maybe_fail()
        return self.profile_data

    async def forget(self, who: ChannelPrincipal) -> None:
        self.calls.append(("forget", who))
        self._maybe_fail()

    async def conversations(self, who: ChannelPrincipal) -> list[dict[str, Any]]:
        self.calls.append(("conversations", who))
        self._maybe_fail()
        return self.conversation_items

    async def feedback(self, who: ChannelPrincipal, run_id: str, score: int, comment: str | None) -> None:
        self.calls.append(("feedback", (run_id, score, comment)))
        self._maybe_fail()

    def called(self, name: str) -> list[Any]:
        return [args for n, args in self.calls if n == name]


class FakeReply:
    """ChannelReplyPort que registra todo lo que el caso de uso pintaría en el canal."""

    def __init__(self, is_personal: bool = True) -> None:
        self.is_personal = is_personal
        self.informatives: list[str] = []
        self.chunks: list[str] = []
        self.finished: tuple[str, list[CitationView], TurnView] | None = None
        self.failures: list[str] = []
        self.said: list[str] = []
        self.cards: list[tuple[str, Any]] = []

    async def informative(self, text: str) -> None:
        self.informatives.append(text)

    async def text_chunk(self, text: str) -> None:
        self.chunks.append(text)

    async def finish(
        self,
        text: str,
        citations: list[CitationView],
        turn: TurnView,
        *,
        streamed_citations: list[CitationView] | None = None,
    ) -> str | None:
        self.finished = (text, citations, turn)
        self.streamed_citations = streamed_citations
        return "final-activity-1"

    async def fail(self, message: str) -> None:
        self.failures.append(message)

    async def say(self, text: str) -> None:
        self.said.append(text)

    async def show_capabilities(self, caps: dict[str, Any]) -> None:
        self.cards.append(("capabilities", caps))

    async def show_profile(self, profile: dict[str, Any]) -> None:
        self.cards.append(("profile", profile))

    async def show_history(self, items: list[dict[str, Any]], active_id: str | None) -> None:
        self.cards.append(("history", (items, active_id)))

    async def ask_forget_confirmation(self) -> None:
        self.cards.append(("forget_confirmation", None))

    async def show_help(self, web_url: str | None) -> None:
        self.cards.append(("help", web_url))


WHO = ChannelPrincipal(tenant_id="tenant-1", external_id="00000000-0000-0000-0000-000000000001", display_name="Laura")
