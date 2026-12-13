"""Registro en memoria de qué `run_id` (traza LangSmith) produjo cada respuesta, para enlazar el 👍/👎."""

from __future__ import annotations

from collections import OrderedDict


class RunLedger:
    """LRU acotado: (conversación de Teams, id de la actividad respondida) → run_id.

    Vive en memoria a propósito: el feedback llega segundos después de la respuesta. Si el proceso se reinicia,
    se usa el último run de la conversación y, si tampoco existe, el feedback se descarta sin romper nada.
    """

    def __init__(self, max_items: int = 5000) -> None:
        self._by_activity: OrderedDict[tuple[str, str], str] = OrderedDict()
        self._last: OrderedDict[str, str] = OrderedDict()
        self._max = max_items

    def remember(self, external_conversation_id: str, activity_id: str | None, run_id: str) -> None:
        if activity_id:
            self._put(self._by_activity, (external_conversation_id, activity_id), run_id)
        self._put(self._last, external_conversation_id, run_id)

    def lookup(self, external_conversation_id: str, reply_to_id: str | None) -> str | None:
        if reply_to_id and (hit := self._by_activity.get((external_conversation_id, reply_to_id))):
            return hit
        return self._last.get(external_conversation_id)

    def _put(self, store: OrderedDict, key, value: str) -> None:
        store[key] = value
        store.move_to_end(key)
        while len(store) > self._max:
            store.popitem(last=False)
