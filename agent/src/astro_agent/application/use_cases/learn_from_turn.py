"""Caso de uso: aprender el estilo del usuario a partir de un turno de conversación.

Escribe SOLO en la memoria del usuario, nunca en la base de conocimiento científica.
"""

from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from astro_agent.application.ports import EmbeddingsPort, LLMPort, UserMemoryRepository
from astro_agent.application.prompts import MEMORY_EXTRACTION_SYSTEM
from astro_agent.domain.models import ProfileDelta

log = logging.getLogger(__name__)


class _ExtractionSchema(BaseModel):
    nivel: str | None = None
    tono: str | None = None
    jerga: list[str] = Field(default_factory=list)
    temas: list[str] = Field(default_factory=list)
    preferencias: list[str] = Field(default_factory=list)
    memories: list[str] = Field(default_factory=list)


class LearnFromTurnUseCase:
    def __init__(self, llm: LLMPort, embeddings: EmbeddingsPort, memory: UserMemoryRepository) -> None:
        self._llm = llm
        self._embeddings = embeddings
        self._memory = memory

    async def execute(self, user_id: str, question: str, answer: str) -> dict:
        """Actualiza perfil y memorias. Devuelve qué se aprendió (para hacerlo visible)."""
        try:
            out = await self._llm.structured(
                MEMORY_EXTRACTION_SYSTEM,
                f"<user>{question}</user>\n<assistant>{answer[:4000]}</assistant>",
                _ExtractionSchema,
            )
            profile = await self._memory.get_profile(user_id)
            # Jerga = expresiones que el usuario ESCRIBIÓ: filtro determinista contra alucinaciones del modelo.
            jerga = [j for j in out.jerga if j.strip() and j.strip().lower() in question.lower()]
            delta = ProfileDelta(out.nivel, out.tono, jerga, out.temas, out.preferencias)
            merged = profile.merge(delta)
            await self._memory.save_profile(merged)

            if out.memories:
                vectors = await self._embeddings.embed(out.memories)
                await self._memory.add_memories(user_id, list(zip(out.memories, vectors, strict=True)))

            return {
                "ok": True,
                "nivel": merged.nivel,
                "tono": merged.tono,
                "new_jerga": [j for j in merged.jerga if j not in profile.jerga],
                "new_temas": [t for t in merged.temas if t not in profile.temas],
                "new_preferencias": [p for p in merged.preferencias if p not in profile.preferencias],
                "new_memories": out.memories,
            }
        except Exception as exc:
            # El aprendizaje es best-effort: nunca debe romper la experiencia del usuario.
            log.exception("learn_from_turn failed for user %s", user_id)
            return {"ok": False, "error": str(exc)[:200]}
