"""Adaptadores de persistencia del AGENTE sobre Supabase: memoria del usuario y conversaciones.

Las tablas knowledge_* NO se tocan aquí: son propiedad del servicio RAG.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from supabase import AsyncClient

from astro_agent.domain.models import ChatTurn, UserProfile


def _vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


def _now() -> str:
    return datetime.now(UTC).isoformat()


class SupabaseUserMemoryRepository:
    def __init__(self, client: AsyncClient) -> None:
        self._db = client

    async def get_profile(self, user_id: str) -> UserProfile:
        res = await self._db.table("user_profiles").select("profile").eq("user_id", user_id).execute()
        data: dict[str, Any] = res.data[0]["profile"] if res.data else {}
        return UserProfile(
            user_id=user_id,
            nivel=data.get("nivel") or "intermedio",
            tono=data.get("tono"),
            jerga=data.get("jerga", []),
            temas=data.get("temas", []),
            preferencias=data.get("preferencias", []),
        )

    async def save_profile(self, profile: UserProfile) -> None:
        await (
            self._db.table("user_profiles")
            .upsert({"user_id": profile.user_id, "profile": profile.to_dict(), "updated_at": _now()})
            .execute()
        )

    async def add_memories(self, user_id: str, memories: Sequence[tuple[str, list[float]]]) -> None:
        if memories:
            await (
                self._db.table("user_memories")
                .insert([{"user_id": user_id, "content": c, "embedding": _vec(v)} for c, v in memories])
                .execute()
            )

    async def search_memories(self, user_id: str, embedding: list[float], limit: int) -> list[str]:
        res = await self._db.rpc(
            "match_user_memories",
            {"p_user_id": user_id, "query_embedding": _vec(embedding), "match_count": limit},
        ).execute()
        return [r["content"] for r in res.data or []]

    async def forget_user(self, user_id: str) -> None:
        await self._db.table("user_memories").delete().eq("user_id", user_id).execute()
        await self._db.table("user_profiles").delete().eq("user_id", user_id).execute()


class SupabaseConversationRepository:
    def __init__(self, client: AsyncClient) -> None:
        self._db = client

    async def ensure(self, conversation_id: str, user_id: str, title: str) -> None:
        existing = await self._db.table("conversations").select("user_id").eq("id", conversation_id).execute()
        if not existing.data:
            await (
                self._db.table("conversations")
                .insert({"id": conversation_id, "user_id": user_id, "title": title, "updated_at": _now()})
                .execute()
            )
        elif existing.data[0]["user_id"] != user_id:
            raise PermissionError("La conversación pertenece a otro usuario")

    async def recent_turns(self, conversation_id: str, limit: int) -> list[ChatTurn]:
        res = await (
            self._db.table("messages")
            .select("role, content")
            .eq("conversation_id", conversation_id)
            .order("id", desc=True)
            .limit(limit)
            .execute()
        )
        return [ChatTurn(r["role"], r["content"].get("text", "")) for r in reversed(res.data or [])]

    async def append(self, conversation_id: str, role: str, content: dict[str, Any]) -> int | None:
        res = await (
            self._db.table("messages")
            .insert({"conversation_id": conversation_id, "role": role, "content": content})
            .execute()
        )
        await self._db.table("conversations").update({"updated_at": _now()}).eq("id", conversation_id).execute()
        return res.data[0]["id"] if res.data else None

    async def save_report(self, message_id: int, report: dict[str, Any]) -> None:
        await self._db.table("messages").update({"report": report}).eq("id", message_id).execute()

    async def count_turns(self, conversation_id: str) -> int:
        res = await (
            self._db.table("messages")
            .select("id", count="exact")
            .eq("conversation_id", conversation_id)
            .eq("role", "user")
            .execute()
        )
        return res.count or 0

    async def list_for_user(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        res = await (
            self._db.table("conversations")
            .select("id, title, created_at, updated_at, messages(count)")
            .eq("user_id", user_id)
            .order("updated_at", desc=True)
            .limit(limit)
            .execute()
        )
        return [
            {
                "id": r["id"],
                "title": r["title"] or "(sin título)",
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
                "messages": (r.get("messages") or [{"count": 0}])[0]["count"],
            }
            for r in res.data or []
        ]

    async def messages(self, conversation_id: str, user_id: str) -> list[dict[str, Any]]:
        await self._owned(conversation_id, user_id)
        res = await (
            self._db.table("messages")
            .select("role, content, report, created_at")
            .eq("conversation_id", conversation_id)
            .order("id")
            .execute()
        )
        return [
            {
                "role": r["role"],
                "text": r["content"].get("text", ""),
                "citations": r["content"].get("citations", []),
                "report": r.get("report"),
                "created_at": r["created_at"],
            }
            for r in res.data or []
        ]

    async def delete(self, conversation_id: str, user_id: str) -> None:
        await self._owned(conversation_id, user_id)
        await self._db.table("conversations").delete().eq("id", conversation_id).execute()

    async def _owned(self, conversation_id: str, user_id: str) -> None:
        res = await self._db.table("conversations").select("user_id").eq("id", conversation_id).execute()
        if not res.data or res.data[0]["user_id"] != user_id:
            raise PermissionError("Conversación no encontrada")
