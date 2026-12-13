# ADR-0002: Integración del agente con Microsoft Teams, agnóstica del proveedor cloud

| Campo | Valor |
|---|---|
| **Estado** | Aceptado · revisión 5: F0–F2 implementados; **F3 verificado en Teams real** contra el stack local (nivel 2, §18.2). Para la nube solo falta configuración: nivel 3 en `docs/teams-integracion-paso-a-paso.md` |
| **Fecha** | 2026-12-12 · revisión 5: 2026-12-13 |
| **Alcance** | Nuevo canal conversacional (Teams) sobre la arquitectura del MVP |
| **Relacionado** | [ADR-0001](0001-arquitectura-mvp-agentic-rag.md): esta decisión **no reemplaza** ninguna de sus decisiones, solo las extiende |
| **Decisiones reemplazadas** | Ninguna |

---

## 1. Contexto

Hoy el agente solo se consume desde la web (`web` → `/api/chat`, SSE). El siguiente paso es llevarlo a **Microsoft
Teams** con una integración formal, como se haría en una organización real:

1. **Conversar con el agente desde Teams**, con el mismo comportamiento que en la web: Agentic RAG, memoria, citas.
2. **Ver desde el chat lo que hace por dentro**: sus fases, las herramientas que usa, los servidores MCP y la evidencia.
3. **Usar los mecanismos oficiales de Microsoft**: app de Teams, Azure Bot Service, Entra ID y catálogo de la
   organización. Así la integración es compatible con un futuro despliegue en Azure, sin exigirlo hoy.

### Restricciones

1. Se heredan todas las restricciones del ADR-0001: Clean + Hexagonal, un servicio por responsabilidad, el mismo
   `docker-compose.yml` en local y en la nube, y GitHub Actions con OIDC.
2. **El hosting sigue en AWS** (EC2, S3, SSM). **No** se migra a Azure ni se adopta Azure DevOps en este alcance.
3. **Ningún pipeline nuevo**: el canal se despliega con el CD actual.
4. **Agnóstico del proveedor cloud**: ninguna pieza de código nueva puede depender de un SDK de AWS, de Azure ni de
   GCP (§11).
5. El agente (grafo LangGraph), el RAG y el MCP **no cambian su lógica**. Solo se agregan contratos (§6).
6. Desarrollo en un **tenant M365 propio** (`anaxapeiron666.onmicrosoft.com`), con la carga de apps personalizadas
   habilitada. Producción en el tenant de la organización, con la misma configuración (§13).

---

## 2. Principio rector: tres anillos

La integración se organiza en **tres anillos**. Cada componente pertenece a uno solo, y eso dice qué cambia si cambia
el proveedor cloud.

```mermaid
flowchart TB
    subgraph A1["Anillo 1 · Núcleo portable (código del repo)"]
        direction LR
        TC["teams-channel<br/>(nuevo)"] --- AG["api · agent/"] --- RAG["rag-api"] --- MCP["mcp-server"]
    end
    subgraph A2["Anillo 2 · Plataforma del canal (SaaS de Microsoft, obligatoria para Teams)"]
        direction LR
        TEAMS["Microsoft Teams"] --- ABS["Azure Bot Service<br/>(registro del canal)"] --- ENTRA["Entra ID<br/>(app registration)"]
    end
    subgraph A3["Anillo 3 · Hosting (reemplazable · hoy AWS)"]
        direction LR
        EC2["EC2 + docker compose"] --- SSM["SSM (secretos)"] --- S3["S3"] --- GH["GitHub Actions OIDC"]
    end
    A2 -- "HTTPS a una URL pública" --> A1
    A1 -- "se ejecuta sobre" --> A3
```

| Anillo | Qué contiene | ¿Depende del proveedor cloud? | Regla |
|---|---|---|---|
| **1 · Núcleo portable** | Todo el código: `teams_channel/`, `agent/`, `rag_service/`, `mcp_server/` | **No** | Sin SDKs de nube. Configuración solo por variables de entorno. Solo protocolos abiertos: HTTP, SSE, MCP, Postgres |
| **2 · Plataforma del canal** | Teams, Azure Bot Service y la app registration de Entra ID | **No del hosting**: es SaaS de Microsoft, igual que Supabase u OpenAI | Es obligatoria para *cualquier* bot de Teams, corra donde corra. Solo necesita una URL HTTPS pública |
| **3 · Hosting** | EC2, compose, SSM, S3, OIDC | **Sí, y se acepta** | Se cambia sin tocar el anillo 1 (§10) |

> **Cómo leer este ADR.** Que aparezca "Azure Bot Service" **no** significa que el sistema corra en Azure. Bot Service
> es el **registro del canal** que Microsoft exige para que Teams sepa a qué URL enviar los mensajes. Es una
> dependencia de *producto*, no de *hosting*: el bot puede vivir en AWS, en Azure, en GCP o en un servidor propio.

---

## 3. Vista general

```mermaid
flowchart LR
    subgraph MS["Anillo 2 · Microsoft (SaaS)"]
        U((Usuario Teams)) --> T["Microsoft Teams"]
        T --> ABS["Azure Bot Service<br/>canal Teams · single-tenant"]
        ENTRA["Entra ID<br/>app registration"] -. identidad del bot .- ABS
    end

    subgraph HOST["Anillo 3 · Hosting (hoy: EC2 efímera en AWS · mismo compose que en local)"]
        CADDY["web · Caddy<br/>TLS · enrutamiento"]
        TC["teams-channel · teams_channel/<br/>Agents SDK · FastAPI"]
        API["api · agent/<br/>grafo LangGraph"]
        RAG["rag-api"]
        MCP["mcp-server"]
        CADDY -- "/teams/messages" --> TC
        CADDY -- "/api/*  (web)" --> API
        TC -- "HTTP/SSE interno<br/>token de servicio" --> API
        API --> RAG
        API -- MCP --> MCP
    end

    ABS -- "HTTPS · JWT firmado por Bot Service" --> CADDY
    TC -- "respuestas (Bot Connector API)" --> ABS
    API --> SB[("Supabase<br/>identidades · memoria · chats")]
    TC --> SB2[("Postgres (Supabase)<br/>mapa de conversaciones")]
    API & TC -. trazas .-> LS["LangSmith"]
```

### 3.1 Responsabilidades por servicio (solo lo nuevo o lo que cambia)

