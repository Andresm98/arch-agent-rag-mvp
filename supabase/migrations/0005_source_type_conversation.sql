-- La ingesta en vivo indexa turnos de conversación como contexto de sesión (source_type = conversacion).
alter table knowledge_documents drop constraint if exists knowledge_documents_source_type_check;
alter table knowledge_documents add constraint knowledge_documents_source_type_check
  check (source_type in ('review', 'paper', 'preprint', 'divulgacion', 'nota', 'conversacion'));
