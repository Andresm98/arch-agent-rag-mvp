"""Composition root del servicio RAG."""

from __future__ import annotations

from dataclasses import dataclass

from openai import AsyncOpenAI
from supabase import AsyncClient, acreate_client

from astro_rag.application.use_cases.augment import AugmentUseCase
from astro_rag.application.use_cases.generate import GenerateUseCase
from astro_rag.application.use_cases.ingest_document import IngestDocumentUseCase
from astro_rag.application.use_cases.ingest_live import IngestLiveUseCase
from astro_rag.application.use_cases.retrieve import RetrieveUseCase
from astro_rag.config import Settings
from astro_rag.infrastructure.embeddings.openai_compatible_embeddings import OpenAICompatibleEmbeddings
from astro_rag.infrastructure.llm.openai_compatible import OpenAICompatibleLLM
from astro_rag.infrastructure.persistence.supabase_knowledge import SupabaseKnowledgeRepository
from astro_rag.infrastructure.text.extractor import MultiFormatExtractor
from astro_rag.infrastructure.tracing.langsmith_tracer import build_tracer

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"


@dataclass
class Container:
    settings: Settings
    db: AsyncClient
    tracer: object
    knowledge: SupabaseKnowledgeRepository
    retrieve: RetrieveUseCase
    augment: AugmentUseCase
    generate: GenerateUseCase
    ingest: IngestDocumentUseCase
    ingest_live: IngestLiveUseCase


def _openai_client(api_key: str, base_url: str | None, traced: bool) -> AsyncOpenAI:
    client = AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=180, max_retries=2)
    if traced:  # cada llamada al LLM queda en LangSmith con tokens y latencia
        from langsmith.wrappers import wrap_openai

        client = wrap_openai(client)
    return client


async def build_container(s: Settings) -> Container:
    db = await acreate_client(s.supabase_url, s.supabase_service_key)
    tracer = build_tracer(s.langsmith_api_key, s.langsmith_project, "rag-service")

    if s.llm_provider == "nvidia":
        client = _openai_client(_require(s.nvidia_api_key, "NVIDIA_API_KEY"), NVIDIA_BASE_URL, tracer.enabled)
        llm = OpenAICompatibleLLM(client, s.nvidia_model, token_param="max_tokens", temperature=0.3, json_mode=False)
        embeddings = OpenAICompatibleEmbeddings(
            s.nvidia_api_key or "", s.nvidia_embeddings_model, s.embeddings_dimensions, NVIDIA_BASE_URL,
            query_passage_hint=True,
        )  # fmt: skip
    else:
        client = _openai_client(_require(s.openai_api_key, "OPENAI_API_KEY"), None, tracer.enabled)
        llm = OpenAICompatibleLLM(client, s.rag_model)
        embeddings = OpenAICompatibleEmbeddings(
            s.openai_api_key or "", s.openai_embeddings_model, s.embeddings_dimensions
        )

    knowledge = SupabaseKnowledgeRepository(db)
    return Container(
        settings=s,
        db=db,
        tracer=tracer,
        knowledge=knowledge,
        retrieve=RetrieveUseCase(embeddings, knowledge, tracer),
        augment=AugmentUseCase(),
        generate=GenerateUseCase(llm, tracer),
        ingest=IngestDocumentUseCase(MultiFormatExtractor(), llm, embeddings, knowledge),
        ingest_live=IngestLiveUseCase(embeddings, knowledge, tracer),
    )


def _require(value: str | None, name: str) -> str:
    if not value:
        raise RuntimeError(f"Falta la variable de entorno {name}")
    return value
