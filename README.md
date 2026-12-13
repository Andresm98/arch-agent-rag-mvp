# Astro Agent · Agentic RAG para controversias de astrofísica

Un agente conversacional que analiza temas científicos en disputa (caso inicial: la **tensión de Hubble**).
Ante cada pregunta **planifica**, busca evidencia de **todas las posturas** en una base de conocimiento propia y en
fuentes externas, **verifica si alcanza**, reintenta si falta y responde **citando fuentes**. Recuerda la
conversación, **aprende tu estilo** y **aprende del dominio en vivo** mientras conversas.

Todo el ciclo se ve en tiempo real en la app y queda trazado en LangSmith.

> Decisiones de arquitectura y su porqué: [docs/adr/0001-arquitectura-mvp-agentic-rag.md](docs/adr/0001-arquitectura-mvp-agentic-rag.md)
>
> **Canal Microsoft Teams** (agnóstico del proveedor cloud): [docs/adr/0002-integracion-microsoft-teams.md](docs/adr/0002-integracion-microsoft-teams.md)
> · activación: [docs/teams-dia-d.md](docs/teams-dia-d.md) · bitácora paso a paso: [docs/teams-integracion-paso-a-paso.md](docs/teams-integracion-paso-a-paso.md)

---

## Índice

1. [Qué hace](#1-qué-hace)
2. [Arquitectura](#2-arquitectura)
3. [Cómo funciona un turno](#3-cómo-funciona-un-turno)
4. [Puesta en marcha local](#4-puesta-en-marcha-local)
5. [Uso](#5-uso)
6. [Observabilidad](#6-observabilidad)
7. [Configuración](#7-configuración)
8. [Pruebas y calidad](#8-pruebas-y-calidad)
9. [CI/CD y despliegue en AWS](#9-cicd-y-despliegue-en-aws)
10. [Estructura del repositorio](#10-estructura-del-repositorio)
11. [Estado actual y limitaciones](#11-estado-actual-y-limitaciones)
12. [Canal Microsoft Teams (híbrido AWS + Azure)](#12-canal-microsoft-teams-híbrido-aws--azure)

---

## 1. Qué hace

- **Responde con evidencia de cada postura.** Para la tensión de Hubble distingue universo temprano (Planck, H₀ ≈ 67),
  escalera local con Cefeidas (SH0ES, H₀ ≈ 73) y escalera local con TRGB/JAGB (CCHP, H₀ ≈ 70), y separa consenso de
  preguntas abiertas.
- **Cita solo lo que existe.** Las referencias se validan contra la evidencia recuperada; las inventadas se descartan.
- **Conversación multiturno con historial.** Puedes retomar cualquier chat y hacer preguntas de seguimiento
  ("¿y de esos papers, cuál tiene más citas?").
- **Aprende tu estilo.** Nivel, tono, preferencias de formato y tus modismos (solo los que escribes literalmente).
- **Aprende del dominio en vivo.** Lo que descubre en una conversación (papers de OpenAlex/NASA ADS) queda disponible
  para los siguientes turnos de esa conversación, sin contaminar la base curada.
- **Se ve por dentro.** La pestaña *Arquitectura en vivo* muestra cada fase y el grafo LangGraph del agente mientras responde.

---

## 2. Arquitectura

Cuatro servicios, cada uno con una sola responsabilidad, Clean Architecture + Hexagonal, imagen Docker propia:

```mermaid
flowchart LR
    U((Usuario)) --> WEB["web · frontend/<br/>Nuxt + Caddy"]
    WEB -- /api --> AG["api · agent/<br/>grafo LangGraph<br/>memoria · planner · result check"]
    AG -- HTTP --> RAG["rag-api · rag_service/<br/>Retrieval · Augmentation · Generation<br/>ingesta en vivo"]
    AG -- MCP --> MCP["mcp-server · mcp_server/<br/>OpenAlex · NASA ADS"]
    W["rag-ingest-worker · rag_service/"] -- sync ETag --> S3D[("S3 docs/")]
    W --> KB[("pgvector<br/>knowledge_*")]
    RAG --> KB
    AG --> MEM[("Supabase<br/>perfil · recuerdos · chats")]
    AG --> S3I[("S3 interactions/")]
    AG & RAG -.-> LS[LangSmith]
```

| Servicio | Carpeta | Responsabilidad |
|---|---|---|
| `web` | [`frontend/`](frontend/) | Nuxt 4 + Nuxt UI (Tailwind), servido por **Caddy**, que además hace proxy de `/api` (un solo origen) |
| `api` | [`agent/`](agent/) | **El agente**: orquesta el turno como un **grafo LangGraph** (memoria, planner, herramientas, Result Check) |
| `rag-api` | [`rag_service/`](rag_service/) | **El RAG**: dueño del conocimiento. `/retrieve` · `/augment` · `/generate` (SSE) · `/ingest/live` · `/stats` |
| `rag-ingest-worker` | [`rag_service/`](rag_service/) | Indexado offline: S3 `docs/` → texto → metadatos → chunks → embeddings → pgvector |
| `mcp-server` | [`mcp_server/`](mcp_server/) | Fuentes externas por **MCP**: OpenAlex (incluye arXiv) y NASA ADS |
| `teams-channel` | [`teams_channel/`](teams_channel/) | **Canal Microsoft Teams** (Microsoft 365 Agents SDK): traduce los eventos del agente a streaming, citas y tarjetas de Teams. Caddy enruta `/teams/*` ([ADR-0002](docs/adr/0002-integracion-microsoft-teams.md)) |

**El agente y el RAG se complementan pero no se mezclan:** el agente decide *qué* buscar y *cuándo* alcanza; el RAG
recupera, arma el prompt y genera. Se hablan por HTTP en la red interna, igual que el agente con el servidor MCP.

### Stack

| Capa | Tecnología |
|---|---|
| Orquestación del agente | LangGraph 1.2 (`StateGraph`) |
| LLM | OpenAI `gpt-5.4-mini` (planner, generación) y `gpt-5.4-nano` (Result Check, memoria). NVIDIA y Bedrock como alternativas |
| Embeddings | OpenAI `text-embedding-3-small` (1024 d) |
| Datos | Supabase: Postgres + pgvector + Auth |
| Archivos | Amazon S3 (`docs/` base de conocimiento, `interactions/` memoria episódica) |
| Herramientas externas | MCP (SDK Python 2.x) |
| Backend | Python 3.12, FastAPI, Pydantic |
| Front | Nuxt 4, Nuxt UI, Tailwind 4, Mermaid |
| Trazas | LangSmith |
| Infra | Docker Compose, Terraform, **una EC2** (construye las imágenes), SSM, GitHub Actions (OIDC) |

---

## 3. Cómo funciona un turno

El turno es un **grafo LangGraph** (lo genera LangGraph y se ve en la app y en `GET /api/agent/graph`):

```mermaid
graph TD
    S([inicio]) --> start --> memory_load --> planner
    planner -. tools .-> tools
    planner -. check .-> result_check
    tools -. retry .-> planner
    result_check -. "retry (refine & retry)" .-> planner
    tools -. answer .-> rag_augment
    result_check -. answer .-> rag_augment
    rag_augment --> rag_generate --> rag_live_ingest --> memory_write --> memory_archive --> E([fin])
```

| # | Nodo | Servicio | Qué pasa |
|---|---|---|---|
| 1 | `start` | agente | Registra la pregunta y carga el historial de la conversación |
| 2 | `memory_load` | agente | Lee tu perfil de estilo y recuerdos relevantes (Supabase) |
| 3 | `planner` | agente | El LLM elige herramientas, en rondas paralelas |
| 4 | `tools` | agente → RAG / MCP | `search_kb` → **R · Retrieval** del RAG (base global + sesión) · `search_openalex` / `search_ads` → MCP · `recall_user` → memoria |
| 5 | `result_check` | agente | ¿La evidencia responde la pregunta y cubre las posturas? Si no: **refine & retry** (máx. 1) |
| 6 | `rag_augment` | RAG | **A · Augmentation**: reglas de síntesis + tu estilo + historial + evidencia + pregunta |
| 7 | `rag_generate` | RAG | **G · Generation** en streaming y validación de citas |
| 8 | `rag_live_ingest` | RAG | Indexa lo descubierto y el propio turno con alcance `session:<conversación>` |
| 9 | `memory_write` | agente | Aprende tu estilo (solo guarda como jerga lo que escribiste) |
| 10 | `memory_archive` | agente | Archiva el turno completo en `s3://…/interactions/<usuario>/<conversación>.json` |

### Memoria del agente (en capas)

| Capa | Dónde | Para qué |
|---|---|---|
| De trabajo | Supabase `conversations`, `messages` | Historial y contexto multiturno |
| Semántica | Supabase `user_profiles`, `user_memories` (vectores) | Personalizar cada respuesta |
| Episódica | S3 `interactions/` (JSON por conversación) | Auditoría, replay, datasets de evaluación |

### Base de conocimiento

- **Global**: los documentos de `s3://<DOCS_BUCKET>/docs/` (PDF, DOCX, TXT, MD, HTML). El `rag-ingest-worker`
  sincroniza por **ETag** cada `SYNC_INTERVAL_SECONDS`: indexa lo nuevo o modificado y elimina lo borrado. Al indexar,
  un LLM etiqueta cada documento con tema, **postura**, año y tipo.
- **Muestras**: [`files_ingest/`](files_ingest/) trae 4 documentos (panorama, Planck, SH0ES, CCHP) que el CD sube al bucket
  si no existen.
- **De sesión**: lo aprendido en vivo en cada conversación; solo lo recupera esa conversación.

---

## 4. Puesta en marcha local

**Requisitos:** Docker, Node 22 (para la CLI de Supabase), AWS CLI con credenciales en `~/.aws`, API key de OpenAI.

```bash
# 1. Base de datos local (Postgres + pgvector + Auth); aplica supabase/migrations automáticamente
npx supabase start -x realtime,storage-api,imgproxy,edge-runtime,logflare,vector,supavisor
npx supabase status                       # anon key y service_role key

# 2. Configuración
cp .env.example .env                      # completa las claves (ver §7)

# 3. Toda la app (6 contenedores, incluido el canal Teams)
docker compose up -d --build

# 4. Documentos de muestra al bucket (solo sube los que falten)
bash scripts/upload_files_ingest.sh <DOCS_BUCKET>
docker compose logs -f rag-ingest-worker  # "sync s3: N indexados, ..."
```

Abre **http://localhost**, crea una cuenta (en local no hay confirmación por correo) y pregunta.

| URL | Qué es |
|---|---|
| http://localhost | La app |
| http://localhost/health | Salud de la API |
| http://127.0.0.1:54323 | Supabase Studio (tablas, usuarios) |
| https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024 | LangGraph Studio (con `--profile studio`) |

> Supabase no está dentro del compose: es la base de datos gestionada (en local con la CLI, en AWS en supabase.com).

---

## 5. Uso

### Chat

- **Historial** en la barra lateral: abre, continúa o borra conversaciones.
- Cada respuesta muestra el **razonamiento del agente** (consultas, evidencias, Result Check) y las **citas** enlazadas.
- Debajo de cada respuesta, **"Cómo llegó a esta respuesta"**: botones que abren popups con el **Proceso** (grafo
  LangGraph paso a paso, Result Check, tiempos), el **RAG** (consultas, chunks con score, prompt aumentado, ingesta en
  vivo), el **MCP** (consultas a OpenAlex/NASA ADS, estado y papers aportados), la **Memoria** (lo que usó y lo que
  aprendió, archivo en S3) y el **Informe completo**. El recorrido se guarda con cada respuesta (`messages.report`),
  así que también está disponible al reabrir conversaciones del historial.
- **Mi perfil** muestra lo que el agente aprendió de ti y permite borrarlo.

### Arquitectura en vivo (`/arquitectura`)

Dos vistas que se animan con los eventos reales de cada pregunta (hecha aquí o en el chat):

- **Servicios y ciclo RAG**: agente · servicio RAG · MCP. Cada nodo es inspeccionable: chunks recuperados con su
  score de similitud y alcance (global/sesión), decisiones del planner, veredictos del Result Check, composición del
  prompt aumentado bloque a bloque, tokens generados, lo aprendido y el archivo en S3.
- **Grafo LangGraph**: el `StateGraph` compilado del agente, con el nodo en ejecución resaltado y cuántas veces se
  recorrió cada nodo en el turno.

### LangGraph Studio (ver el agente operando nodo a nodo)

El mismo grafo del agente se expone a **LangGraph Studio** (`langgraph dev`), contra los servicios reales
(Supabase local, RAG, MCP, OpenAI). Studio muestra el grafo, ejecuta preguntas y deja inspeccionar el **estado de
cada nodo** (plan, herramientas, Result Check, evidencia, respuesta), repetir desde un paso o seguir un hilo.

```bash
# 1) Una vez: un usuario local para los turnos lanzados desde Studio (Supabase Studio → Authentication → Add user)
#    y su id en .env →  STUDIO_USER_ID=<uuid>
# 2) Con el stack levantado (paso 3 de la puesta en marcha):
docker compose --profile studio up -d --build studio
```

Abrir **https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024**, elegir el grafo `astro_agent` y enviar
como entrada solo `{"question": "¿Sigue vigente la tensión de Hubble?"}` (`user_id` y `conversation_id` son
opcionales; sin `conversation_id` se crea una conversación nueva). Las conversaciones quedan en Supabase como las
del chat. Studio es **solo para desarrollo**: el servicio está detrás del perfil `studio` y no se despliega en AWS.

- Entrada del grafo: `TurnInput` en [`ask_agent.py`](agent/src/astro_agent/application/use_cases/ask_agent.py).
- Factory que construye el agente real una vez: [`entrypoints/studio.py`](agent/src/astro_agent/entrypoints/studio.py),
  registrado en [`agent/langgraph.json`](agent/langgraph.json).
- Imagen: target `studio` del [`agent/Dockerfile`](agent/Dockerfile) (la API usa el target `runtime`).

### Desde la consola

```bash
python agent/scripts/chat_cli.py --token <JWT> "¿Sigue vigente la tensión de Hubble?"   # API_BASE=http://localhost
python agent/scripts/chat_cli.py --token <JWT> --conversation <id> "¿Y por qué?"          # seguimiento
docker compose run --rm --no-deps api python scripts/probe_models.py openai               # comparar modelos
```

---

## 6. Observabilidad

- **LangSmith**: con `LANGSMITH_API_KEY`, cada pregunta es **una traza** que cruza agente → RAG (propagando
  `langsmith-trace`), con los nodos del grafo LangGraph (`langgraph_node`, `langgraph_step`), cada llamada al LLM
  (tokens, latencia) y las fases `rag.retrieve`, `rag.augment`, `rag.generate`, `rag.ingest_live`. El proyecto se
  define con `LANGSMITH_PROJECT` (por defecto `agentic-platform`).
- **Logs**: cada fase deja una línea `[rag:<fase>] <nodo>/<evento>` → `docker compose logs -f api rag-api`.
- **API**: `GET /api/agent/graph` (grafo LangGraph en Mermaid) y `GET /api/rag/stats` (índice global y de sesión, modelos, tracing).

---

## 7. Configuración

Todas las variables viven en `.env` (local) o en SSM (AWS). Plantilla: [`.env.example`](.env.example).

| Variable | Servicio | Descripción |
|---|---|---|
| `SUPABASE_URL` / `SUPABASE_SERVICE_KEY` | agent, rag | Base de datos (desde contenedores: `http://host.docker.internal:54321` en local) |
| `SUPABASE_PUBLIC_URL` / `SUPABASE_ANON_KEY` | web (build) | Supabase visto desde el navegador |
| `OPENAI_API_KEY` | agent, rag | LLM y embeddings |
| `OPENAI_MODEL` / `OPENAI_LIGHT_MODEL` | agent | Planner (`gpt-5.4-mini`) / tareas livianas (`gpt-5.4-nano`) |
| `RAG_MODEL` | rag | Generación y metadatos (`gpt-5.4-mini`) |
| `EMBEDDINGS_DIMENSIONS` | agent, rag | 1024 (debe coincidir con `vector(1024)` en las migraciones) |
| `LLM_PROVIDER` / `EMBEDDINGS_PROVIDER` | agent, rag | `openai` (por defecto), `nvidia`, `bedrock` |
| `DOCS_BUCKET` / `DOCS_PREFIX` | rag, agent | Bucket S3 (`docs/` conocimiento, `interactions/` memoria episódica) |
| `SYNC_INTERVAL_SECONDS` | rag worker | Frecuencia de sincronización con S3 |
| `ADS_API_TOKEN` | mcp | NASA ADS (opcional; sin él la fuente aparece como "no configurada") |
| `LANGSMITH_API_KEY` / `LANGSMITH_PROJECT` | agent, rag | Trazas (opcional) |
| `SITE_ADDRESS` | web | `:80` en local; el dominio en AWS (HTTPS automático) |
| `MAX_AGENT_ITERATIONS` / `MAX_AGENT_RETRIES` | agent | 4 / 1 por defecto |
| `STUDIO_USER_ID` | studio | Usuario (Supabase) de los turnos lanzados desde LangGraph Studio; solo local |
| `AGENT_SERVICE_TOKEN` | agent, teams-channel | Token de servicio del canal Teams hacia el agente (*trusted subsystem*). Vacío = canal sin acceso al agente |
| `TRUSTED_CHANNELS` | agent | Canales que pueden usar el token de servicio (`teams`) |
| `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__{CLIENTID,CLIENTSECRET,TENANTID}` | teams-channel | Credenciales del bot (Entra ID). Vacías = bot deshabilitado pero sano |
| `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__ANONYMOUS_ALLOWED` | teams-channel | **Solo local** (Agents Playground). Nunca en la nube |
| `TEAMS_DATABASE_URL` | teams-channel | Postgres con el rol `teams_channel` (opcional: sin él, el mapa de conversaciones queda en memoria) |
| `WEB_URL` | teams-channel | URL de la web para los enlaces de las tarjetas |

---

## 8. Pruebas y calidad

Cada servicio se prueba por separado, sin red (adaptadores falsos gracias a la arquitectura hexagonal):

```bash
cd agent         && pip install -e ".[dev]" && ruff check src tests && pytest -q   # 39 tests
cd rag_service   && pip install -e ".[dev]" && ruff check src tests && pytest -q   #  9 tests
cd mcp_server    && pip install -e ".[dev]" && ruff check src tests && pytest -q   #  5 tests
cd teams_channel && pip install -e ".[dev]" && ruff check src tests && pytest -q   # 66 tests
cd frontend    && npm ci && npx nuxt typecheck
```

Entre otras cosas, los tests garantizan el **orden de las fases** del ciclo, la estructura del **grafo LangGraph**
(nodos y aristas de *refine & retry*), el tope de reintentos, la validación de citas, el alcance de sesión de la
ingesta en vivo, la caché de consultas por turno y que solo se aprenda como jerga lo que el usuario escribió.

---

## 9. CI/CD y despliegue en AWS

| Workflow | Cuándo | Qué hace |
|---|---|---|
| [`ci.yml`](.github/workflows/ci.yml) | push a `develop` y PRs hacia `develop`/`main`/`master` | Lint + tests + build de imagen por servicio, typecheck y build del front, validación del compose y de Terraform |
| [`cd.yml`](.github/workflows/cd.yml) | push a `main`/`master` y manual (**deploy** / **destroy**) | Tests → **Ingest RAG** en paralelo → secretos a SSM → `terraform apply` (EC2 nueva que clona el commit y construye) → health check. `destroy` da de baja la EC2 |
| [`ingest_rag.yml`](.github/workflows/ingest_rag.yml) | llamado por el CD o manual | Sube a S3 los archivos de `files_ingest/` que falten |

En AWS corre **el mismo `docker-compose.yml`** que en local, en **una sola EC2 efímera** (se reemplaza en cada deploy):
al arrancar clona el repo en el commit del deploy, lee los secretos de SSM (`/astro-agent/*`) y ejecuta
`docker compose up -d --build`. **No hay registro de imágenes (ECR)**: la EC2 construye todo. Caddy sirve la app con
HTTPS en `<ip>.sslip.io` (o tu dominio). Levantar o dar de baja: *Actions → CD → Run workflow* (`deploy` / `destroy`).

### Una sola vez

1. **Bootstrap** (credenciales de administrador): bucket de estado de Terraform y el rol OIDC `astro-agent-github-deploy`
   (reutiliza el proveedor OIDC de GitHub si la cuenta ya lo tiene).
   ```bash
   terraform -chdir=infra/bootstrap init
   terraform -chdir=infra/bootstrap apply -var github_repo=<owner>/<repo>
   ```
2. **Supabase en la nube**: crea el proyecto y aplica el esquema (`npx supabase link --project-ref <ref> && npx supabase db push`).
3. **GitHub** (*Settings → Secrets and variables → Actions*, environment `production`):

| Tipo | Nombre | Valor |
|---|---|---|
| Secret | `OPENAI_API_KEY` | API key de OpenAI |
| Secret | `SUPABASE_SERVICE_KEY` | service_role key del proyecto |
| Secret | `LANGSMITH_API_KEY` | opcional |
| Secret | `ADS_API_TOKEN` | opcional |
| Variable | `AWS_DEPLOY_ROLE_ARN` | output `github_deploy_role_arn` del bootstrap |
| Variable | `TF_STATE_BUCKET` | output `tf_state_bucket` |
| Variable | `DOCS_BUCKET` | bucket de la base de conocimiento (**ya configurada**) |
| Variable | `SUPABASE_URL` / `SUPABASE_ANON_KEY` | proyecto de Supabase |
| Variable | `OPENAI_MODEL` / `LANGSMITH_PROJECT` | opcionales |
| Secret | `AGENT_SERVICE_TOKEN` | canal Teams (opcional; ver §12) |
| Secret | `TEAMS_BOT_CLIENT_SECRET` / `TEAMS_DATABASE_URL` | canal Teams (opcionales) |
| Variable | `TEAMS_BOT_CLIENT_ID` / `TEAMS_BOT_TENANT_ID` | canal Teams (opcionales) |

El CD copia los secretos a SSM (`/astro-agent/*`, con tags `Project=astro-agent`) y la EC2 los lee al arrancar.

### Operación

- Arranque de la EC2: Session Manager → `sudo cat /var/log/astro-bootstrap.log`
- Logs: `cd /opt/astro && sudo docker compose logs -f` (mismos servicios y comandos que en local)

---

## 10. Estructura del repositorio

```
agent/            Agente (FastAPI + LangGraph). domain/ · application/ (puertos, casos de uso, grafo) ·
                  infrastructure/ (OpenAI, Supabase, cliente RAG, cliente MCP, archivo S3, LangSmith) · entrypoints/
rag_service/      Servicio RAG. domain/ · application/ (retrieve, augment, generate, ingest, sync, ingest_live) ·
                  infrastructure/ (OpenAI, pgvector, S3, extractor) · entrypoints/ (API interna, worker)
mcp_server/       Servidor MCP (OpenAlex, NASA ADS)
teams_channel/    Canal Microsoft Teams (Agents SDK + FastAPI): appPackage/ (manifiesto) · scripts/package_app.py
frontend/         Nuxt 4: chat con historial, Arquitectura en vivo (servicios + grafo LangGraph)
supabase/         config.toml de la CLI + migraciones 0001–0009
infra/            Terraform: bootstrap/ (una vez), main/ (EC2, IAM, user_data con el mismo compose) y
                  teams-bot/ (registro del canal Teams: Entra ID + Azure Bot Service, aplicado en local)
files_ingest/     Documentos de muestra de la base de conocimiento
scripts/          upload_files_ingest.sh (lo usa el workflow Ingest RAG)
docs/adr/         Decisiones de arquitectura (0001 MVP · 0002 canal Teams) · docs/teams-dia-d.md (activación) · docs/teams-integracion-paso-a-paso.md (bitácora)
.github/          ci.yml · cd.yml · ingest_rag.yml
docker-compose.yml  El stack completo (el mismo en local y en AWS)
```

---

## 11. Estado actual y limitaciones

**Funcionando y verificado en local:** los 6 contenedores, chat multiturno con historial, RAG en vivo por sesión,
memoria en Supabase + archivo en S3, OpenAlex y NASA ADS por MCP, grafo LangGraph visible en la app, trazas
distribuidas en LangSmith y el **canal Microsoft Teams probado en Teams real** (bot registrado en Azure, contra el
stack local vía Dev Tunnels). 119 tests pasan (agent 39 · rag 9 · mcp 5 · teams_channel 66).

**Listo para desplegar:** Supabase en la nube (`astro-agent`, migraciones 0001–0007 aplicadas; **0008–0009 del
canal Teams pendientes**), secretos y variables en
el environment `production` de GitHub y parámetros en SSM `/astro-agent/*`. **Pendiente:** aplicar `infra/bootstrap`
y cargar `AWS_DEPLOY_ROLE_ARN` y `TF_STATE_BUCKET`.

**Limitaciones conocidas del MVP**
- **Latencia** de ~25–45 s por turno cuando consulta fuentes externas: la de NASA ADS varía de < 1 s a > 10 s según
  la consulta (timeout de 6 s; si tarda, el agente sigue con otras fuentes).
- **Downtime** de 2–4 min por deploy mientras arranca la nueva EC2; sin autoescalado.
- **TLS con `sslip.io`**: cada EC2 nueva pide certificado (Let's Encrypt limita a 5 idénticos por semana; Caddy cae a ZeroSSL).
  Con dominio propio: `-var app_domain=app.tudominio.com`.
- El rol de GitHub tiene `AdministratorAccess` por simplicidad: reducirlo antes de producción.
- **Teams**: la IP elástica sobrevive a cada deploy, pero un `destroy` la libera. Tras redesplegar desde cero, hay
  que volver a apuntar el bot con `terraform apply` en `infra/teams-bot` (§12).

---

## 12. Canal Microsoft Teams (híbrido AWS + Azure)

El agente también se usa desde **Microsoft Teams**: chat 1:1 con streaming, citas nativas, etiqueta de IA, 👍/👎
hacia LangSmith, tarjeta "Reporte del turno" y comandos (`/tools` muestra las herramientas y el servidor MCP,
`/perfil`, `/historial`, `/nuevo`, `/olvidar`). En grupos y canales responde con @mención.

```
Teams → Azure Bot Service (Azure: Entra ID + Azure Bot F0, solo registro)
      → HTTPS /teams/messages → Caddy en la EC2 (AWS) → teams-channel (M365 Agents SDK) → agente
```

- **Azure solo registra el canal** (Terraform en [`infra/teams-bot/`](infra/teams-bot/)); el cómputo y los datos
  siguen en AWS + Supabase, y CI/CD en GitHub Actions (**sin Azure DevOps**).
- **Estado:** probado de punta a punta en Teams real contra el stack local (nivel 2). En la nube se activa solo con
  configuración: migraciones 0008–0009, `terraform apply` con el dominio de la EC2, secretos de GitHub y el paquete
  de la app.

| Documento | Para qué |
|---|---|
| [ADR-0002](docs/adr/0002-integracion-microsoft-teams.md) | Decisiones, puertos y adaptadores, contratos, seguridad y portabilidad |
| [Bitácora paso a paso](docs/teams-integracion-paso-a-paso.md) | Todo el proceso real: tenant, Entra ID, Azure, secretos, configuración de Teams, incidentes y su solución, operación |
| [Guía del día D](docs/teams-dia-d.md) | Checklist corto para activarlo en la nube |
| [`teams_channel/README.md`](teams_channel/README.md) | El servicio: arquitectura interna, pruebas y empaquetado de la app |
