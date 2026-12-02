-- Informe del turno junto a cada respuesta: eventos del ciclo (proceso, RAG, MCP, memoria) sin tokens.
-- Permite ver "cómo llegó a esta respuesta" también al reabrir conversaciones del historial.
alter table messages add column if not exists report jsonb;