| Servicio | Carpeta | Responsabilidad | Datos que posee | Cambio |
|---|---|---|---|---|
| `teams-channel` | `teams_channel/` | **Adaptador de canal**: recibe Activities de Teams, llama al agente, traduce sus eventos a streaming, citas y tarjetas de Teams, y atiende comandos y feedback | `channel_conversations` | **Nuevo** |
| `api` | `agent/` | Igual que hoy, más: autenticación de canales de confianza, resolución de identidades, `/capabilities` y `/feedback` | `channel_identities` (además de las tablas actuales) | Contratos nuevos (§6) |
| `web` | `frontend/` | Igual que hoy, más: Caddy enruta `/teams/*` al canal y limpia las cabeceras internas en `/api/*` | — | Solo el `Caddyfile` |
| `rag-api`, `rag-ingest-worker`, `mcp-server` | — | Sin cambios | — | Ninguno |

**Principio:** `teams-channel` es un *frontend conversacional*, igual que Nuxt es un frontend visual. Consume el
**mismo contrato** del agente (`/api/chat` por SSE), no conoce el grafo, el RAG ni el MCP, y el agente nunca importa
nada de Microsoft.

---

## 4. Decisiones

| # | Decisión | Elección | Alternativas descartadas | Motivo |
|---|---|---|---|---|
| T1 | SDK del canal | **Microsoft 365 Agents SDK (Python) 1.10**: `microsoft-agents-hosting-fastapi`, `microsoft-agents-hosting-teams`, `microsoft-agents-authentication-msal`, `microsoft-agents-activity` | Bot Framework SDK (deprecado); Teams SDK `microsoft-teams-apps` (GA en Python desde mayo de 2026); Copilot Studio | Es el sucesor oficial del Bot Framework. Sirve para varios canales (Teams hoy, M365 Copilot y Web Chat después) y no trae un orquestador de IA propio que compita con LangGraph (*custom engine agent*) |
| T2 | Ubicación del adaptador | **Servicio nuevo `teams_channel/`** que consume el agente por HTTP/SSE | Endpoint dentro de `agent/` | Una sola responsabilidad (ADR-0001 D3). Las dependencias de Microsoft no entran al agente. Se despliega y escala por separado, y el patrón sirve igual para Slack o WhatsApp. El canal usa **FastAPI** (`microsoft-agents-hosting-fastapi`), el mismo framework que el agente y el RAG |
| T3 | Contrato canal ⇄ agente | **El mismo `POST /api/chat` (SSE)** que usa la web | gRPC; cola de mensajes; un endpoint dedicado | Cero lógica duplicada. Los eventos ya son agnósticos del canal (`AgentEvent` + `Phase`) |
| T4 | Autenticación canal → agente | Patrón ***trusted subsystem***: token de servicio + principal del canal en cabeceras, por la red interna. `AuthPort` con dos adaptadores (§6.1) | El usuario hace login en Supabase desde Teams; OBO de Entra → Supabase | El canal ya autenticó al usuario con Microsoft (Activity firmada). Pedir un segundo login rompe la experiencia de Teams |
| T5 | Identidad del usuario | **Usuario sombra** en `auth.users`, creado la primera vez con la Admin API, y vínculo en `channel_identities (channel, tenant_id, external_id) → user_id` | Cambiar las FK de las tablas actuales; usar el `aadObjectId` como `user_id` | Respeta las FK `references auth.users(id)` de la `0001_init` sin migrar datos. La memoria y los chats funcionan sin tocar los repositorios |
| T6 | Mapa de conversaciones | **`channel_conversations`**, propiedad de `teams-channel`: chat de Teams → conversación activa del agente (`/nuevo` la rota) | Una conversación del agente por chat de Teams, para siempre | Un chat 1:1 de Teams no termina nunca y el agente trabaja por conversaciones con título e historial |
| T7 | Persistencia del canal | **Postgres estándar** (`DATABASE_URL`, asyncpg) detrás de `ConversationMapPort`; hoy apunta a Supabase | `Storage` del SDK con Blob o Cosmos DB; cliente de Supabase | El protocolo Postgres es portable a cualquier nube y el SDK de Supabase no. Evita los adaptadores de almacenamiento del SDK atados a Azure |
| T8 | Registro del bot | **Azure Bot Service (SKU F0, gratis)** + app registration **single-tenant** | Multi-tenant; registro desde el Teams Developer Portal | Microsoft ya no permite crear bots multi-tenant nuevos. Single-tenant aísla el tenant. El Developer Portal no se puede gestionar como IaC |
| T9 | Credencial del bot | **Client secret** de la app registration, inyectado como variable de entorno | Managed Identity (solo existe si el bot corre en Azure); certificado | El hosting no es Azure. El secreto sigue el flujo existente: GitHub Secrets → SSM → `.env`. Se rota antes de su vencimiento (máximo 24 meses) |
| T10 | IaC del registro | **Terraform** (`azuread` + `azurerm`) en un root aparte, **`infra/teams-bot/`**, aplicado **en local** | Portal manual; un pipeline nuevo; Azure DevOps | Reproducible: otro tenant = otro `apply` con otras variables. Cambia muy pocas veces y no justifica un pipeline (restricción 3) |
| T11 | Entrada HTTP | **Caddy** enruta `/teams/messages` → `teams-channel:3978` con un `handle` propio; **limpia `X-Channel-*`** en `/api/*` | Exponer el puerto del canal; un subdominio aparte | Un solo origen y TLS que ya existen (ADR-0001 D21). Evita el choque con `/api/*`. Defensa en profundidad para que nadie suplante cabeceras desde internet |
| T12 | Tiempo de respuesta | **Streaming nativo de Teams**: actualización informativa inmediata, luego texto incremental. El SDK responde `202` al instante y procesa el turno aparte, y si Teams corta un stream demasiado largo, cierra el mensaje con un aviso | Esperar la respuesta completa | El turno tarda 25–45 s (ADR-0001 §8) y la entrada de Bot Service espera la respuesta HTTP mucho menos. Verificado en el spike (§18) |
| T13 | Visibilidad de las fases | Las fases del agente se muestran como **actualizaciones informativas** (solo al cambiar de fase) y se cierra con una **Adaptive Card del reporte del turno** | Mostrar cada evento como mensaje | Respeta los límites de frecuencia de Teams y el chat no se llena de mensajes |
| T14 | Herramientas y MCP visibles | Comando `/tools`, alimentado por **`GET /api/agent/capabilities`** (tools del agente + `list_tools` del MCP en vivo) | Lista fija en el canal | Una sola fuente de verdad. Si el MCP agrega una herramienta, aparece sola. También le sirve a la web |
| T15 | Citas | **Citas nativas de Teams** (entidades de citación + etiqueta "Generado por IA") a partir del evento `citations` | Texto plano con [n] | Es la experiencia oficial de los agentes de IA en Teams |
| T16 | Feedback | **Botones 👍/👎 nativos** → `POST /api/feedback` → feedback en **LangSmith** por `run_id` | Sin feedback | Cierra el ciclo de evaluación (ADR-0001 §10.3). Exige que el evento `done` incluya `run_id` (§6.4) |
| T17 | Ámbitos (scopes) de la app | **Fase 1: `personal`** (1:1). **Fase 2: `groupChat` y `team`**, respondiendo solo con @mención | Todos desde el inicio | El streaming solo existe en 1:1, y la memoria de estilo es personal y no debe filtrarse en canales |
| T18 | Trazas | Se agrega `channel` (`web`/`teams`) a la metadata del turno en LangSmith; el canal propaga los headers de traza distribuida | Una traza aparte para el canal | Permite filtrar por canal. Una pregunta sigue siendo un solo árbol (ADR-0001 D19) |
| T19 | Desarrollo local | **Microsoft 365 Agents Playground** (sin tenant) y **dev tunnels** para probar con Teams real | Probar siempre en la nube | Ciclo rápido sin depender de Microsoft ni de deploys |
| T20 | CI/CD | **GitHub Actions actual**: `teams_channel` entra en la matriz de `ci.yml` y `cd.yml`, y sus secretos se suman a la sincronización con SSM | Azure DevOps; un workflow nuevo | Restricción 3. Azure DevOps se posterga hasta migrar el hosting (§17) |
| T21 | Distribución de la app | **Dev:** carga manual del `appPackage.zip` en el tenant propio. **Prod:** catálogo de la organización, con aprobación del admin | Tienda pública de Teams | La app es interna. La tienda pública exige certificación |

