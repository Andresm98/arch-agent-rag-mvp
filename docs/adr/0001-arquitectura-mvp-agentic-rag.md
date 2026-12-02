# ADR-0001: Arquitectura del MVP Agentic RAG para controversias de astrofísica

| Campo | Valor |
|---|---|
| **Estado** | Aceptado · revisión 3 (refleja la implementación actual) |
| **Fecha** | 2026-12-02 |
| **Alcance** | MVP |
| **Decisiones reemplazadas** | Ver §9 (historial) |

---

## 1. Contexto

Construimos un **agente conversacional que analiza controversias de astrofísica** (caso inicial: la *tensión de Hubble*) con una arquitectura **Agentic RAG**:

- Un **agente** que planifica, usa herramientas, verifica si la evidencia alcanza y reintenta si falta.
- Un **RAG** sobre una base de conocimiento curada en **Amazon S3**, que además **aprende en vivo** durante cada conversación.
- **Fuentes externas** (OpenAlex, NASA ADS) expuestas por **MCP**.
- **Memoria del usuario** que adapta el estilo de las respuestas (jerga, tono, nivel).
- Todo el ciclo debe ser **observable en vivo** (front) y **trazable** (LangSmith).

### Restricciones

1. Infraestructura en **AWS**; se aceptan servicios gestionados externos (Supabase, OpenAI, LangSmith).
2. **CI/CD en GitHub Actions**; secretos en **GitHub Secrets**.
3. Base de conocimiento en un **bucket S3**.
4. Despliegue con **Docker sobre una EC2 efímera** (se reemplaza en cada deploy).
5. Front en **Vue moderno + Tailwind**.
6. Código con **Clean Architecture + Hexagonal**; **cada servicio con una sola responsabilidad**.
7. **El mismo `docker-compose.yml`** en local y en AWS.

---

## 2. Vista general

```mermaid
flowchart LR
    U((Usuario)) -- HTTPS --> WEB

    subgraph EC2["EC2 efímera · docker compose (mismo archivo que en local)"]
        WEB["web<br/>Caddy + Nuxt estático"] -- /api --> API
        API["api · agent/<br/>grafo LangGraph"] -- HTTP --> RAG["rag-api · rag_service/<br/>R · A · G · ingesta en vivo"]
        API -- MCP --> MCP["mcp-server · mcp_server/<br/>OpenAlex · NASA ADS"]
        WRK["rag-ingest-worker · rag_service/<br/>S3 → pgvector"]
    end

    API --> SB[("Supabase<br/>memoria · conversaciones · auth")]
    RAG --> SB2[("Supabase pgvector<br/>knowledge_*")]
    WRK --> SB2
    WRK -- sync ETag --> S3D[("S3 docs/")]
    API -- archivo episódico --> S3I[("S3 interactions/")]
    API --> OAI["OpenAI<br/>planner · checks · memoria"]
    RAG --> OAI2["OpenAI<br/>generación · embeddings"]
    API & RAG -. trazas .-> LS["LangSmith"]
```

### 2.1 Responsabilidades por servicio

| Servicio | Carpeta | Responsabilidad | Datos que posee |
|---|---|---|---|
| `web` | `frontend/` | SPA (chat, historial, *Arquitectura en vivo*) + Caddy (TLS y proxy `/api`) | — |
| `api` | `agent/` | **Orquestar**: memoria, planner, herramientas, Result Check, archivo episódico | `user_profiles`, `user_memories`, `conversations`, `messages`, S3 `interactions/` |
| `rag-api` | `rag_service/` | **Conocimiento**: Retrieval, Augmentation, Generation, ingesta en vivo | `knowledge_documents`, `knowledge_chunks` |
| `rag-ingest-worker` | `rag_service/` | Indexado offline S3 `docs/` → pgvector | (mismas tablas) |
| `mcp-server` | `mcp_server/` | Fuentes externas por MCP | — |

---

## 3. Decisiones

