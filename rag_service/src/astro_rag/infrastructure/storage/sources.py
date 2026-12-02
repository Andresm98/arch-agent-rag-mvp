"""Adaptador DocumentSourcePort: bucket S3 (prefijo configurable)."""

from __future__ import annotations

import asyncio

import boto3

from astro_rag.application.ports import SourceDocument, SourceRef

SUPPORTED = (".pdf", ".docx", ".txt", ".md", ".tex", ".html", ".htm")


class S3DocumentSource:
    name = "s3"

    def __init__(self, bucket: str, prefix: str, region: str) -> None:
        self._bucket = bucket
        self._prefix = prefix
        self._s3 = boto3.client("s3", region_name=region)

    async def list_documents(self) -> list[SourceRef]:
        def _list() -> list[SourceRef]:
            refs: list[SourceRef] = []
            paginator = self._s3.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self._bucket, Prefix=self._prefix):
                for obj in page.get("Contents", []):
                    if obj["Key"].lower().endswith(SUPPORTED):
                        refs.append(SourceRef(key=obj["Key"], version=obj["ETag"].strip('"')))
            return refs

        return await asyncio.to_thread(_list)

    async def fetch(self, ref: SourceRef) -> SourceDocument:
        def _get() -> bytes:
            return self._s3.get_object(Bucket=self._bucket, Key=ref.key)["Body"].read()

        return SourceDocument(
            key=ref.key,
            version=ref.version,
            filename=ref.key.rsplit("/", 1)[-1],
            data=await asyncio.to_thread(_get),
        )