---

## 5. Puertos y adaptadores

### 5.1 `teams_channel/` (servicio nuevo)

```
teams_channel/
├─ Dockerfile · pyproject.toml
├─ appPackage/                        manifest.json · color.png · outline.png
├─ src/astro_teams/
│   ├─ config.py · container.py       (composition root: el único que conoce adaptadores)
│   ├─ domain/models.py               TurnView, ChannelPrincipal, Command
│   ├─ application/
│   │   ├─ ports.py                   AgentGatewayPort · ConversationMapPort · ChannelReplyPort
│   │   └─ use_cases/                 handle_message · handle_command · handle_feedback
│   ├─ infrastructure/
│   │   ├─ agent/http_sse_gateway.py  cliente SSE de /api/chat + /capabilities + /feedback
│   │   ├─ persistence/pg_conversation_map.py
│   │   ├─ teams/reply.py             streaming, citas y envío de tarjetas (Agents SDK)
│   │   └─ cards/                     plantillas Adaptive Card (JSON)
│   └─ entrypoints/bot/app.py         AgentApplication + FastAPI: POST /teams/messages, GET /health
└─ tests/                             fakes de los puertos: se prueba sin Teams ni agente
```

| Puerto | Responsabilidad | Adaptador hoy | Adaptador posible mañana | ¿Ata a una nube? |
|---|---|---|---|---|
| `AgentGatewayPort` | Enviar una pregunta y recibir el stream de `AgentEvent`; leer capacidades; enviar feedback | `HttpSseAgentGateway` (httpx) | El mismo | No |
| `ConversationMapPort` | Conversación activa del agente por chat de Teams, más el `ConversationReference` para mensajes proactivos | `PgConversationMap` (asyncpg → Supabase) | Mismo adaptador con otra `DATABASE_URL` (Azure PG, Cloud SQL, RDS) | No |
| `ChannelReplyPort` | Pintar el turno: informativas, texto incremental, citas, tarjetas | `TeamsReply` (Agents SDK) | `SlackReply`, `WebChatReply`… | No (es del canal) |

Los **casos de uso** (`handle_message`, etc.) solo dependen de estos tres puertos. El Agents SDK vive en
`entrypoints/` e `infrastructure/teams/`, nunca en `application/`.

### 5.2 `agent/` (contratos nuevos)

| Puerto | Responsabilidad | Adaptador hoy | Adaptador posible mañana |
|---|---|---|---|
| `AuthPort` | Del request HTTP a un `Principal(user_id, channel)` | `SupabaseJwtAuth` (web) · `ServiceChannelAuth` (canales de confianza) | `EntraIdAuth`, si Entra ID reemplaza a Supabase Auth |
| `ChannelIdentityRepository` | `(channel, tenant_id, external_id)` → `user_id`, y creación del usuario sombra | `SupabaseChannelIdentityRepository` (Admin API + tabla) | Adaptador SQL o Entra ID |
| `ScientificSearchPort.list_tools()` | Herramientas que expone el MCP, en vivo | `MCPScientificSearch` (MCP `list_tools`) | El mismo |
| `FeedbackPort` | Registrar 👍/👎 sobre un `run_id` | `LangSmithFeedback` | `NoopFeedback`, si el tracing está apagado |

---

## 6. Contratos

### 6.1 `teams-channel` → agente (red interna; nunca pasa por Caddy)

```http
POST http://api:8000/api/chat
Authorization: Bearer <AGENT_SERVICE_TOKEN>
X-Channel-Principal: teams:<tenantId>:<aadObjectId>
X-Channel-Display-Name: <nombre visible>
Content-Type: application/json

{"question": "…", "conversation_id": "<uuid | null>"}
```

Reglas de `ServiceChannelAuth`:
- Compara el token en tiempo constante. El canal debe estar en la lista blanca `TRUSTED_CHANNELS=teams`.
- Si no hay cabecera de canal, se usa `SupabaseJwtAuth` (la web no cambia).
- El rate limit por usuario se sigue aplicando, ahora sobre el `user_id` resuelto.
- Caddy **elimina** `X-Channel-*` en el `handle /api/*` público (defensa en profundidad).

La respuesta es **idéntica** a la de la web: los eventos SSE `conversation`, `start`, `memory_load`, `planning`,
`tool_call`, `tool_result`, `retrieval`, `check`, `augment`, `generation_start`, `token`, `citations`,
`live_ingest_start`, `live_ingest`, `memory_write_start`, `memory_write`, `archive`, `done` y `error`.

### 6.2 Identidad (agente)

```mermaid
sequenceDiagram
    participant TC as teams-channel
    participant API as agent · ServiceChannelAuth
    participant ID as ChannelIdentityRepository
    participant SB as Supabase (auth.users + channel_identities)
    TC->>API: /api/chat + X-Channel-Principal teams:tid:oid
    API->>ID: resolve(teams, tid, oid, display_name)
    ID->>SB: SELECT user_id FROM channel_identities
    alt primera vez
        ID->>SB: auth.admin.create_user (sin contraseña, app_metadata.provider = teams)
        ID->>SB: INSERT channel_identities
    end
    ID-->>API: user_id
    API-->>TC: SSE del turno (como la web)
```

