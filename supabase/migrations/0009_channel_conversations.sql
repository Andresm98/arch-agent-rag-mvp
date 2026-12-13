-- ADR-0002 §6.3 · Mapa de conversaciones del canal Teams.
-- Un chat de Teams no termina nunca; el agente trabaja por conversaciones. Esta tabla guarda la conversación activa
-- del agente por chat/hilo de Teams (/nuevo la rota) y el ConversationReference para mensajes proactivos.
-- Propiedad del servicio `teams-channel` (teams_channel/), que entra con un rol de privilegios mínimos.

create table if not exists channel_conversations (
  channel                  text not null,     -- 'teams'
  external_conversation_id text not null,     -- conversation.id de Teams (incluye el hilo en canales)
  conversation_id          uuid not null,     -- conversación activa del agente
  conversation_ref         jsonb,             -- ConversationReference (mensajes proactivos)
  last_run_id              text,              -- run_id del último turno (feedback 👍/👎)
  updated_at               timestamptz not null default now(),
  primary key (channel, external_conversation_id)
);

alter table channel_conversations enable row level security;
grant select, insert, update, delete on channel_conversations to service_role;

-- Rol de privilegios mínimos para teams-channel: solo esta tabla, nada más del esquema.
-- Se crea sin login: la contraseña NUNCA va en el repo. Activarlo una vez por ambiente (SQL editor de Supabase):
--   alter role teams_channel with login password '<secreto>';
-- y usar esa credencial en TEAMS_DATABASE_URL (vía GitHub Secrets → SSM, como el resto).
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'teams_channel') then
    create role teams_channel nologin;
  end if;
end
$$;

grant usage on schema public to teams_channel;
grant select, insert, update, delete on channel_conversations to teams_channel;

drop policy if exists "teams channel adapter" on channel_conversations;
create policy "teams channel adapter" on channel_conversations
  for all to teams_channel using (channel = 'teams') with check (channel = 'teams');
