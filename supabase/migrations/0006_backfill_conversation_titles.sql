-- Conversaciones creadas antes de existir `title`: se titulan con su primera pregunta.
update conversations c
set title = left(m.content ->> 'text', 80)
from (
  select distinct on (conversation_id) conversation_id, content
  from messages
  where role = 'user'
  order by conversation_id, id
) m
where m.conversation_id = c.id and c.title is null;