Migración `supabase/migrations/0008_channel_identities.sql`:

```sql
create table if not exists channel_identities (
  channel      text not null,                 -- 'teams'
  tenant_id    text not null,                 -- tenantId de Entra
  external_id  text not null,                 -- aadObjectId del usuario
  user_id      uuid not null references auth.users(id) on delete cascade,
  display_name text,
  created_at   timestamptz not null default now(),
  primary key (channel, tenant_id, external_id)
);
alter table channel_identities enable row level security;  -- solo service_role
```

El usuario sombra no tiene contraseña: no puede iniciar sesión en la web. Vincular la cuenta de Teams con una cuenta
web existente es la fase F5 (§15).

### 6.3 Mapa de conversaciones (canal)

Migración `supabase/migrations/0009_channel_conversations.sql`:

```sql
create table if not exists channel_conversations (
  channel                  text not null,
  external_conversation_id text not null,     -- conversation.id de Teams
  conversation_id          uuid not null,     -- conversación activa del agente
  conversation_ref         jsonb,             -- ConversationReference (mensajes proactivos)
  last_run_id              text,              -- run_id del último turno (feedback 👍/👎)
  updated_at               timestamptz not null default now(),
  primary key (channel, external_conversation_id)
);
alter table channel_conversations enable row level security;
```

`teams-channel` accede **solo** a esta tabla con el rol Postgres **`teams_channel`** (no `service_role`), que se
crea `nologin` en la migración. Tiene `grant` únicamente sobre esta tabla y una política RLS limitada a
`channel = 'teams'`. La contraseña se asigna fuera del repo, una vez por ambiente (`docs/teams-dia-d.md`).

### 6.4 Endpoints nuevos del agente

| Endpoint | Auth | Respuesta / cuerpo |
|---|---|---|
| `GET /api/agent/capabilities` | web o canal | `{"agent_tools":[{"name","description","source"}], "mcp_servers":[{"name","status","tools":[…]}], "models":{…}}` |
| `POST /api/feedback` | web o canal | `{"run_id": UUID,"score": 1 \| 0,"comment"?}` → `FeedbackPort` → `204` (feedback `user_score` en LangSmith; no-op si el tracing está apagado) |
| Evento SSE `done` | — | Agrega `run_id`, asignado en el `RunnableConfig` del turno |
| `AskAgentCommand` | — | Agrega `channel: str = "web"`, que va a la metadata de la traza (T18) |

---

## 7. Flujo de un mensaje (chat 1:1)

```mermaid
sequenceDiagram
    actor U as Usuario
    participant T as Teams
    participant B as Azure Bot Service
    participant C as Caddy
    participant TC as teams-channel
    participant A as agent (/api/chat)
    U->>T: "¿Por qué hay tensión en H0?"
    T->>B: Activity (message)
    B->>C: POST /teams/messages (JWT de Bot Service)
    C->>TC: proxy
    TC->>TC: SDK valida JWT · descarta reintentos (id de actividad)
    TC-->>B: 202 Accepted (inmediato; el turno sigue en segundo plano)
    TC->>TC: continue_conversation_with_claims (cliente HTTP propio) · resuelve conversación activa
    TC-->>T: informativa "📚 Cargando tu contexto…" (replyToId = mensaje del usuario)
    TC->>A: POST /api/chat (token de servicio + principal)
    loop eventos SSE
        A-->>TC: planning / tool_call / retrieval / check
        TC-->>T: informativa por cambio de fase
        A-->>TC: token
        TC-->>T: texto incremental
    end
    A-->>TC: citations · done(run_id)
    TC-->>T: cierre del stream: texto final + citas + etiqueta IA + 👍/👎
    TC-->>T: Adaptive Card "Reporte del turno"
```

---

## 8. Experiencia en Teams

### 8.1 Eventos del agente → Teams

| Evento / fase del agente | En Teams |
|---|---|
| `start`, `memory_load` | Informativa: "📚 Cargando tu contexto…" |
| `planning` | "🧭 Planificando la búsqueda…" |
| `tool_call` / `tool_result` / `retrieval` (por herramienta) | "🔎 Buscando en la base · OpenAlex · NASA ADS…" |
| `check` con reintento | "♻️ Falta evidencia: *X* · refinando…" (*X* sin el prefijo redundante del juez, ≤ 80 caracteres) |
| `token` | Texto incremental del stream |
| `citations` | Citas nativas [1][2] y etiqueta "Generado por IA" |
| `done` | Cierre del stream, 👍/👎 y la tarjeta **Reporte del turno** (nodos, herramientas, evidencias, reintentos y link a LangSmith si el tracing está activo) |
| `error` | Mensaje amable con ID de correlación |
| `augment`, `generation_start` | Informativa: "✍️ Redactando la respuesta…" |
| `live_ingest_start`, `live_ingest`, `memory_write_start`, `memory_write`, `archive` | Solo en el reporte del turno (no interrumpen) |

### 8.2 Comandos (`commandLists` del manifiesto)

| Comando | Acción | Fuente |
|---|---|---|
| `/tools` | Tarjeta con las herramientas del agente y los servidores MCP, con su estado | `GET /api/agent/capabilities` |
| `/perfil` | Perfil de estilo aprendido | `GET /api/me/profile` |
| `/olvidar` | Borrar la memoria (tarjeta de confirmación) | `DELETE /api/me/memory` |
| `/nuevo` | Abrir una conversación nueva del agente | `ConversationMapPort` |
| `/historial` | Últimas conversaciones, con un botón para retomar cada una | `GET /api/conversations` |
| `/grafo` | Link a "Arquitectura en vivo" (F5: tab dentro de Teams) | `web` |

### 8.3 Límites de la plataforma que condicionan el diseño

- El **streaming** solo funciona en chats **1:1** y con **un stream activo por chat**. Una pregunta nueva mientras
  hay uno en curso queda en cola.
- Mensajes y tarjetas tienen un límite de **~28 KB**. La evidencia larga va al reporte o a un link.
- En `groupChat` y `team` (F5): respuesta completa, sin streaming, y solo cuando hay @mención. **El canal decide**
  según `conversation.conversationType`: el SDK activa el streaming para todo `msteams` sin distinguir 1:1 de
  grupos (verificado en el spike).
- Los **comandos** se resuelven en `handle_command` (caso de uso propio y testeable), dentro de un único handler de
  mensajes `agent.message(None)`, que el SDK registra con prioridad `RouteRank.LAST`.
