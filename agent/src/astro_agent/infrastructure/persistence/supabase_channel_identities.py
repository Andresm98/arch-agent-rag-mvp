"""Adaptador ChannelIdentityRepository sobre Supabase (ADR-0002 §6.2).

La primera vez que un usuario de un canal (p. ej. Teams) habla con el agente, se crea un **usuario sombra** en
`auth.users` (sin contraseña: no puede iniciar sesión en la web) y el vínculo en `channel_identities`.
Así se respetan las FK `references auth.users(id)` de memoria y conversaciones sin migrar datos.
"""

from __future__ import annotations

import logging

from supabase import AsyncClient

from astro_agent.application.ports import ChannelPrincipal

log = logging.getLogger(__name__)


class SupabaseChannelIdentityRepository:
    def __init__(self, client: AsyncClient, email_domain: str) -> None:
        self._db = client
        self._email_domain = email_domain
        self._cache: dict[tuple[str, str, str], str] = {}  # la identidad de un canal no cambia: caché de proceso

    async def resolve(self, principal: ChannelPrincipal) -> str:
        key = (principal.channel, principal.tenant_id, principal.external_id)
        if key in self._cache:
            return self._cache[key]
        user_id = await self._find(principal) or await self._create(principal)
        self._cache[key] = user_id
        return user_id

    async def _find(self, p: ChannelPrincipal) -> str | None:
        res = (
            await self._db.table("channel_identities")
            .select("user_id")
            .eq("channel", p.channel)
            .eq("tenant_id", p.tenant_id)
            .eq("external_id", p.external_id)
            .execute()
        )
        return res.data[0]["user_id"] if res.data else None

    async def _create(self, p: ChannelPrincipal) -> str:
        try:
            created = await self._db.auth.admin.create_user(
                {
                    # Correo sintético y determinista: nunca recibe correos, solo identifica al usuario sombra.
                    "email": f"{p.channel}-{p.external_id}@{self._email_domain}".lower(),
                    "email_confirm": True,
                    "app_metadata": {"provider": p.channel, "tenant_id": p.tenant_id, "shadow": True},
                    "user_metadata": {"display_name": p.display_name or ""},
                }
            )
            user_id = created.user.id
        except Exception:
            # Carrera: otra petición del mismo usuario lo creó primero → el vínculo ya debería existir.
            existing = await self._find(p)
            if existing:
                return existing
            raise
        await (
            self._db.table("channel_identities")
            .upsert(
                {
                    "channel": p.channel,
                    "tenant_id": p.tenant_id,
                    "external_id": p.external_id,
                    "user_id": user_id,
                    "display_name": p.display_name,
                },
                on_conflict="channel,tenant_id,external_id",
                ignore_duplicates=True,
            )
            .execute()
        )
        log.info("usuario sombra creado para el canal %s", p.channel)
        return await self._find(p) or user_id
