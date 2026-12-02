"""A · Augmentation: reglas de síntesis + estilo del usuario + historial + evidencia + pregunta."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from astro_rag.application.prompts import SYNTHESIS_SYSTEM
from astro_rag.domain.models import AugmentedPrompt, Evidence, Turn


class AugmentUseCase:
    def __init__(self, history_chars: int = 4000) -> None:
        self._history_chars = history_chars

    def execute(
        self,
        question: str,
        evidence: Sequence[Evidence],
        history: Sequence[Turn] = (),
        style: str = "",
        caveat: str = "",
    ) -> AugmentedPrompt:
        """`style` lo aporta el agente (memoria del usuario): el RAG no conoce al usuario, solo lo aplica."""
        system = SYNTHESIS_SYSTEM + (f"\n\n{style.strip()}" if style.strip() else "")
        history_block = self._history_block(history)
        evidence_block = "\n\n".join(e.as_prompt_block() for e in evidence) or "(no se encontró evidencia)"
        caveat_block = f"\n\nAdvertencia: la evidencia es incompleta. Falta: {caveat}" if caveat else ""
        prompt = f"{history_block}{evidence_block}{caveat_block}\n\nPregunta del usuario: {question}"

        blocks = [
            {"name": "System prompt (reglas de síntesis)", "chars": len(SYNTHESIS_SYSTEM)},
            {"name": "Estilo del usuario (memoria del agente)", "chars": len(style.strip())},
            {"name": f"Historial de la conversación ({len(history)} turnos)", "chars": len(history_block)},
            {"name": f"Evidencia recuperada ({len(evidence)} chunks)", "chars": len(evidence_block)},
            {"name": "Pregunta del usuario", "chars": len(question)},
        ]
        view = {
            "blocks": blocks,
            "total_chars": len(system) + len(prompt),
            "approx_tokens": (len(system) + len(prompt)) // 4,
            "by_origin": dict(Counter(e.origin for e in evidence)),
            "by_stance": dict(Counter(e.stance or "sin_postura" for e in evidence)),
            "refs": sorted({e.ref for e in evidence}),
            "prompt_preview": prompt[:1500],
            "style_preview": style.strip(),
        }
        return AugmentedPrompt(system, prompt, view)

    def _history_block(self, history: Sequence[Turn]) -> str:
        if not history:
            return ""
        lines: list[str] = []
        budget = self._history_chars
        for t in reversed(history):  # se priorizan los turnos más recientes
            line = f"{'Usuario' if t.role == 'user' else 'Asistente'}: {t.content.strip()}"
            if len(line) > budget:
                line = line[:budget]
            lines.append(line)
            budget -= len(line)
            if budget <= 0:
                break
        return "<conversation_history>\n" + "\n".join(reversed(lines)) + "\n</conversation_history>\n\n"