- **Teams reintenta si el bot no responde el POST en 15 s** (aparecen respuestas duplicadas). Un turno del agente
  dura 25–45 s, así que el handler responde `202` de inmediato y ejecuta el turno en segundo plano (`BackgroundTurns`).
  El SDK **cierra su cliente HTTP al terminar el request**, así que el `TurnContext` original no se puede reutilizar
  ("Connector is closed"). El turno se abre con `adapter.continue_conversation_with_claims(identity, activity, …)`,
  que crea un cliente y un contexto propios. Como se pasa la **misma actividad**, las respuestas salen con
  `replyToId` del mensaje del usuario (respuestas, no mensajes proactivos) y el streaming nativo funciona
  (verificado en §18.1). Defensa en profundidad: los reintentos se descartan por `conversation.id|activity.id`
  durante 15 min. Al apagar, el lifespan espera los turnos en curso (`drain`).
- El 👍/👎 llega como *invoke* `message/submitAction` y exige responder con una actividad `invokeResponse` (status
  200). Si no se responde, Teams recibe un `501`.

---

## 9. Seguridad

| Tramo | Mecanismo | Amenaza que cubre |
|---|---|---|
| Teams → Bot Service → canal | El SDK valida el **JWT firmado por Bot Service** (emisor, audiencia = `app id`, tenant) | Mensajes falsificados desde internet |
| Canal → agente | **Token de servicio** + red interna de Docker. El agente no publica puertos. Caddy limpia `X-Channel-*` | Suplantar a un usuario declarando un principal falso |
| Usuario | `aadObjectId` y `tenantId` vienen de una Activity **firmada**; solo se acepta el tenant configurado (single-tenant) | Usuarios de otros tenants |
| Datos del canal | Tablas con RLS y sin políticas (solo backend). `teams-channel` usa un rol con privilegios mínimos | Fuga de identidades o de mapas de conversación |
| Secretos | `MICROSOFT_APP_*` y `AGENT_SERVICE_TOKEN` siguen GitHub Secrets → SSM → `.env` (`chmod 600`) | Secretos en imágenes o en el repo |
| Privacidad | La memoria de estilo nunca se muestra en `groupChat` ni `team`. `/olvidar` también existe en Teams | Exposición de datos personales en canales |
| Costo | Se mantiene el rate limit por usuario (ADR-0001 D5) | Abuso del gasto en LLM desde Teams |

---

## 10. Matriz de portabilidad

Qué cambia en cada componente si cambia el hosting. **La columna "Cambio de código" es la prueba de que la integración
es agnóstica del proveedor.**

| Componente | Hoy (AWS) | Azure | GCP / servidor propio | Cambio de código |
|---|---|---|---|---|
| `teams-channel` | Contenedor en la EC2 | Container App | Cloud Run / Docker | **Ninguno** |
| Agente, RAG, MCP | Contenedores en la EC2 | Container Apps | Cloud Run / Docker | **Ninguno** |
| Entrada HTTPS | Caddy + Elastic IP + `sslip.io` | Ingress de Container Apps o Front Door | Load balancer / Caddy | Ninguno (cambia la URL del bot en Terraform) |
| Registro del bot | Azure Bot Service | Azure Bot Service | Azure Bot Service | **Ninguno**: es el anillo 2 |
| Credencial del bot | Client secret en SSM | **Managed Identity** (sin secretos) | Client secret en Secret Manager | Solo configuración (tipo de credencial del SDK) |
| Secretos | SSM → `.env` | Key Vault → variables | Secret Manager → variables | Ninguno (siempre variables de entorno) |
| Mapa de conversaciones | Supabase Postgres | Azure Database for PostgreSQL | Cloud SQL / Postgres | Ninguno (`DATABASE_URL`) |
| Identidades y memoria | Supabase (Auth + PG) | Supabase o PG + Entra ID | Supabase | Solo si se reemplaza Supabase Auth (nuevo adaptador de `AuthPort`) |
| CI/CD | GitHub Actions + OIDC → AWS | GitHub Actions + OIDC → Azure, o Azure DevOps | GitHub Actions + OIDC → GCP | Ninguno (cambian los YAML de pipeline) |
| Trazas | LangSmith | LangSmith (+ App Insights opcional) | LangSmith | Ninguno |

---

## 11. Guardarraíles verificables

Reglas que mantienen el anillo 1 agnóstico. Cada una se verifica de forma automática:

| # | Regla | Verificación |
|---|---|---|
| G1 | `teams_channel` no depende de SDKs de nube (`boto3`, `botocore`, `azure-*` salvo identidad, `google-cloud-*`) | Test en CI que revisa `pyproject.toml` y los imports con `ruff` (regla `TID251` *banned-api*) |
| G2 | El SDK de Microsoft solo se importa en `entrypoints/` e `infrastructure/teams/` | Regla `TID251` por carpeta en `ruff` |
| G3 | Toda la configuración viene de variables de entorno (`pydantic-settings`), sin leer archivos de nube | Revisión + `config.py` único |
| G4 | Persistencia solo por protocolos estándar (Postgres), nunca por SDKs de almacenamiento de un proveedor | G1 + revisión de `infrastructure/persistence/` |
| G5 | El agente no importa nada de `microsoft_agents` | Regla `TID251` en `agent/` |
| G6 | El canal arranca y pasa sus tests sin red y sin credenciales (fakes) | Job de `ci.yml` sin secretos |

---

## 12. Despliegue y configuración

### 12.1 `docker-compose.yml` (servicio nuevo)

```yaml
  teams-channel:
    image: astro-teams:local
    build: ./teams_channel
    env_file: .env
    environment:
      AGENT_URL: http://api:8000
    depends_on: [api]
    restart: unless-stopped
    # Sin puertos publicados: Caddy enruta /teams/* a teams-channel:3978.
```

### 12.2 `Caddyfile`

```caddy
	# Teams (Azure Bot Service) → adaptador de canal. Va ANTES de /api/*.
	handle /teams/* {
		reverse_proxy teams-channel:3978
	}
	handle /api/* {
		request_header -X-Channel-Principal
		request_header -X-Channel-Display-Name
		reverse_proxy api:8000 { flush_interval -1 }
	}
```

### 12.3 Variables de entorno

