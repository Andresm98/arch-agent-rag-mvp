"""Regla de dominio: cómo se divide un texto en chunks (por párrafos, con solapamiento)."""

from __future__ import annotations

import re


def split_text(text: str, max_chars: int = 3200, overlap_chars: int = 400) -> list[str]:
    """~800 tokens por chunk (≈4 chars/token) con ~100 tokens de solapamiento."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    current = ""

    for para in paragraphs:
        while len(para) > max_chars:  # párrafo gigante: cortarlo en duro
            chunks.extend(_flush(current))
            current = ""
            chunks.append(para[:max_chars])
            para = para[max_chars - overlap_chars :]
        if len(current) + len(para) + 2 > max_chars and current:
            chunks.append(current)
            current = current[-overlap_chars:] + "\n\n" + para
        else:
            current = f"{current}\n\n{para}" if current else para

    chunks.extend(_flush(current))
    return chunks


def _flush(current: str) -> list[str]:
    return [current] if current.strip() else []
