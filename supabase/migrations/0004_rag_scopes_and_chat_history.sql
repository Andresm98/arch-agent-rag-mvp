-- 1) RAG con alcance: conocimiento global (S3 curado) + conocimiento de sesión (aprendido en vivo).
alter table knowledge_documents add column if not exists scope text not null default 'global';
alter table knowledge_documents add column if not exists url text;
create index if not exists knowledge_documents_scope_idx on knowledge_documents(scope);

create or replace function match_knowledge_chunks_scoped(
  query_embedding vector(1024),
  match_count     int  default 6,
  filter_stance   text default null,
  min_year        int  default null,
  session_scope   text default null
)
returns table (
  chunk_id bigint, content text, stance text, title text, year int, source_type text,
  arxiv_id text, url text, origin text, scope text, similarity float
)
language sql stable
as $$
  select c.id, c.content, coalesce(c.stance, d.stance), d.title, d.year, d.source_type,
         d.arxiv_id, d.url, d.origin, d.scope, 1 - (c.embedding <=> query_embedding)
  from knowledge_chunks c
  join knowledge_documents d on d.id = c.document_id
  where (d.scope = 'global' or (session_scope is not null and d.scope = session_scope))
    and (filter_stance is null or coalesce(c.stance, d.stance) = filter_stance)
    and (min_year      is null or d.year >= min_year)
  order by c.embedding <=> query_embedding
  limit match_count;
$$;
revoke execute on function match_knowledge_chunks_scoped from anon, authenticated;
grant execute on function match_knowledge_chunks_scoped(vector, int, text, int, text) to service_role;

-- 2) Historial de chats: título y última actividad por conversación.
alter table conversations add column if not exists title text;
alter table conversations add column if not exists updated_at timestamptz not null default now();
create index if not exists conversations_user_updated_idx on conversations(user_id, updated_at desc);