| Variable | Servicio | Origen | Nota |
|---|---|---|---|
| `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTID` | `teams-channel` | GitHub Secrets → SSM | App ID de la app registration |
| `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTSECRET` | `teams-channel` | GitHub Secrets → SSM | Client secret (T9) |
| `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__TENANTID` | `teams-channel` | GitHub Secrets → SSM | Tenant single-tenant |
| `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__AUTHTYPE` | `teams-channel` | `.env` | `ClientSecret` (por defecto en el SDK) |
| `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__ANONYMOUS_ALLOWED` | `teams-channel` | **solo local** | `true` únicamente para Agents Playground. El SDK lo trae apagado por defecto. **Nunca** en la nube |
| `AGENT_URL` | `teams-channel` | compose | `http://api:8000` |
| `AGENT_SERVICE_TOKEN` | `teams-channel`, `api` | GitHub Secrets → SSM | Aleatorio, de 32 bytes o más |
| `TEAMS_DATABASE_URL` | `teams-channel` | GitHub Secrets → SSM | Rol Postgres con privilegios mínimos |
| `TRUSTED_CHANNELS` | `api` | `.env` | `teams` |

`cd.yml` agrega estas claves a "Sincronizar secretos a SSM" y `user_data.sh.tftpl` las escribe en el `.env`. Es el
mismo mecanismo de siempre (ADR-0001 D22).

### 12.4 Registro del canal: `infra/teams-bot/` (Terraform, aplicado en local)

| Recurso | Propósito |
|---|---|
| `azuread_application` + `azuread_service_principal` + `azuread_application_password` | Identidad del bot (single-tenant), con secreto rotable |
| `azurerm_resource_group` | Contenedor lógico (solo para el registro) |
| `azurerm_bot_service_azure_bot` | SKU `F0`, `microsoft_app_type = "SingleTenant"`, `endpoint = var.messaging_endpoint` |
| `azurerm_bot_channel_ms_teams` | Habilita el canal Teams |

Variables: `tenant_id`, `subscription_id`, `messaging_endpoint` (`https://<dominio>/teams/messages`), `bot_name`.

**El endpoint debe ser estable.** Hoy lo es gracias a la Elastic IP y a `sslip.io` (ADR-0001 D21). Si cambia el
dominio, basta con `terraform apply` usando el nuevo `messaging_endpoint`. El state de este root es independiente del
de `infra/main` (AWS): destruir la EC2 nunca borra el registro del bot.

### 12.5 CI/CD

- `ci.yml` y `cd.yml`: `teams_channel` entra en `matrix.service`, con ruff, pytest y build de imagen como los demás.
- Se agrega un paso que valida `appPackage/manifest.json` contra su esquema y genera `appPackage.zip` como artefacto.

---

## 13. Entornos

| Entorno | Hosting | Teams | Para qué |
|---|---|---|---|
| **Local sin tenant** | `docker compose up` | **Agents Playground** apuntando a `localhost:3978/teams/messages` | F0–F2: toda la experiencia sin Microsoft |
| **Local con Teams real** | compose + **dev tunnel** | Tenant dev; el bot dev apunta al túnel | Validar el streaming real, las citas y las tarjetas |
| **Dev en la nube** | EC2 (AWS) | Tenant dev (`anaxapeiron666`) | F3: integración completa |
| **Producción** | El que defina la organización (§10) | Tenant de la organización: otro `apply` de `infra/teams-bot/` y el manifiesto aprobado por el admin | Sin cambios de código |

---

## 14. Manifiesto de la app (`appPackage/manifest.json`)

| Campo | Valor |
|---|---|
| `bots[].botId` | `BOT_ID` = `client_id` de Entra ID (se inyecta al empaquetar con `scripts/package_app.py`) |
| `bots[].scopes` | `["personal", "team", "groupChat"]` (en grupos y canales responde solo con @mención, §8.3) |
| `bots[].supportsFiles` | `false` |
| `bots[].commandLists` | Los comandos de §8.2 |
| `validDomains` | El dominio del hosting |
| `supportsChannelFeatures` | `"tier1"`: **obligatorio** para cargar una app con scope `team` (manifiesto ≥ 1.25). Declara que la app está lista para canales compartidos y privados. El bot cumple porque no usa listas de miembros, Graph ni SharePoint por canal; solo responde a @menciones. El campo viejo `supportedChannelTypes` bloquea la carga |
| `webApplicationInfo` | F5 (SSO para la tab) |
| `copilotAgents.customEngineAgents` | F5 (aparecer en M365 Copilot; hoy en preview) |

El manifiesto **no contiene nada del hosting** salvo el dominio, que se inyecta por variable al empaquetar.

---

## 15. Plan de implementación

| Fase | Entregable | Terminado cuando… |
|---|---|---|
| **F0 · Spike** ✅ (carpeta desechable) | Bot con streaming simulado + conector falso | ✅ Completado el 2026-12-12: preguntas respondidas en §18 |
| **F1 · Contratos del agente** ✅ | `AuthPort` + `ServiceChannelAuth`, `ChannelIdentityRepository` + `0008`, `/capabilities`, `list_tools()`, `run_id` en `done`, `/feedback`, `channel` en la traza | Tests nuevos con fakes en verde. La web sin regresiones. G5 activo |
| **F2 · `teams_channel/`** ✅ | Servicio completo: casos de uso, puertos, tarjetas, comandos, `0009` | En Playground: pregunta → fases → streaming → citas → reporte. Comandos de §8.2. G1–G4 y G6 en CI |
| **F3 · Teams real** ✅ nivel 2 · ⏳ nivel 3 (nube) | `infra/teams-bot/` aplicado; compose + Caddy + SSM; manifiesto cargado en el tenant dev | Conversación 1:1 en Teams con streaming y citas. `/tools` muestra las herramientas y el MCP. 👍/👎 llega a LangSmith |
| **F5 · Formalización** | Scopes de grupo y canal (@mención), SSO + tab "Arquitectura en vivo", vínculo de cuenta web ⇄ Teams, M365 Copilot, publicación en el catálogo de la organización | La app aparece en el catálogo y pasa la validación del Agents Toolkit |

*(F4, la migración del hosting a Azure, queda fuera de este ADR; ver §17).*

---

## 16. Consecuencias

**Positivas**
- El agente queda disponible en Teams **sin cambiar su lógica**: el canal es un adaptador más.
- **Agnóstico del proveedor cloud** (§10 y §11): mover el hosting no toca código.
- El patrón se repite para otros canales (Slack, WhatsApp, M365 Copilot) con un servicio por canal.
- `/capabilities` y `/feedback` también mejoran la web.
- Integración oficial: app registration, Bot Service, manifiesto y catálogo, igual que en una organización real.

**Negativas aceptadas**
- **Un servicio más** que operar y desplegar (imagen, tests, secretos).
- **Dependencia de Microsoft** (anillo 2) para el canal Teams. Es inevitable y propia del producto.
- **Client secret** que hay que rotar mientras el hosting no sea Azure.
- Las tablas `channel_identities` y `channel_conversations` viven en la misma base Supabase. Cada servicio solo
  accede a las suyas.