| # | Decisión | Elección | Alternativas descartadas | Motivo |
|---|---|---|---|---|
| D1 | Patrón de IA | **Agentic RAG**: planner → herramientas → Result Check → *refine & retry* → RAG | RAG clásico | Una controversia exige buscar posturas faltantes y reintentar |
| D2 | Estilo de código | **Clean + Hexagonal** en cada servicio Python | Capas acopladas a frameworks | Casos de uso que solo dependen de puertos; adaptadores intercambiables y testeables con fakes |
| D3 | Separación en servicios | **4 servicios**: agente, RAG, MCP, web | Monolito; RAG dentro del agente | Responsabilidad única: el agente orquesta, el RAG conoce, el MCP consulta fuentes externas |
| D4 | Base de datos | **Supabase** (Postgres + pgvector + Auth) detrás de adaptadores | RDS; Postgres en la EC2 | Persiste fuera de la EC2 efímera; vectores y auth en un solo servicio gestionado |
| D5 | Autenticación | **Supabase Auth** (JWT validado en la API) | Cognito | Viene con Supabase; necesaria para memoria por usuario y para proteger el gasto en LLM |
| D6 | LLM | **OpenAI**: `gpt-5.4-mini` (planner, generación, metadatos) + `gpt-5.4-nano` (Result Check, extracción de memoria), vía un adaptador *OpenAI-compatible* | NVIDIA build.nvidia.com; Claude en Bedrock | Medidos en ~1.5–1.9 s por paso de planificación con tool calling y JSON fiables. NVIDIA y Bedrock quedan como adaptadores alternativos (`LLM_PROVIDER`) |
| D7 | Embeddings | **OpenAI `text-embedding-3-small`** a 1024 dimensiones | NVIDIA; Titan | Barato y multilingüe; cambiar de modelo exige reindexar |
| D8 | Orquestación del agente | **LangGraph `StateGraph`** (§4). Los nodos solo llaman puertos; el stream `custom` emite los eventos del front | Bucle imperativo propio | Grafo explícito, visualizable (LangSmith y `/api/agent/graph`) y extensible (checkpoints, human-in-the-loop) |
| D9 | Servicio RAG | **`rag_service/`**: `/retrieve`, `/augment`, `/generate` (SSE, valida citas), `/ingest/live`, `/stats`. El agente lo consume por `RagPort` (HTTP) | RAG embebido en el agente | El RAG se despliega, escala y prueba por separado; cualquier otro cliente puede usarlo |
| D10 | Base de conocimiento | **S3 `docs/` como única fuente**; `rag-ingest-worker` **sincroniza por ETag** (nuevo/modificado → indexa, borrado → elimina). Bucket existente, fuera de Terraform | S3 → SQS → worker; Lambda | Sin colas ni eventos; idempotente; destruir la infraestructura nunca borra documentos |
| D11 | Muestras en el repo | `files_ingest/` + workflow **`ingest_rag.yml`** (invocado por el CD) que sube **solo lo que falta** | Subida manual | Corpus de ejemplo reproducible; nunca sobrescribe |
| D12 | RAG en vivo | Al cerrar cada turno, el RAG indexa las fuentes externas descubiertas y el turno con `scope = session:<conversación>`; `/retrieve` busca en global + sesión | Indexar conversaciones en la base global | El conocimiento crece durante la conversación sin contaminar la base curada; los turnos son contexto, nunca citables |
| D13 | Memoria del agente | En capas (§5): de trabajo y semántica en **Supabase**; episódica en **S3 `interactions/`** | Todo en S3; todo en Supabase | Supabase para lo que se lee en cada turno (consultas, RLS, vectores); S3 como archivo barato y durable |
| D14 | Personalización | El agente extrae estilo con `gpt-5.4-nano` y **solo guarda como jerga lo que el usuario escribió literalmente** | Confiar en el modelo | Evita "aprender" términos técnicos como si fueran modismos |
| D15 | Result Check | Ve título, metadatos **y contenido** de la evidencia; máximo **1 refine & retry** por turno; si no alcanza, se responde declarando la limitación | Reintentar hasta agotar iteraciones | Latencia acotada sin perder honestidad |
| D16 | Fuentes externas (MCP) | Servidor MCP propio: **OpenAlex** (incluye arXiv, sin clave) y **NASA ADS** (con token, ≤ 6 términos, timeout 6 s). Sin token → estado `not_configured` | API de arXiv (bloqueada en algunas redes) | Fuentes accesibles; los fallos de fuentes nunca rompen el turno |
| D17 | Front | **Nuxt 4 + Nuxt UI (Tailwind)**, estático dentro de la imagen `web` (Caddy) | S3 + CloudFront | Un solo origen (sin CORS) y el mismo artefacto en local y AWS |
| D18 | Observabilidad en la app | Pestaña **Arquitectura en vivo**: diagrama de servicios y del ciclo RAG, y el **grafo LangGraph real** resaltando el nodo activo | Solo logs | El ciclo de vida es visible y verificable en cada pregunta |
| D19 | Trazas | **LangSmith**: nodos LangGraph + `wrap_openai` + spans por fase; **traza distribuida** agente → RAG (`langsmith-trace`/`baggage`). Opcional | OpenTelemetry; Langfuse | Una pregunta = un árbol que cruza servicios, con tokens y latencias; cero infraestructura propia |
| D20 | Cómputo | **Una sola EC2 efímera** (`t3.medium`) que **clona el repo en el commit del deploy y construye las imágenes** con el mismo `docker-compose.yml` que en local; se reemplaza en cada deploy. **Sin registro de imágenes** | ECR + imágenes construidas en CI; ECS Fargate | Menos piezas (sin ECR); paridad total local ↔ AWS. Costo: el deploy tarda ~10–15 min (build en la EC2) |
| D21 | Entrada HTTP | **Caddy** con HTTPS automático, Elastic IP y dominio `<ip>.sslip.io` sin dominio propio | ALB + ACM | Sin costo extra; mismo punto de entrada en ambos ambientes |
| D22 | IaC y credenciales | **Terraform** (`bootstrap` una vez + `main` por deploy). **GitHub OIDC → rol IAM**; GitHub Secrets → **SSM** (lo hace el CD) → `.env` en la EC2 | Access keys; secretos en imágenes | Sin credenciales de larga duración ni secretos en imágenes |

