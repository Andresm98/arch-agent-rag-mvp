"""Adaptador InteractionArchivePort: memoria episódica en S3.

s3://<bucket>/interactions/<user_id>/<conversation_id>.json  — un documento por conversación con todos sus turnos.
Fuera del camino crítico de lectura: sirve para auditoría, replay y datasets de evaluación.
(La base de conocimiento solo sincroniza el prefijo docs/, así que esto nunca entra al RAG global.)
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import boto3
from botocore.exceptions import ClientError


class S3InteractionArchive:
    def __init__(self, bucket: str, region: str, prefix: str = "interactions/") -> None:
        self._bucket = bucket
        self._prefix = prefix
        self._s3 = boto3.client("s3", region_name=region)

    def _key(self, user_id: str, conversation_id: str) -> str:
        return f"{self._prefix}{user_id}/{conversation_id}.json"

    async def append_turn(self, user_id: str, conversation_id: str, turn: dict[str, Any]) -> str:
        key = self._key(user_id, conversation_id)
        await asyncio.to_thread(self._append, key, user_id, conversation_id, turn)
        return f"s3://{self._bucket}/{key}"

    def _append(self, key: str, user_id: str, conversation_id: str, turn: dict[str, Any]) -> None:
        try:
            raw = self._s3.get_object(Bucket=self._bucket, Key=key)["Body"].read()
            doc = json.loads(raw)
        except ClientError as exc:
            if exc.response["Error"]["Code"] not in ("NoSuchKey", "404"):
                raise
            doc = {
                "schema": "astro-agent/interaction@1",
                "user_id": user_id,
                "conversation_id": conversation_id,
                "created_at": datetime.now(UTC).isoformat(),
                "turns": [],
            }
        doc["turns"] = [t for t in doc["turns"] if t.get("turn") != turn.get("turn")] + [turn]
        doc["updated_at"] = datetime.now(UTC).isoformat()
        self._s3.put_object(
            Bucket=self._bucket,
            Key=key,
            Body=json.dumps(doc, ensure_ascii=False, indent=2).encode(),
            ContentType="application/json",
        )


class NoopInteractionArchive:
    async def append_turn(self, user_id: str, conversation_id: str, turn: dict[str, Any]) -> str:
        return "archivo desactivado (sin bucket)"