- El **downtime de 2–4 min por deploy** (ADR-0001 §8) también afecta a Teams: los mensajes enviados en ese lapso
  fallan.
- Los usuarios sombra existen solo para Teams hasta que se implemente el vínculo de cuentas (F5).

---

## 17. Evolución prevista

1. **Migración del hosting a Azure** (cuando se decida o la organización lo exija): Container Apps + ACR, Key Vault,
   el bot con **Managed Identity** (desaparece el secreto), Postgres gestionado y, si conviene, Azure DevOps con
   Workload Identity Federation. **Sin cambios de código** (§10).
2. **Bot sin secretos fuera de Azure (opcional)**: el SDK soporta `AUTHTYPE` `workload_identity`
   (`FEDERATED_TOKEN_FILE`). Con una credencial federada de Entra ID que confíe en un emisor OIDC externo, se
   eliminaría el client secret sin migrar a Azure. Hay que evaluarlo antes de adoptarlo.
3. **Entra ID como proveedor de identidad único**: un adaptador `EntraIdAuth`, y el vínculo web ⇄ Teams queda
   natural.
4. **M365 Copilot** como canal adicional, cambiando solo el manifiesto (`customEngineAgents`).
5. **Mensajes proactivos**: avisos cuando termina una ingesta o aparece evidencia nueva sobre un tema seguido.
6. **Más canales** con el mismo patrón `*_channel/`.

---

## 18. Resultados del spike F0 (2026-12-12)

El spike usó el SDK **1.10.0** en una carpeta desechable fuera del repo. Un bot FastAPI simuló el stream de
`AgentEvent` real, y un conector falso hizo de Bot Service y registró cada actividad enviada. Resultado: **4 de 4
escenarios OK**.

| Escenario | Resultado observado |
|---|---|
| Chat 1:1 (`personal`) | `202` inmediato → 8 informativas (`streamType: informative`) → mensaje final con `streamType: final`, entidad `AIGeneratedContent`, 3 citas (`Claim` con `position`, `name`, `url`, `abstract`), `feedbackLoop: default` y **Adaptive Card adjunta** |
| Canal de equipo | Una sola respuesta completa con la tarjeta, sin actividades de streaming |
| `/tools` | Lo atiende la ruta del comando, no el catch-all |
| 👍 (`message/submitAction`) | El handler recibe `{reaction: "like", feedback: …}` y responde `200` |

| Pregunta abierta | Respuesta |
|---|---|
| 1. Imports y API | `microsoft_agents.hosting.core` (`AgentApplication`, `TurnState`, `MemoryStorage`), `microsoft_agents.hosting.fastapi` (`CloudAdapter`, `JwtAuthorizationMiddleware`, `start_agent_process`) y `context.streaming_response`: `queue_informative_update`, `queue_text_chunk`, `set_citations`, `set_generated_by_ai_label`, `set_feedback_loop`, `add_attachment` y `end_stream` |
| 2. ¿Tarjeta en el mensaje final? | **Sí**, con `add_attachment()`. No hace falta un mensaje aparte |
| 3. Duración y frecuencia | Microsoft Learn: **1 petición por segundo por stream** y el stream vence **10 minutos** después de la primera actualización (`403 ContentStreamNotAllowed`). El SDK respeta ese ritmo en Teams (1 s) y, si Teams corta, cierra el mensaje con un aviso configurable. En M365 Copilot el SDK usa 105 s con avisos cada 35 s. Nuestros 25–45 s quedan dentro del margen |
| 4. Variables de conexión | `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__{CLIENTID, CLIENTSECRET, TENANTID, AUTHTYPE}` (§12.3). El modo anónimo exige `ANONYMOUS_ALLOWED=true` explícito |
| 5. Playground | Queda para la primera prueba visual en F2. El contrato de actividades ya se validó con el conector falso |

**Correcciones al diseño que salieron del spike:**
- **Hosting en FastAPI**, no aiohttp (T1, T2). El paquete `microsoft-agents-hosting-fastapi` existe y es oficial.
- **El canal decide si usa streaming** según `conversationType` (§8.3).
- En grupos y canales, el SDK no expone una API pública para agregar citas y la etiqueta IA a un mensaje que no es
  streaming. Hay que armar esas entidades con el mismo formato (`schema.org/Message` + `Claim`). Queda para F5.
- Configuración que el SDK exige: `AgentApplication(..., connection_manager=...)` y
  `app.state.agent_configuration = <config raíz>`.

### 18.1 Prueba de punta a punta en local · nivel 1 (2026-12-13)

Stack completo en Docker (agente real, rag_service, mcp_server, Supabase local con `0008`/`0009`, Caddy) +
`teams-channel` en modo anónimo (**solo local**). Un conector falso en el host hizo de Bot Service, y luego se
usó **Microsoft 365 Agents Playground** (`@microsoft/m365agentsplayground` 0.2.31, `-c msteams`).

| Escenario | Resultado |
|---|---|
| Pregunta 1:1 sobre H0 (agente real) | POST respondido con `202` de inmediato. Unas 16 informativas por fase (incluidos dos refinamientos del juez), streaming del texto y mensaje final con 6 citas (nombres ≤ 80, abstracts ≤ 160), etiqueta IA, 👍/👎 y la tarjeta del reporte |
| `/tools`, `/perfil`, `/historial` | Tarjeta adaptable en ~2,6 s cada una |
| Reintento con el mismo id de actividad | Ignorado: el agente no se invoca dos veces |
| Estado | `/teams/health` → `conversation_store: postgres`, `turns_running` |

**Hallazgos que cambiaron el diseño:**
1. El POST bloqueaba durante todo el turno (25–45 s) → Teams lo habría reintentado a los 15 s. Ahora se responde
   de inmediato y el turno corre en segundo plano con dedupe (§8.3).
2. El SDK cierra el cliente HTTP del conector al terminar el request → el turno en segundo plano usa
   `continue_conversation_with_claims` con la misma actividad (§8.3).
3. El juez del agente redacta lo que falta en lenguaje libre → "Falta evidencia de Falta evidencia…". Se quita el
   prefijo y se recorta (`_missing_hint`).
4. Playground rechaza peticiones con `Host` distinto de `localhost`. Desde el contenedor hace falta un relay local
   que reescriba el encabezado (solo para pruebas; en Teams real el `serviceUrl` es público).

---

### 18.2 Teams real contra el stack local · nivel 2 (2026-12-13)

