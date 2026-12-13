"""Adaptive Cards 1.5 del canal (JSON puro). Cada builder es una función pura y testeable.

Límite de Teams: ~28 KB por mensaje (ADR-0002 §8.3): las listas se recortan.
"""

from __future__ import annotations

from typing import Any

from astro_teams.domain.models import TurnView

CONTENT_TYPE = "application/vnd.microsoft.card.adaptive"
_SCHEMA = "http://adaptivecards.io/schemas/adaptive-card.json"


def _card(body: list[dict[str, Any]], actions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    card: dict[str, Any] = {"type": "AdaptiveCard", "$schema": _SCHEMA, "version": "1.5", "body": body}
    if actions:
        card["actions"] = actions
    return card


def _title(text: str) -> dict[str, Any]:
    return {"type": "TextBlock", "text": text, "weight": "Bolder", "size": "Medium", "wrap": True}


def _text(text: str, **kw: Any) -> dict[str, Any]:
    return {"type": "TextBlock", "text": text, "wrap": True, **kw}


def turn_report(turn: TurnView) -> dict[str, Any]:
    """Reporte del turno: resumen visible + detalle desplegable (Action.ToggleVisibility)."""
    summary = (
        f"{turn.iterations} ronda(s) del planner · {len(turn.tools)} herramienta(s) · "
        f"{turn.evidence} evidencia(s) · {turn.retries} refine & retry"
    )
    facts = [
        {"title": "Herramientas", "value": turn.tool_summary},
        {"title": "Rondas del planner", "value": str(turn.iterations)},
        {"title": "Refine & retry", "value": str(turn.retries)},
        {"title": "Evidencias", "value": str(turn.evidence)},
        {"title": "Citas validadas", "value": str(len(turn.citation_items))},
        {"title": "Memoria de estilo", "value": "actualizada" if turn.memory_learned else "sin cambios"},
    ]
    if turn.run_id:
        facts.append({"title": "Traza (run_id)", "value": turn.run_id})
    return _card(
        [
            {
                "type": "ColumnSet",
                "columns": [
                    {"type": "Column", "width": "stretch", "items": [_text("📊 **Reporte del turno**")]},
                ],
            },
            _text(summary, isSubtle=True, size="Small", spacing="None"),
            {"type": "FactSet", "id": "detail", "isVisible": False, "facts": facts},
        ],
        [{"type": "Action.ToggleVisibility", "title": "Ver detalle", "targetElements": ["detail"]}],
    )


def capabilities(caps: dict[str, Any]) -> dict[str, Any]:
    body: list[dict[str, Any]] = [
        _title("🧰 Capacidades del agente"),
        _text("**Herramientas del agente**", spacing="Medium"),
    ]
    for t in (caps.get("agent_tools") or [])[:15]:
        source = f" · _{t['source']}_" if t.get("source") else ""
        body.append(_text(f"• **{t.get('name')}** — {t.get('description', '')}{source}", size="Small", spacing="Small"))
    for server in (caps.get("mcp_servers") or [])[:5]:
        status = server.get("status", "unavailable")
        icon = "🟢" if status == "connected" else "🔴"
        body.append(_text(f"**Servidor MCP · {server.get('name')}** {icon} {status}", spacing="Medium"))
        for t in (server.get("tools") or [])[:15]:
            body.append(_text(f"• **{t.get('name')}** — {t.get('description', '')}", size="Small", spacing="Small"))
    models = caps.get("models") or {}
    if models:
        txt = " · ".join(f"{k}: {v}" for k, v in models.items() if v)
        body.append(_text(f"Modelos — {txt}", isSubtle=True, size="Small", spacing="Medium"))
    return _card(body)


def profile(p: dict[str, Any]) -> dict[str, Any]:
    def join(key: str) -> str:
        vals = p.get(key) or []
        return ", ".join(str(v) for v in vals[:15]) if vals else "—"

    facts = [
        {"title": "Nivel", "value": str(p.get("nivel") or "—")},
        {"title": "Tono", "value": str(p.get("tono") or "—")},
        {"title": "Temas", "value": join("temas")},
        {"title": "Preferencias", "value": join("preferencias")},
        {"title": "Tus modismos", "value": join("jerga")},
    ]
    return _card(
        [
            _title("🪪 Lo que aprendí de tu estilo"),
            {"type": "FactSet", "facts": facts},
            _text(
                "Solo guardo estilo, nunca datos científicos. Usa `olvidar` para borrarlo.", isSubtle=True, size="Small"
            ),
        ]
    )


def history(items: list[dict[str, Any]], active_id: str | None) -> dict[str, Any]:
    if not items:
        return _card([_title("🗂️ Tus conversaciones"), _text("Aún no tienes conversaciones.")])
    body: list[dict[str, Any]] = [_title("🗂️ Tus conversaciones recientes")]
    for it in items[:10]:
        title = str(it.get("title") or "(sin título)")[:80]
        mark = " · **activa**" if it.get("id") == active_id else ""
        date = str(it.get("updated_at") or "")[:10]
        body.append(
            {
                "type": "ColumnSet",
                "spacing": "Small",
                "columns": [
                    {
                        "type": "Column",
                        "width": "stretch",
                        "items": [_text(f"{title}{mark}"), _text(date, isSubtle=True, size="Small", spacing="None")],
                    },
                    {
                        "type": "Column",
                        "width": "auto",
                        "verticalContentAlignment": "Center",
                        "items": [
                            {
                                "type": "ActionSet",
                                "actions": [
                                    {
                                        "type": "Action.Submit",
                                        "title": "Retomar",
                                        "data": {"action": "resume", "conversation_id": it.get("id"), "title": title},
                                    }
                                ],
                            }
                        ],
                    },
                ],
            }
        )
    return _card(body, [{"type": "Action.Submit", "title": "🆕 Nueva conversación", "data": {"action": "new"}}])


def forget_confirmation() -> dict[str, Any]:
    return _card(
        [
            _title("🧹 ¿Borrar tu memoria?"),
            _text(
                "Olvidaré tu perfil de estilo y tus recuerdos. Tus conversaciones se conservan. No se puede deshacer."
            ),
        ],
        [
            {
                "type": "Action.Submit",
                "title": "Sí, borrar",
                "style": "destructive",
                "data": {"action": "forget_confirm"},
            },
            {"type": "Action.Submit", "title": "Cancelar", "data": {"action": "forget_cancel"}},
        ],
    )


HELP_COMMANDS = [
    ("tools", "Herramientas del agente y servidores MCP"),
    ("perfil", "Lo que aprendí de tu estilo (solo en privado)"),
    ("olvidar", "Borrar tu memoria (solo en privado)"),
    ("nuevo", "Empezar una conversación nueva"),
    ("historial", "Tus conversaciones recientes (solo en privado)"),
    ("grafo", "Ver el grafo del agente en vivo"),
    ("ayuda", "Esta ayuda"),
]


def help_card(web_url: str | None) -> dict[str, Any]:
    body: list[dict[str, Any]] = [
        _title("🔭 Astro Agent"),
        _text(
            "Analizo controversias de astrofísica (p. ej. la tensión de Hubble) buscando evidencia de **todas las "
            "posturas** y citando fuentes. Pregúntame lo que quieras; en canales, mencióname con @."
        ),
        {"type": "FactSet", "facts": [{"title": c, "value": d} for c, d in HELP_COMMANDS]},
    ]
    actions = [{"type": "Action.OpenUrl", "title": "Abrir la app web", "url": web_url}] if web_url else None
    return _card(body, actions)
