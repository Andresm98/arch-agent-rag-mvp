"""Configuración por variables de entorno (Docker Compose en local, SSM/GitHub Secrets en AWS)."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Supabase (adaptador de persistencia + auth)
    supabase_url: str
    supabase_service_key: str

    # LLM y embeddings: el proveedor se elige aquí; el agente no se entera.
    llm_provider: Literal["openai", "nvidia", "bedrock"] = "openai"
    embeddings_provider: Literal["openai", "nvidia", "bedrock"] = "openai"
    embeddings_dimensions: int = 1024  # debe coincidir con vector(N) en supabase/migrations

    # OpenAI
    openai_api_key: str | None = None
    openai_model: str = "gpt-5.4-mini"  # planner
    openai_light_model: str = "gpt-5.4-nano"  # result check y memoria
    openai_embeddings_model: str = "text-embedding-3-small"

    # NVIDIA (build.nvidia.com) — alternativo
    nvidia_api_key: str | None = None
    nvidia_model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    nvidia_embeddings_model: str = "nvidia/nemotron-3.5-embed-1b"

    # AWS (S3 para el archivo de interacciones; Bedrock solo si se elige como proveedor)
    aws_region: str = "us-east-1"
    bedrock_llm_model: str = "anthropic.claude-opus-5-5"
    bedrock_llm_fallback_model: str | None = "anthropic.claude-opus-4-8"
    bedrock_embeddings_model: str = "amazon.titan-embed-text-v2:0"

    # MCP
    mcp_url: str = "http://mcp-server:8001/mcp"

    # Servicio RAG (R · A · G e ingesta en vivo): el agente es su cliente
    rag_url: str = "http://rag-api:8002"

    # Memoria episódica: S3 interactions/<user>/<conversación>.json
    interactions_bucket: str | None = None
    interactions_prefix: str = "interactions/"

    # Trazas (LangSmith). Sin API key → desactivadas.
    langsmith_api_key: str | None = None
    langsmith_project: str = "astro-agent"

    # API
    cors_origins: str = "http://localhost:3000"
    max_agent_iterations: int = 4
    max_agent_retries: int = 1

    # LangGraph Studio: usuario con el que se ejecutan los turnos lanzados desde Studio
    studio_user_id: str | None = None
    rate_limit_per_minute: int = 10

    # Canales de confianza (ADR-0002): teams-channel llama por la red interna con este token.
    # Vacío → autenticación de canales desactivada (solo la web con JWT de Supabase).
    agent_service_token: str | None = None
    trusted_channels: str = "teams"
    # Dominio de los correos sintéticos de los usuarios sombra (nunca reciben correo).
    channel_user_email_domain: str = "channels.astro-agent.invalid"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