---

## 4. El agente como grafo LangGraph

Generado por LangGraph (`CompiledStateGraph.get_graph().draw_mermaid()`):

```mermaid
graph TD
    __start__([__start__]) --> start
    start --> memory_load --> planner
    planner -. tools .-> tools
    planner -. check .-> result_check
    planner -. stop .-> __end__([__end__])
    tools -. retry .-> planner
    tools -. answer .-> rag_augment
    result_check -. retry .-> planner
    result_check -. answer .-> rag_augment
    rag_augment --> rag_generate --> rag_live_ingest --> memory_write --> memory_archive --> __end__
```

| Nodo | Qué hace | Puerto |
|---|---|---|
| `start` | Conversación multiturno: historial y número de turno | `ConversationRepository` |
| `memory_load` | Perfil de estilo + recuerdos relevantes | `UserMemoryRepository`, `EmbeddingsPort` |
| `planner` | El LLM decide herramientas en rondas paralelas | `LLMPort` |
| `tools` | `search_kb` (RAG), `search_openalex`/`search_ads` (MCP), `recall_user`; caché por turno | `RagPort`, `ScientificSearchPort` |
| `result_check` | ¿Alcanza? Si no y queda presupuesto → *refine & retry* | `LLMPort` |
| `rag_augment` | El RAG arma el prompt (reglas + estilo + historial + evidencia + pregunta) | `RagPort` |
| `rag_generate` | El RAG genera en streaming y valida citas | `RagPort` |
| `rag_live_ingest` | El RAG indexa lo descubierto con alcance de sesión | `RagPort` |
| `memory_write` | Aprende el estilo del usuario | `UserMemoryRepository` |
| `memory_archive` | Archiva el turno completo en S3 | `InteractionArchivePort` |

**LangGraph Studio (solo desarrollo).** El grafo compilado se expone tal cual a `langgraph dev` mediante un factory
(`entrypoints/studio.py`, registrado en `agent/langgraph.json`) que construye el contenedor de dependencias real una
vez y entrega `graph_for_run()` (el grafo con su runtime por ejecución). La entrada mínima es `TurnInput`
(`question`; `user_id` y `conversation_id` opcionales, con `STUDIO_USER_ID` como usuario por defecto). Corre como el
servicio `studio` de docker-compose (target `studio` del Dockerfile, perfil `studio`); no forma parte del despliegue.

---

## 5. Memoria del agente (evaluación)

