-- ADR-0002 §6.2 · Identidades de canales de confianza (Teams, …) → usuario interno.
-- La primera vez que alguien escribe desde un canal, el agente crea un usuario sombra en auth.users (sin contraseña)
-- y lo vincula aquí. Así memoria y conversaciones (FK a auth.users) funcionan sin cambios.
-- Propiedad del servicio `api` (agent/). Solo backend: RLS activo y sin políticas → invisible para el front.

create table if not exists channel_identities (
  channel      text not null,                 -- 'teams'
  tenant_id    text not null,                 -- tenantId de Entra ID
  external_id  text not null,                 -- aadObjectId del usuario en Teams
  user_id      uuid not null references auth.users(id) on delete cascade,
  display_name text,
  created_at   timestamptz not null default now(),
  primary key (channel, tenant_id, external_id)
);
create index if not exists channel_identities_user_idx on channel_identities(user_id);

alter table channel_identities enable row level security;

grant select, insert, update, delete on channel_identities to service_role;
