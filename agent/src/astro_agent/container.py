"""Composition root del agente: el único lugar que conoce adaptadores concretos."""

from __future__ import annotations

from dataclasses import dataclass

from supabase import AsyncClient, acreate_client

from astro_agent.application.ports import EmbeddingsPort, FeedbackPort, LLMPort
from astro_agent.application.use_cases.ask_agent import AskAgentUseCase
from astro_agent.application.use_cases.describe_capabilities import DescribeCapabilitiesUseCase
from astro_agent.application.use_cases.learn_from_turn import LearnFromTurnUseCase
from astro_agent.config import Settings
from astro_agent.infrastructure.archive.s3_interactions import NoopInteractionArchive, S3InteractionArchive
from astro_agent.infrastructure.persistence.supabase_channel_identities import SupabaseChannelIdentityRepository
from astro_agent.infrastructure.persistence.supabase_repositories import (
    SupabaseConversationRepository,
    SupabaseUserMemoryRepository,
)
from astro_agent.infrastructure.rag.http_rag_client import HttpRagClient
from astro_agent.infrastructure.search.mcp_scientific_search import MCPScientificSearch
from astro_agent.infrastructure.tracing.langsmith_feedback import build_feedback
from astro_agent.infrastructure.tracing.langsmith_tracer import build_tracer

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"


@dataclass
class Container:
    settings: Settings
    db: AsyncClient
    ask_agent: AskAgentUseCase
    learn: LearnFromTurnUseCase
    memory: SupabaseUserMemoryRepository
    conversations: SupabaseConversationRepository
    rag: HttpRagClient
    tracing: str
    capabilities: DescribeCapabilitiesUseCase
    identities: SupabaseChannelIdentityRepository
    feedback: FeedbackPort


def build_llm(s: Settings, traced: bool) -> LLMPort:
    if s.llm_provider in ("openai", "nvidia"):
        from astro_agent.infrastructure.llm.openai_compatible import OpenAICompatibleLLM

        if s.llm_provider == "openai":
            return OpenAICompatibleLLM(
                _require(s.openai_api_key, "OPENAI_API_KEY"),
                s.openai_model,
                light_model=s.openai_light_model,
                traced=traced,
            )
        return OpenAICompatibleLLM(
            _require(s.nvidia_api_key, "NVIDIA_API_KEY"),
            s.nvidia_model,
            base_url=NVIDIA_BASE_URL,
            temperature=0.3,
            token_param="max_tokens",
            json_mode=False,
            traced=traced,
        )

    from astro_agent.infrastructure.llm.bedrock_claude import BedrockClaudeLLM

    return BedrockClaudeLLM(s.aws_region, s.bedrock_llm_model, s.bedrock_llm_fallback_model)


def build_embeddings(s: Settings) -> EmbeddingsPort:
    """Solo para la memoria del usuario; el conocimiento lo vectoriza el servicio RAG."""
    if s.embeddings_provider in ("openai", "nvidia"):
        from astro_agent.infrastructure.embeddings.openai_compatible_embeddings import OpenAICompatibleEmbeddings

        if s.embeddings_provider == "openai":
            return OpenAICompatibleEmbeddings(
                _require(s.openai_api_key, "OPENAI_API_KEY"), s.openai_embeddings_model, s.embeddings_dimensions
            )
        return OpenAICompatibleEmbeddings(
            _require(s.nvidia_api_key, "NVIDIA_API_KEY"),
            s.nvidia_embeddings_model,
            s.embeddings_dimensions,
            base_url=NVIDIA_BASE_URL,
            query_passage_hint=True,
        )

    from astro_agent.infrastructure.embeddings.bedrock_titan import BedrockTitanEmbeddings

    return BedrockTitanEmbeddings(s.aws_region, s.bedrock_embeddings_model, s.embeddings_dimensions)


def _require(value: str | None, name: str) -> str:
    if not value:
        raise RuntimeError(f"Falta la variable de entorno {name}")
    return value


async def build_container(settings: Settings) -> Container:
    db = await acreate_client(settings.supabase_url, settings.supabase_service_key)
    tracer = build_tracer(settings.langsmith_api_key, settings.langsmith_project, "agent")

    llm = build_llm(settings, traced=tracer.enabled)
    embeddings = build_embeddings(settings)
    memory = SupabaseUserMemoryRepository(db)
    conversations = SupabaseConversationRepository(db)
    rag = HttpRagClient(settings.rag_url, tracer)
    science = MCPScientificSearch(settings.mcp_url)
    archive = (
        S3InteractionArchive(settings.interactions_bucket, settings.aws_region, settings.interactions_prefix)
        if settings.interactions_bucket
        else NoopInteractionArchive()
    )

    learn = LearnFromTurnUseCase(llm, embeddings, memory)
    ask = AskAgentUseCase(
        llm,
        embeddings,
        rag,
        memory,
        conversations,
        science,
        archive,
        tracer,
        learner=learn.execute,
        max_iterations=settings.max_agent_iterations,
        max_retries=settings.max_agent_retries,
        default_user_id=settings.studio_user_id,
    )
    models = {
        "planner": settings.openai_model if settings.llm_provider == "openai" else settings.llm_provider,
        "light": settings.openai_light_model if settings.llm_provider == "openai" else settings.llm_provider,
    }
    return Container(
        settings,
        db,
        ask,
        learn,
        memory,
        conversations,
        rag,
        "langsmith" if tracer.enabled else "off",
        capabilities=DescribeCapabilitiesUseCase(science, models),
        identities=SupabaseChannelIdentityRepository(db, settings.channel_user_email_domain),
        feedback=build_feedback(tracer.enabled, settings.langsmith_project),
    )