| Capa | Uso | Requisitos | Ubicación |
|---|---|---|---|
| De trabajo | Contexto multiturno e historial de chats | Lectura rápida por usuario/conversación | Supabase `conversations`, `messages` |
| Semántica | Personalizar cada respuesta | Búsqueda vectorial, RLS, baja latencia | Supabase `user_profiles`, `user_memories` |
| Episódica | Auditoría, replay, datasets de evaluación | Barata, durable, inmutable, fuera del camino crítico | S3 `interactions/<usuario>/<conversación>.json` (`astro-agent/interaction@1`) |

S3 **no** es apto como memoria principal: no permite consultas ni búsqueda vectorial, añade latencia y no gestiona bien escrituras concurrentes. Como archivo episódico es la opción correcta.

---

## 6. Datos (Supabase, `supabase/migrations/`)

| Migración | Contenido |
|---|---|
| `0001_init` | Tablas, pgvector (1024 d, HNSW), RLS, RPC de búsqueda |
| `0002_service_role_grants` | Privilegios de `service_role` (versiones recientes de Supabase no los otorgan solos) |
| `0003_source_version` | ETag de S3 por documento (sincronización) |
| `0004_rag_scopes_and_chat_history` | `scope` global/sesión, `match_knowledge_chunks_scoped`, título y `updated_at` de conversaciones |
| `0005_source_type_conversation` | Tipo `conversacion` para la ingesta en vivo |
| `0006_backfill_conversation_titles` | Títulos para conversaciones antiguas |

---

## 7. CI/CD

| Workflow | Disparador | Qué hace |
|---|---|---|
| `ci.yml` | push a `develop` y PRs hacia `develop`/`main`/`master` | Por servicio (`agent`, `rag_service`, `mcp_server`): ruff, pytest, build de imagen. Front: typecheck + build de imagen. Validación del compose y de Terraform |
| `cd.yml` | push a `main`/`master`; manual `deploy`/`destroy` | Tests → `ingest_rag.yml` en paralelo → GitHub Secrets a SSM → `terraform apply` (EC2 nueva que clona el commit y construye) → health check. `destroy` da de baja la EC2 |
| `ingest_rag.yml` | llamado por el CD o manual | Sube a S3 los archivos de `files_ingest/` que falten |

---

## 8. Consecuencias

**Positivas**
- Servicios con una sola responsabilidad, probados por separado (30 tests) y desplegados como imágenes independientes.
- Ciclo de vida completo visible en vivo y trazable de punta a punta en LangSmith.
- El estado vive fuera de la EC2: destruirla no pierde nada.
- Paridad local ↔ AWS con un único `docker-compose.yml`.

**Negativas aceptadas (MVP)**
- Latencia de 25–45 s por turno con fuentes externas: NASA ADS varía de < 1 s a > 10 s según la consulta.
- Downtime de 2–4 min por deploy (EC2 nueva) y sin autoescalado.
- Dependencia de servicios gestionados externos (Supabase, OpenAI, LangSmith).
- El rol de GitHub tiene `AdministratorAccess` (endurecer antes de producción).

---

## 9. Historial de decisiones reemplazadas

| Antes | Ahora | Motivo |
|---|---|---|
| Claude en Bedrock | OpenAI (adaptador OpenAI-compatible) | Decisión del proyecto; Bedrock queda como adaptador alternativo |
| NVIDIA build.nvidia.com | OpenAI | Latencia alta y errores 529 de saturación en endpoints gratuitos |
| RAG dentro del agente | `rag_service/` independiente | Desacoplar responsabilidades |
| S3 → SQS → worker | Sincronización por ETag | Más liviano |
| Front en S3 + CloudFront | Imagen `web` (Caddy) | Mismo compose en local y AWS |
| API de arXiv | OpenAlex (incluye arXiv) | arXiv bloqueaba la red de desarrollo |
| Bucle imperativo del agente | Grafo LangGraph | Visualización y extensibilidad |
| Imágenes en ECR construidas por el CI | La EC2 construye desde el repo | Una sola EC2, sin registro de imágenes |

## 10. Evolución prevista

1. EC2 + compose → ECS Fargate (mismas imágenes).
2. Checkpointer de LangGraph (Postgres) para reanudar turnos y *human-in-the-loop*.
3. Evals automáticas en CI a partir de `interactions/` (datasets de LangSmith).
4. Promoción curada de conocimiento de sesión a la base global.
5. GraphRAG para relaciones entre papers.
