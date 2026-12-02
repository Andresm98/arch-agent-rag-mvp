-- MVP Agentic RAG: esquema inicial. Ejecutar en Supabase > SQL Editor (o `supabase db push`).
create extension if not exists vector;

-- ===================== Conocimiento (global) =====================
create table if not exists knowledge_documents (
  id           uuid primary key default gen_random_uuid(),
  source_key   text unique not null,
  content_hash text not null,
  title        text,
  year         int,
  source_type  text check (source_type in ('review','paper','preprint','divulgacion','nota')),
  topic        text,
  stance       text,
  arxiv_id     text,
  doi          text,
  origin       text not null default 's3',
  created_at   timestamptz not null default now()
);

create table if not exists knowledge_chunks (
  id          bigserial primary key,
  document_id uuid not null references knowledge_documents(id) on delete cascade,
  chunk_index int not null,
  content     text not null,
  stance      text,
  embedding   vector(1024) not null
);
create index if not exists knowledge_chunks_embedding_idx
  on knowledge_chunks using hnsw (embedding vector_cosine_ops);

-- ===================== Usuario (privado) =====================
create table if not exists user_profiles (
  user_id    uuid primary key references auth.users(id) on delete cascade,
  profile    jsonb not null default '{}',
  updated_at timestamptz not null default now()
);

create table if not exists user_memories (
  id         bigserial primary key,
  user_id    uuid not null references auth.users(id) on delete cascade,
  content    text not null,
  embedding  vector(1024) not null,
  created_at timestamptz not null default now()
);
create index if not exists user_memories_user_idx on user_memories(user_id);

create table if not exists conversations (
  id         uuid primary key,
  user_id    uuid not null references auth.users(id) on delete cascade,
  created_at timestamptz not null default now()
);

create table if not exists messages (
  id              bigserial primary key,
  conversation_id uuid not null references conversations(id) on delete cascade,
  role            text not null check (role in ('user','assistant')),
  content         jsonb not null,
  created_at      timestamptz not null default now()
);
create index if not exists messages_conversation_idx on messages(conversation_id, id);

-- RLS activo: el backend usa service role (bypass) y filtra por user_id del JWT.
-- Las políticas permiten además lectura directa desde el front si se necesitara.
alter table knowledge_documents enable row level security;
alter table knowledge_chunks    enable row level security;
alter table user_profiles       enable row level security;
alter table user_memories       enable row level security;
alter table conversations       enable row level security;
alter table messages            enable row level security;

create policy "own profile"  on user_profiles  for select using (user_id = auth.uid());
create policy "own memories" on user_memories  for select using (user_id = auth.uid());
create policy "own convs"    on conversations  for select using (user_id = auth.uid());
create policy "own messages" on messages       for select using (
  conversation_id in (select id from conversations where user_id = auth.uid())
);

-- ===================== Búsqueda vectorial (RPC) =====================
create or replace function match_knowledge_chunks(
  query_embedding vector(1024),
  match_count     int  default 6,
  filter_topic    text default null,
  filter_stance   text default null,
  min_year        int  default null
)
returns table (
  chunk_id bigint, content text, stance text, title text, year int,
  source_type text, arxiv_id text, similarity float
)
language sql stable
as $$
  select c.id, c.content, coalesce(c.stance, d.stance), d.title, d.year,
         d.source_type, d.arxiv_id, 1 - (c.embedding <=> query_embedding)
  from knowledge_chunks c
  join knowledge_documents d on d.id = c.document_id
  where (filter_topic  is null or d.topic = filter_topic)
    and (filter_stance is null or coalesce(c.stance, d.stance) = filter_stance)
    and (min_year      is null or d.year >= min_year)
  order by c.embedding <=> query_embedding
  limit match_count;
$$;

create or replace function match_user_memories(
  p_user_id       uuid,
  query_embedding vector(1024),
  match_count     int default 3
)
returns table (content text, similarity float)
language sql stable
as $$
  select m.content, 1 - (m.embedding <=> query_embedding)
  from user_memories m
  where m.user_id = p_user_id
  order by m.embedding <=> query_embedding
  limit match_count;
$$;

-- Las funciones solo se invocan desde el backend (service role).
revoke execute on function match_knowledge_chunks from anon, authenticated;
revoke execute on function match_user_memories   from anon, authenticated;
