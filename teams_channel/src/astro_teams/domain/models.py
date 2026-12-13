"""Dominio del canal: quién habla, qué pidió y cómo se ve el turno del agente.

Sin dependencias de Teams, HTTP ni base de datos: solo Python. Todo lo que aquí vive se prueba sin red.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

CHANNEL = "teams"
MIN_QUESTION_CHARS = 3
MAX_QUESTION_CHARS = 2000


# ───────────────────────────── Identidad ─────────────────────────────


@dataclass(frozen=True)
class ChannelPrincipal:
    """Usuario del canal tal como lo firma Microsoft (Activity validada por el SDK).

    El agente lo traduce a su `user_id` interno: el canal nunca conoce ese id (ADR-0002 T5).
    """

    tenant_id: str
    external_id: str  # aadObjectId
    display_name: str | None = None
    channel: str = CHANNEL

    @property
    def header_value(self) -> str:
        """Valor de `X-Channel-Principal`: `teams:<tenantId>:<aadObjectId>`."""
        return f"{self.channel}:{self.tenant_id}:{self.external_id}"


# ───────────────────────────── Eventos del agente ─────────────────────────────


@dataclass(frozen=True)
class AgentEvent:
    """Evento SSE de `/api/chat` (mismo contrato que consume la web)."""

    type: str
    data: dict[str, Any] = field(default_factory=dict)


# ───────────────────────────── Comandos ─────────────────────────────


class Command(StrEnum):
    TOOLS = "tools"
    PROFILE = "perfil"
    FORGET = "olvidar"
    NEW = "nuevo"
    HISTORY = "historial"
    GRAPH = "grafo"
    HELP = "ayuda"


_ALIASES = {
    "tools": Command.TOOLS,
    "herramientas": Command.TOOLS,
    "mcp": Command.TOOLS,
    "perfil": Command.PROFILE,
    "profile": Command.PROFILE,
    "olvidar": Command.FORGET,
    "forget": Command.FORGET,
    "nuevo": Command.NEW,
    "new": Command.NEW,
    "historial": Command.HISTORY,
    "history": Command.HISTORY,
    "grafo": Command.GRAPH,
    "graph": Command.GRAPH,
    "ayuda": Command.HELP,
    "help": Command.HELP,
}


def parse_command(text: str) -> Command | None:
    """Un comando es el mensaje completo: `/tools` o `tools` (así lo inserta el menú de comandos de Teams)."""
    word = text.strip().lower()
    if not word or " " in word:
        return None
    return _ALIASES.get(word.removeprefix("/"))


# ───────────────────────────── Citas ─────────────────────────────

CITATION_RE = re.compile(r"\[([^\[\]\s]+)\]")  # mismo patrón que valida el RAG: [ref]


@dataclass(frozen=True)
class CitationView:
    """Cita numerada lista para el canal: `[n]` en el texto ↔ `position = n`."""

    number: int
    ref: str
    title: str
    url: str | None = None
    year: int | None = None
    origin: str | None = None

    @property
    def abstract(self) -> str:
        parts = [p for p in (str(self.year) if self.year else None, self.origin, self.ref) if p]
        return " · ".join(parts)


def number_citations(answer: str, items: list[dict[str, Any]]) -> tuple[str, list[CitationView]]:
    """Reemplaza cada `[ref]` válido por `[n]` (orden de aparición) y quita los que el RAG no validó.

    El RAG ya devuelve las citas en orden de primera aparición, así que la numeración coincide con la web.
    """
    valid = {i["ref"]: i for i in items if i.get("ref")}
    numbers: dict[str, int] = {}

    def repl(m: re.Match[str]) -> str:
        ref = m.group(1)
        if ref not in valid:
            return "" if _looks_like_ref(ref) else m.group(0)
        numbers.setdefault(ref, len(numbers) + 1)
        return f"[{numbers[ref]}]"

    text = CITATION_RE.sub(repl, answer)
    views = [
        CitationView(
            number=n,
            ref=ref,
            title=str(valid[ref].get("title") or ref),
            url=valid[ref].get("url"),
            year=valid[ref].get("year"),
            origin=valid[ref].get("origin"),
        )
        for ref, n in numbers.items()
    ]
    return re.sub(r"[ \t]+([.,;:])", r"\1", text), views


def _looks_like_ref(token: str) -> bool:
    """Una referencia del agente lleva prefijo o dígitos (W123, kb:doc#2, 2021ApJ...); un `[1]` ya es número."""
    return not token.isdigit() and (any(c.isdigit() for c in token) or ":" in token)


class StreamingCitationNumberer:
    """Numera `[ref]` mientras llegan tokens, sin cortar una referencia a la mitad.

    Retiene el texto desde el último `[` sin cerrar; lo demás sale ya numerado (provisional por orden de aparición).
    """

    def __init__(self) -> None:
        self._pending = ""
        self._numbers: dict[str, int] = {}

    def feed(self, token: str) -> str:
        self._pending += token
        cut = self._pending.rfind("[")
        if cut != -1 and "]" not in self._pending[cut:] and len(self._pending) - cut < 80:
            ready, self._pending = self._pending[:cut], self._pending[cut:]
        else:
            ready, self._pending = self._pending, ""
        return self._number(ready)

    def flush(self) -> str:
        ready, self._pending = self._pending, ""
        return self._number(ready)

    def citations(self, items: list[dict[str, Any]]) -> list[CitationView]:
        """Citas en la MISMA numeración que ya salió en streaming (posición n ↔ `[n]`).

        Teams no permite reescribir texto ya transmitido (403 ContentStreamNotAllowed), así que los `[n]` del stream
        son definitivos. Si el RAG descartó una referencia que ya salió numerada, su posición se conserva con una cita
        que lo dice, en lugar de desplazar la numeración del resto.
        """
        valid = {i["ref"]: i for i in items if i.get("ref")}
        views = []
        for ref, n in sorted(self._numbers.items(), key=lambda kv: kv[1]):
            item = valid.get(ref)
            if item is None:
                views.append(
                    CitationView(number=n, ref=ref, title="Referencia no verificada", origin="descartada por el RAG")
                )
                continue
            views.append(
                CitationView(
                    number=n,
                    ref=ref,
                    title=str(item.get("title") or ref),
                    url=item.get("url"),
                    year=item.get("year"),
                    origin=item.get("origin"),
                )
            )
        return views

    def _number(self, text: str) -> str:
        def repl(m: re.Match[str]) -> str:
            ref = m.group(1)
            if not _looks_like_ref(ref):
                return m.group(0)
            self._numbers.setdefault(ref, len(self._numbers) + 1)
            return f"[{self._numbers[ref]}]"

        return CITATION_RE.sub(repl, text)


# ───────────────────────────── Vista del turno ─────────────────────────────

_TOOL_LABELS = {
    "search_kb": "la base de conocimiento",
    "search_openalex": "OpenAlex",
    "search_ads": "NASA ADS",
    "recall_user": "tu memoria",
}


_MISSING_PREFIX = re.compile(
    r"^\s*(falta(n)?\s+(evidencia|informaci[oó]n)\s*(expl[ií]cita)?\s*(de|sobre|para)?\s*)", re.I
)


def _missing_hint(item: object, limit: int = 80) -> str:
    """El juez del agente describe lo que falta en lenguaje libre: se quita el "Falta evidencia…" redundante y se
    acorta para que la informativa siga siendo legible (y muy por debajo del tope de Teams)."""
    text = _MISSING_PREFIX.sub("", " ".join(str(item or "").split())).strip(" .:;")
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


@dataclass
class TurnView:
    """Acumula el recorrido del turno a partir de los eventos SSE y decide qué mostrar al usuario.

    `apply()` devuelve una actualización informativa solo cuando cambia la fase o se usa una herramienta,
    así se respetan los límites de frecuencia de Teams (ADR-0002 T13).
    """

    conversation_id: str | None = None
    tools: list[str] = field(default_factory=list)
    iterations: int = 0
    retries: int = 0
    evidence: int = 0
    run_id: str | None = None
    answer: str = ""
    citation_items: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    live_ingested: int = 0
    memory_learned: bool = False
    _last_phase: str | None = None

    def apply(self, event: AgentEvent) -> str | None:
        t, d = event.type, event.data
        if t == "conversation":
            self.conversation_id = d.get("conversation_id") or self.conversation_id
            return None
        if t == "tool_call":
            name = str(d.get("tool") or d.get("name") or "herramienta")
            self.tools.append(name)
            self._last_phase = "tools"
            return f"🔎 Buscando en {_TOOL_LABELS.get(name, name)}…"
        if t == "check":
            self.evidence = int(d.get("evidence") or self.evidence)
            if d.get("retry"):
                self.retries += 1
                self._last_phase = "check"
                missing = _missing_hint((d.get("missing") or [None])[0])
                return f"♻️ Falta evidencia{f': {missing}' if missing else ''} · refinando…"
            return self._phase("check", "✅ Evidencia suficiente")
        if t == "planning":
            self.iterations = int(d.get("iteration") or self.iterations + 1)
            return self._phase("planning", "🧭 Planificando la búsqueda…")
        if t in ("start", "memory_load"):
            return self._phase("context", "📚 Cargando tu contexto…")
        if t in ("augment", "generation_start"):
            return self._phase("generation", "✍️ Redactando la respuesta…")
        if t == "citations":
            self.citation_items = list(d.get("items") or [])
            self.answer = str(d.get("answer") or self.answer)
        elif t == "live_ingest":
            self.live_ingested = int(d.get("chunks") or d.get("indexed") or 0)
        elif t == "memory_write":
            self.memory_learned = True
        elif t == "done":
            self.run_id = d.get("run_id") or self.run_id
            self.iterations = int(d.get("iterations") or self.iterations)
            self.retries = int(d.get("retries") if d.get("retries") is not None else self.retries)
            self.evidence = int(d.get("evidence") or self.evidence)
        elif t == "error":
            self.error = str(d.get("message") or "Error del agente")
        return None

    def mark_context_shown(self) -> str:
        """La primera informativa se envía antes del primer evento; así no se repite al llegar `start`."""
        self._last_phase = "context"
        return "📚 Cargando tu contexto…"

    def _phase(self, phase: str, text: str) -> str | None:
        if phase == self._last_phase:
            return None
        self._last_phase = phase
        return text

    @property
    def tool_summary(self) -> str:
        if not self.tools:
            return "ninguna"
        counts: dict[str, int] = {}
        for t in self.tools:
            counts[t] = counts.get(t, 0) + 1
        return ", ".join(f"{t} ×{n}" if n > 1 else t for t, n in counts.items())


def validate_question(text: str) -> str | None:
    """Mensaje para el usuario si la pregunta no cumple el contrato de `/api/chat`; None si es válida."""
    if len(text.strip()) < MIN_QUESTION_CHARS:
        return "Escríbeme una pregunta un poco más completa 🙂 (o usa `ayuda` para ver los comandos)."
    if len(text) > MAX_QUESTION_CHARS:
        return f"Tu mensaje supera los {MAX_QUESTION_CHARS} caracteres. ¿Puedes resumirlo?"
    return None
