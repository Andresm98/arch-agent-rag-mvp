"""Configuración del servicio RAG por variables de entorno."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    supabase_url: str
    supabase_service_key: str

    # LLM (G: generación; indexado: metadatos) y embeddings (R)
    llm_provider: Literal["openai", "nvidia"] = "openai"
    openai_api_key: str | None = None
    rag_model: str = "gpt-5.4-mini"
    openai_embeddings_model: str = "text-embedding-3-small"
    nvidia_api_key: str | None = None
    nvidia_model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    nvidia_embeddings_model: str = "nvidia/nemotron-3.5-embed-1b"
    embeddings_dimensions: int = 1024

    # Base de conocimiento global en S3
    aws_region: str = "us-east-1"
    docs_bucket: str | None = None
    docs_prefix: str = "docs/"
    sync_interval_seconds: int = 300

    # Trazas
    langsmith_api_key: str | None = None
    langsmith_project: str = "astro-agent"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
