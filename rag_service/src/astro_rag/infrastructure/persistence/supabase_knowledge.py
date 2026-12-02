"""Adaptador KnowledgeRepository sobre Supabase (pgvector). Dueño exclusivo de las tablas knowledge_*."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from supabase import AsyncClient

from astro_rag.domain.models import GLOBAL_SCOPE, Chunk, DocumentMetadata, Evidence


def _vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


class SupabaseKnowledgeRepository:
    def __init__(self, client: AsyncClient) -> None:
        self._db = client

    async def search(
        self,
        embedding: list[float],
        limit: int,
        stance: str | None = None,
        year_gte: int | None = None,
        session_scope: str | None = None,
    ) -> list[Evidence]:
        res = await self._db.rpc(
            "match_knowledge_chunks_scoped",
            {
                "query_embedding": _vec(embedding),
                "match_count": limit,
                "filter_stance": stance,
                "min_year": year_gte,
                "session_scope": session_scope,
            },
        ).execute()
        out: list[Evidence] = []
        for r in res.data or []:
            ref = r["arxiv_id"] or f"kb:{r['chunk_id']}"
            out.append(
                Evidence(
                    ref=ref,
                    title=r["title"] or "(sin título)",
                    content=r["content"],
                    origin="knowledge_base" if r["scope"] == GLOBAL_SCOPE else r["origin"],
                    year=r["year"],
                    source_type=r["source_type"],
                    stance=r["stance"],
                    url=r.get("url")
                    or (f"https://arxiv.org/abs/{r['arxiv_id']}" if _looks_arxiv(r["arxiv_id"]) else None),
                    score=round(r["similarity"], 4) if r.get("similarity") is not None else None,
                    scope=r["scope"],
                )
            )
        return out

    async def list_indexed(self, origin: str) -> dict[str, str]:
        res = await (
            self._db.table("knowledge_documents")
            .select("source_key, source_version")
            .eq("origin", origin)
            .eq("scope", GLOBAL_SCOPE)
            .execute()
        )
        return {r["source_key"]: r["source_version"] or "" for r in res.data or []}

    async def upsert_document(
        self,
        source_key: str,
        source_version: str,
        content_hash: str,
        metadata: DocumentMetadata,
        chunks: Sequence[Chunk],
        origin: str,
        scope: str,
        url: str | None = None,
    ) -> None:
        await self.delete_document(source_key)  # reemplazo completo: simple e idempotente
        doc = await (
            self._db.table("knowledge_documents")
            .insert(
                {
                    "source_key": source_key,
                    "source_version": source_version,
                    "content_hash": content_hash,
                    "title": metadata.title,
                    "year": metadata.year,
                    "source_type": metadata.source_type.value,
                    "topic": metadata.topic,
                    "stance": metadata.stance,
                    "arxiv_id": metadata.arxiv_id,
                    "doi": metadata.doi,
                    "origin": origin,
                    "scope": scope,
                    "url": url,
                }
            )
            .execute()
        )
        doc_id = doc.data[0]["id"]
        rows = [
            {
                "document_id": doc_id,
                "chunk_index": c.index,
                "content": c.content,
                "stance": metadata.stance,
                "embedding": _vec(c.embedding),
            }
            for c in chunks
        ]
        for i in range(0, len(rows), 50):
            await self._db.table("knowledge_chunks").insert(rows[i : i + 50]).execute()

    async def delete_document(self, source_key: str) -> None:
        await self._db.table("knowledge_documents").delete().eq("source_key", source_key).execute()

    async def list_stances(self) -> list[str]:
        res = await (
            self._db.table("knowledge_documents")
            .select("stance")
            .eq("scope", GLOBAL_SCOPE)
            .not_.is_("stance", "null")
            .execute()
        )
        return sorted({r["stance"] for r in res.data or []})

    async def stats(self, session_scope: str | None = None) -> dict[str, Any]:
        docs = await (
            self._db.table("knowledge_documents")
            .select("source_key, title, stance, origin, scope, created_at, knowledge_chunks(count)")
            .in_("scope", [GLOBAL_SCOPE, *([session_scope] if session_scope else [])])
            .order("created_at", desc=True)
            .execute()
        )
        documents = [
            {
                "key": r["source_key"],
                "title": r["title"],
                "stance": r["stance"],
                "origin": r["origin"],
                "scope": r["scope"],
                "chunks": (r.get("knowledge_chunks") or [{"count": 0}])[0]["count"],
                "indexed_at": r["created_at"],
            }
            for r in docs.data or []
        ]
        global_docs = [d for d in documents if d["scope"] == GLOBAL_SCOPE]
        session_docs = [d for d in documents if d["scope"] != GLOBAL_SCOPE]
        by_stance: dict[str, int] = {}
        for d in global_docs:
            key = d["stance"] or "sin_postura"
            by_stance[key] = by_stance.get(key, 0) + 1
        return {
            "documents": len(global_docs),
            "chunks": sum(d["chunks"] for d in global_docs),
            "by_stance": by_stance,
            "last_indexed_at": global_docs[0]["indexed_at"] if global_docs else None,
            "items": global_docs,
            "session": {
                "documents": len(session_docs),
                "chunks": sum(d["chunks"] for d in session_docs),
                "items": session_docs,
            },
        }


def _looks_arxiv(ref: str | None) -> bool:
    return bool(ref) and ref[:4].isdigit() and "." in ref
