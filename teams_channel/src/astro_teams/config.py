"""Configuración del canal: solo variables de entorno (guardarraíl G3, ADR-0002 §11).

Las credenciales del bot (`CONNECTIONS__SERVICE_CONNECTION__SETTINGS__*`) no se leen aquí: las lee el Agents SDK
directamente de `os.environ` (ADR-0002 §12.3).
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    agent_url: str = "http://api:8000"
    agent_service_token: str = ""
    # Vacío → mapa de conversaciones en memoria (local / Agents Playground / tests).
    teams_database_url: str = ""
    # URL pública de la app web (comando `grafo` y botón de la ayuda). Opcional.
    web_url: str = ""
    # En canales y chats grupales solo se responde si mencionan al bot (ADR-0002 T17).
    require_mention_in_groups: bool = True
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
