"""Autenticación del adaptador HTTP (ADR-0002 §6.1): del request a un `Principal(user_id, channel)`.

Dos adaptadores detrás de un mismo puerto:

- `SupabaseJwtAuth`: la web. Valida el JWT de Supabase Auth (comportamiento de siempre).
- `ServiceChannelAuth`: canales de confianza (*trusted subsystem*). El canal —p. ej. `teams-channel`— ya autenticó al
  usuario con su plataforma (Activity firmada por Bot Service) y llama por la red interna con un token de servicio y
  el usuario declarado en `X-Channel-Principal: <canal>:<tenant>:<id externo>`. El agente lo traduce a un user_id
  interno con `ChannelIdentityRepository`. Caddy elimina `X-Channel-*` en la ruta pública `/api/*`.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import Protocol

from fastapi import HTTPException, Request
from supabase import AsyncClient

from astro_agent.application.ports import ChannelIdentityRepository, ChannelPrincipal

CHANNEL_PRINCIPAL_HEADER = "X-Channel-Principal"
CHANNEL_DISPLAY_NAME_HEADER = "X-Channel-Display-Name"


@dataclass(frozen=True)
class Principal:
    user_id: str
    channel: str  # "web" | "teams" | …


class AuthPort(Protocol):
    def applies(self, request: Request) -> bool: ...
    async def authenticate(self, request: Request) -> Principal: ...


def _bearer(request: Request) -> str:
    return request.headers.get("Authorization", "").removeprefix("Bearer ").strip()


class SupabaseJwtAuth:
    def __init__(self, db: AsyncClient) -> None:
        self._db = db

    def applies(self, request: Request) -> bool:
        return True  # adaptador por defecto

    async def authenticate(self, request: Request) -> Principal:
        token = _bearer(request)
        if not token:
            raise HTTPException(401, "Falta el token")
        try:
            res = await self._db.auth.get_user(token)
        except Exception as exc:
            raise HTTPException(401, "Token inválido") from exc
        if not res or not res.user:
            raise HTTPException(401, "Token inválido")
        return Principal(res.user.id, "web")


class ServiceChannelAuth:
    def __init__(self, service_token: str | None, trusted_channels: set[str], identities: ChannelIdentityRepository):
        self._token = service_token or ""
        self._trusted = trusted_channels
        self._identities = identities

    def applies(self, request: Request) -> bool:
        return CHANNEL_PRINCIPAL_HEADER.lower() in request.headers

    async def authenticate(self, request: Request) -> Principal:
        # Sin token configurado la autenticación de canales está apagada: nunca se acepta un principal declarado.
        if not self._token or not hmac.compare_digest(_bearer(request).encode(), self._token.encode()):
            raise HTTPException(401, "Token de servicio inválido")
        principal = parse_principal(
            request.headers[CHANNEL_PRINCIPAL_HEADER], request.headers.get(CHANNEL_DISPLAY_NAME_HEADER)
        )
        if principal.channel not in self._trusted:
            raise HTTPException(403, "Canal no autorizado")
        user_id = await self._identities.resolve(principal)
        return Principal(user_id, principal.channel)


def parse_principal(raw: str, display_name: str | None = None) -> ChannelPrincipal:
    parts = raw.strip().split(":", 2)
    if len(parts) != 3 or not all(p.strip() for p in parts):
        raise HTTPException(400, f"{CHANNEL_PRINCIPAL_HEADER} debe ser <canal>:<tenant>:<id>")
    channel, tenant_id, external_id = (p.strip() for p in parts)
    return ChannelPrincipal(channel.lower(), tenant_id, external_id, (display_name or "").strip()[:200] or None)


class CompositeAuth:
    """Elige el primer adaptador que aplica al request (canal de confianza → JWT web)."""

    def __init__(self, *adapters: AuthPort) -> None:
        self._adapters = adapters

    async def authenticate(self, request: Request) -> Principal:
        for adapter in self._adapters:
            if adapter.applies(request):
                return await adapter.authenticate(request)
        raise HTTPException(401, "No autenticado")
