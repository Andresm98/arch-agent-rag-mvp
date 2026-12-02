-- Las versiones recientes de Supabase no otorgan privilegios automáticos sobre tablas nuevas.
-- El backend (agent) usa service_role; el front solo lee lo propio vía RLS (authenticated).
grant usage on schema public to service_role, authenticated;

grant select, insert, update, delete on all tables in schema public to service_role;
grant usage, select on all sequences in schema public to service_role;
grant execute on function match_knowledge_chunks(vector, int, text, text, int) to service_role;
grant execute on function match_user_memories(uuid, vector, int) to service_role;

grant select on user_profiles, user_memories, conversations, messages to authenticated;
