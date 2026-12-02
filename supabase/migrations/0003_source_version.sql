-- Sincronización liviana con S3: se guarda el ETag para detectar cambios sin descargar.
alter table knowledge_documents add column if not exists source_version text;
create index if not exists knowledge_documents_origin_idx on knowledge_documents(origin);