Bot registrado con `infra/teams-bot` (Entra ID SingleTenant + Azure Bot F0 + canal de Teams) apuntando a un
**Microsoft Dev Tunnel** hacia `127.0.0.1:3978`, con credenciales reales y sin modo anónimo. App cargada como app
personalizada en el tenant de prueba. Detalle paso a paso en
[`docs/teams-integracion-paso-a-paso.md`](../teams-integracion-paso-a-paso.md).

| Verificación | Resultado |
|---|---|
| Seguridad a través del túnel | `POST /teams/messages` sin token o con token falso → `401`; web y `/api` no expuestos |
| Chat 1:1 | Informativas → streaming → final aceptado; citas nativas con hover; insignia "AI agent"; 👍/👎; tarjeta del reporte |
| Trazabilidad | El mismo `run_id` en la tarjeta, en LangSmith (`channel:teams`) y en `channel_conversations.last_run_id` |
| Comandos | `/tools` (4 herramientas + `astro-mcp` connected + modelos), `/olvidar` (confirmación → borrado), `/perfil` |
| Feedback | `message/submitAction` → `POST /api/feedback` (204) → `user_score` en LangSmith |

**Hallazgos que solo aparecieron en Teams real (corregidos):**
1. Teams rechaza el paquete con scope `team` sin `"supportsChannelFeatures": "tier1"` (§14).
2. `403 ContentStreamNotAllowed`: el final reescribía el texto transmitido. Ahora el texto transmitido es definitivo
   y las citas usan la numeración del stream (§19). El conector falso de los tests aplica la misma regla.
3. LangSmith ≥ 0.16 depreca el feedback sin `session_id`: el adaptador envía `session_id` + `trace_id`.

## 19. Verificación contra la documentación oficial de Microsoft (2026-12-12)

| Requisito documentado | Cómo lo cumple la implementación |
|---|---|
| Citas: **máximo 20**; `appearance.name` ≤ **80**; `abstract` ≤ **160** (si no, HTTP 400) | `teams_citations()` + `_clip()` en `infrastructure/teams/reply.py`, en 1:1 y en canales. El SDK 1.10 recorta el abstract a 480 y **no** recorta el nombre, así que lo corregimos antes de pasárselo. Test de regresión con 25 citas de títulos largos |
| Etiqueta IA, citas y feedback disponibles en 1:1, grupos y canales | En 1:1 vía `streaming_response`. En grupos, armadas a mano con el mismo formato que emite el SDK (verificado en el spike) |
| Streaming: cada actualización y el final deben **contener lo ya transmitido** (si no: `403 ContentStreamNotAllowed`, detectado en Teams real) | El texto transmitido nunca se reescribe; las citas usan la numeración del stream (`StreamingCitationNumberer.citations`), y las referencias descartadas por el RAG conservan su posición como "Referencia no verificada". El conector falso de los tests aplica la misma regla |
| Streaming: informativas → texto → final. **No** hay informativas una vez empezado el texto | `TurnView.apply` no emite informativas después de `generation_start` |
| Informativa ≤ 1 KB / 1000 caracteres | Se recorta a 500 caracteres |
| Adjuntos, etiqueta IA y feedback se muestran recién al cerrar el stream | El reporte se adjunta al mensaje final (`add_attachment`) |
| Streaming en grupos: solo con SDKs nuevos y `replyToId` | Decisión conservadora: en grupos y canales se envía la respuesta completa (§8.3) |
| Adaptive Cards hasta **v1.6** (escritorio, web y móvil) | Las tarjetas usan la v1.5 |
| Mensaje de ~28 KB | Texto recortado a 12 000 caracteres (≤ 24 KB en UTF-8 en el peor caso) |
| Manifiesto: última versión **v1.31**; `id` GUID; `version` semver; `name.short` ≤ 30; `description.short` ≤ 80; `developer.name` ≤ 32; ≤ 12 comandos por lista | `manifest.json` en v1.31, **validado contra el JSON Schema oficial** (v1.19 y v1.31 sin errores) con valores reales sustituidos |
| Íconos: color de 192×192; outline de 32×32 blanco sobre transparente | Verificado píxel a píxel |
| El móvil no muestra el bot si `commandLists` está vacío | `commandLists` definido en todos los scopes |
| El bot debe responder el POST en **< 15 s** o Teams reintenta (duplicados) | `202` inmediato + turno en segundo plano con `continue_conversation_with_claims` + dedupe por id de actividad (§8.3, §18.1) |
| Con scope `team`, Teams rechaza el paquete sin `supportsChannelFeatures: "tier1"` ("We couldn't parse the app manifest"), detectado al cargarlo en Teams real | Agregado al manifiesto, validado contra los esquemas v1.25 y v1.31, con test de regresión en `test_package_app.py` |
| Bots multi-tenant nuevos ya no se permiten | `microsoft_app_type = "SingleTenant"` en `infra/teams-bot` |

Pendiente de confirmar visualmente en Teams real (F3): que `Action.ToggleVisibility` se muestre en la tarjeta del
reporte (la documentación de bots no lo aclara) y que los botones de feedback aparezcan en canales.

## 20. Referencias

- [Microsoft 365 Agents SDK para Python: paquetes](https://learn.microsoft.com/en-us/python/api/agent-sdk-python/agents-overview)
- [Streaming en bots de Teams](https://learn.microsoft.com/en-us/microsoftteams/platform/bots/streaming-ux)
- [Custom engine agents para Microsoft 365](https://learn.microsoft.com/microsoft-365-copilot/extensibility/overview-custom-engine-copilot)
- [Publicar un agente del Agents SDK](https://learn.microsoft.com/microsoft-365/agents-sdk/publish-agent)
- [Azure-Samples/m365-custom-engine-agents](https://github.com/Azure-Samples/m365-custom-engine-agents)
- [AI content labels (citas y etiqueta IA)](https://learn.microsoft.com/en-us/microsoftteams/platform/bots/how-to/bot-messages-ai-generated-content)
- [User feedback controls](https://learn.microsoft.com/en-us/microsoftteams/platform/agents-in-teams/integrate-ai/user-feedback-controls)
- [Esquema del manifiesto](https://learn.microsoft.com/en-us/microsoftteams/platform/resources/schema/manifest-schema)
- [Referencia de tarjetas (Adaptive Cards ≤ 1.6)](https://learn.microsoft.com/en-us/microsoftteams/platform/task-modules-and-cards/cards/cards-reference)
- [Python support for the Microsoft Teams SDK is now GA (mayo de 2026)](https://devblogs.microsoft.com/microsoft365dev/python-support-for-the-microsoft-teams-sdk-is-now-generally-available/)
