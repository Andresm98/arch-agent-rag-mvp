"""Adaptadores de ConversationMapPort.

- PgConversationMap: Postgres estándar (asyncpg) sobre `channel_conversations` (ADR-0002 §6.3, migración 0009).
  Hoy apunta a Supabase con el rol `teams_channel` (RLS: solo filas channel='teams'); mañana a cualquier Postgres
  cambiando solo `TEAMS_DATABASE_URL` (ADR-0002 T7).
- InMemoryConversationMap: local / Agents Playground / tests, cuando no hay base configurada.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any

import asyncpg


@dataclass
class _Row:
    conversation_id: str
    conversation_ref: dict[str, Any] | None = None
    last_run_id: str | None = None


class InMemoryConversationMap:
    def __init__(self) -> None:
        self._data: dict[tuple[str, str], _Row] = {}

    async def get(self, channel: str, external_conversation_id: str) -> str | None:
        row = self._data.get((channel, external_conversation_id))
        return row.conversation_id if row else None

    async def set(
        self,
        channel: str,
        external_conversation_id: str,
        conversation_id: str,
        conversation_ref: dict[str, Any] | None = None,
    ) -> None:
        prev = self._data.get((channel, external_conversation_id))
        ref = conversation_ref if conversation_ref is not None else (prev.conversation_ref if prev else None)
        self._data[(channel, external_conversation_id)] = _Row(conversation_id, ref, prev.last_run_id if prev else None)

    async def clear(self, channel: str, external_conversation_id: str) -> None:
        self._data.pop((channel, external_conversation_id), None)

    async def remember_run(self, channel: str, external_conversation_id: str, run_id: str) -> None:
        if row := self._data.get((channel, external_conversation_id)):
            row.last_run_id = run_id

    async def last_run(self, channel: str, external_conversation_id: str) -> str | None:
        row = self._data.get((channel, external_conversation_id))
        return row.last_run_id if row else None

    async def aclose(self) -> None:
        return None


class PgConversationMap:
    """Rol Postgres de privilegios mínimos: solo lee/escribe `channel_conversations` (ADR-0002 §9)."""

    def __init__(self, dsn: str, min_size: int = 1, max_size: int = 5) -> None:
        self._dsn = dsn
        self._min, self._max = min_size, max_size
        self._pool: asyncpg.Pool | None = None
        self._lock = asyncio.Lock()

    async def _p(self) -> asyncpg.Pool:
        if self._pool is None:
            async with self._lock:  # dos turnos simultáneos al arrancar no deben crear dos pools
                if self._pool is None:
                    # statement_cache_size=0: compatible con poolers en modo transacción (Supavisor/PgBouncer).
                    self._pool = await asyncpg.create_pool(
                        self._dsn, min_size=self._min, max_size=self._max, statement_cache_size=0
                    )
        return self._pool

    async def get(self, channel: str, external_conversation_id: str) -> str | None:
        row = await (await self._p()).fetchrow(
            "select conversation_id from channel_conversations where channel = $1 and external_conversation_id = $2",
            channel,
            external_conversation_id,
        )
        return str(row["conversation_id"]) if row else None

    async def set(
        self,
        channel: str,
        external_conversation_id: str,
        conversation_id: str,
        conversation_ref: dict[str, Any] | None = None,
    ) -> None:
        await (await self._p()).execute(
            """
            insert into channel_conversations
                   (channel, external_conversation_id, conversation_id, conversation_ref, updated_at)
            values ($1, $2, $3::uuid, $4::jsonb, now())
            on conflict (channel, external_conversation_id) do update
               set conversation_id  = excluded.conversation_id,
                   conversation_ref = coalesce(excluded.conversation_ref, channel_conversations.conversation_ref),
                   last_run_id      = null,
                   updated_at       = now()
            """,
            channel,
            external_conversation_id,
            conversation_id,
            json.dumps(conversation_ref) if conversation_ref is not None else None,
        )

    async def clear(self, channel: str, external_conversation_id: str) -> None:
        await (await self._p()).execute(
            "delete from channel_conversations where channel = $1 and external_conversation_id = $2",
            channel,
            external_conversation_id,
        )

    async def remember_run(self, channel: str, external_conversation_id: str, run_id: str) -> None:
        await (await self._p()).execute(
            "update channel_conversations set last_run_id = $3, updated_at = now() "
            "where channel = $1 and external_conversation_id = $2",
            channel,
            external_conversation_id,
            run_id,
        )

    async def last_run(self, channel: str, external_conversation_id: str) -> str | None:
        row = await (await self._p()).fetchrow(
            "select last_run_id from channel_conversations where channel = $1 and external_conversation_id = $2",
            channel,
            external_conversation_id,
        )
        return row["last_run_id"] if row else None

    async def aclose(self) -> None:
        if self._pool is not None:
            await self._pool.close()
