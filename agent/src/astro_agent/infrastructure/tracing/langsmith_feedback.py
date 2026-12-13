"""Adaptadores FeedbackPort: 👍/👎 del usuario como feedback de LangSmith sobre el run raíz del turno."""

from __future__ import annotations

import asyncio
import logging

log = logging.getLogger(__name__)

FEEDBACK_KEY = "user_score"


class NoopFeedback:
    """Trazas desactivadas: no hay dónde registrar el feedback."""

    async def record(self, run_id: str, score: int, comment: str | None, user_id: str, channel: str) -> bool:
        return False


class LangSmithFeedback:
    def __init__(self, project: str) -> None:
        from langsmith import Client

        self._client = Client()
        self._project = project
        self._project_id: str | None = None

    def _session_id(self) -> str:
        # LangSmith ≥ 0.16 depreca el feedback sin `session_id` (el proyecto del run) y algunos despliegues ya lo
        # exigen. Se resuelve una vez por proceso.
        if self._project_id is None:
            self._project_id = str(self._client.read_project(project_name=self._project).id)
        return self._project_id

    def _create(self, run_id: str, score: int, comment: str | None, source_info: dict[str, str]) -> None:
        self._client.create_feedback(
            run_id,
            key=FEEDBACK_KEY,
            score=score,
            comment=comment,
            source_info=source_info,
            trace_id=run_id,  # el run_id del turno ES la raíz de la traza
            session_id=self._session_id(),
        )

    async def record(self, run_id: str, score: int, comment: str | None, user_id: str, channel: str) -> bool:
        try:
            await asyncio.to_thread(self._create, run_id, score, comment, {"channel": channel, "user_id": user_id})
            return True
        except Exception:
            log.exception("no se pudo registrar el feedback en LangSmith")
            return False


def build_feedback(tracing_enabled: bool, project: str = "astro-agent"):
    return LangSmithFeedback(project) if tracing_enabled else NoopFeedback()
