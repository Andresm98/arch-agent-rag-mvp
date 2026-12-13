# Astro Agent · v2

**Agentic RAG para analizar controversias de astrofísica, ahora también dentro de Microsoft Teams**

Informe ejecutivo · versión 2 · 13 de diciembre de 2026 · Repositorio [Andresm98/arch-agent-rag-mvp](https://github.com/Andresm98/arch-agent-rag-mvp)

> **Relación con la versión 1.** El [informe original](informe-ejecutivo.md), del 1 de diciembre, describe el MVP
> antes de la integración con Teams y se conserva sin cambios como registro de ese momento. Esta versión describe el
> sistema después de la integración: un **canal nuevo**, una **arquitectura híbrida AWS + Azure** y lo validado en
> Teams real.

---

## Resumen ejecutivo

El proyecto construye un **agente conversacional** que analiza temas científicos en disputa. El caso inicial es la
**tensión de Hubble**. Ante cada pregunta, el agente planifica, busca evidencia de **todas las posturas** en una base
de conocimiento propia y en fuentes científicas externas, **comprueba si la evidencia alcanza**, reintenta si falta y
responde **citando solo fuentes que existen**. Además, recuerda la conversación, aprende el estilo del usuario y
aprende del dominio en vivo.

**Novedad de la v2:** el mismo agente responde **dentro de Microsoft Teams** como una app oficial de la organización.
Se usan el **Microsoft 365 Agents SDK** y **Azure Bot Service**. Azure solo registra el canal y valida la identidad;
el cómputo y los datos siguen en **AWS**. Teams es un **canal más**: el agente, el RAG y el MCP no cambiaron de
contrato.

**Resultado:** el bot se probó en **Teams real** contra el stack en Docker local, publicado por un túnel. Funcionaron
la respuesta en streaming, las citas nativas, la insignia "AI agent", el feedback 👍/👎 que llega a LangSmith, la tarjeta
del reporte del turno y los comandos. El despliegue a la nube usa el mismo pipeline y está listo para el merge a `main`.

| 6 | 2 nubes | 119 | 0 USD |
|:---:|:---:|:---:|:---:|
| contenedores con una sola responsabilidad | AWS (cómputo y datos) + Azure (registro del canal) | tests en verde (agent 39, rag 9, mcp 5, teams 66) | coste del registro en Azure (Bot F0 y Entra ID) |

### Qué se ha demostrado

Ya demostrado en la v1:

- **Agentic RAG real:** el agente decide qué buscar, verifica la evidencia y aplica *refine & retry*.
- **Citas verificadas:** las referencias inventadas se descartan.
- **Aprendizaje en vivo** con alcance de sesión.
- **Paridad local ↔ AWS** con el mismo compose.
- **Portabilidad del modelo:** OpenAI, NVIDIA y Bedrock detrás del mismo puerto.
- **Trazas de punta a punta** en LangSmith.

Nuevo en la v2:

- **Canal oficial de Microsoft Teams:** una app de la organización con chat 1:1 y en equipos, autenticada por Entra ID,
  no un webhook ni un conector heredado.
- **Arquitectura híbrida demostrada:** Azure Bot Service entrega los mensajes y AWS ejecuta el agente. El acoplamiento
  entre nubes es **una URL** (el *messaging endpoint*) y **una identidad** (la app de Entra ID).
- **Desacoplamiento probado en la práctica:** se agregó un canal completo sin tocar el grafo del agente, el RAG ni el
  MCP. El agente solo ganó una forma de autenticar canales (token de servicio + identidad del canal) y dos endpoints
  auxiliares: capacidades y feedback.
- **Experiencia nativa de Teams:** respuesta en streaming con mensajes informativos por fase, citas `[n]` con detalle
  al pasar el mouse, etiqueta de contenido generado por IA, tarjeta adaptativa con el reporte del turno y botones 👍/👎.
- **Feedback del usuario conectado a la observabilidad:** cada voto en Teams queda como `user_score` en la misma traza
  de LangSmith (`run_id`) que generó la respuesta.
- **Infraestructura de Azure como código:** Terraform crea la app de Entra ID, su secreto con rotación anual, el Azure
  Bot y el canal de Teams.

### Puntos a tener en cuenta

- **Siguen vigentes los de la v1:** una sola EC2 sin alta disponibilidad, de 25 a 45 s por turno con fuentes externas
  y build de imágenes en la EC2.
- **Teams exige responder en menos de 15 s**, y un turno tarda más. El canal contesta `202` de inmediato y ejecuta el
  turno en segundo plano. Si la EC2 se reemplaza a mitad de un turno, ese turno se pierde y el usuario debe repetir la
  pregunta.
- **El paso a la nube (nivel 3) aún no se ejecutó:** requiere aplicar dos migraciones en Supabase, cargar los secretos
  en GitHub y apuntar el bot a la EC2 **antes** del merge a `main`.
- **Un `destroy` libera la IP elástica:** el dominio `sslip.io` cambia y hay que actualizar el endpoint del bot y el
  paquete de la app.

---

## Arquitectura (modelo C4)

### Nivel 1 · Contexto

```mermaid
flowchart LR
    U["Usuario web<br/><i>Navegador</i>"]
    UT["Usuario de Teams<br/><i>Tenant Microsoft 365</i>"]
    OP["Operador<br/><i>Push / deploy / destroy</i>"]
    SYS["<b>Astro Agent</b><br/>Agente que investiga controversias<br/>con evidencia citada"]
    TEAMS["Microsoft Teams"]
    AZ["Azure<br/><i>Bot Service (F0) · Entra ID</i>"]
    GH["GitHub<br/><i>Código, CI/CD y secretos</i>"]
    AWS["AWS<br/><i>EC2, S3, SSM e IAM</i>"]
    SB["Supabase<br/><i>Postgres, pgvector y Auth</i>"]
    OAI["OpenAI<br/><i>LLM y embeddings</i>"]
    EXT["OpenAlex y NASA ADS"]
    LS["LangSmith<br/><i>Trazas y feedback</i>"]

    U -- HTTPS --> SYS
    UT --> TEAMS
    TEAMS --> AZ
    AZ -- "HTTPS + JWT de Bot Service" --> SYS
    SYS -- "respuestas (token de Entra ID)" --> AZ
    OP --> GH
    GH -- "OIDC · Terraform" --> AWS
    AWS -- aloja --> SYS
    SYS --> SB
    SYS --> OAI
    SYS --> EXT
    SYS -.-> LS
```

**Reparto entre nubes.** Azure **no ejecuta código ni guarda datos de la aplicación**. Solo registra el bot, emite y
valida la identidad, y transporta los mensajes entre Teams y el endpoint. Si el hosting se moviera a Azure, cambiarían
la URL y el tipo de credencial (Managed Identity), no el código ([ADR-0002](../adr/0002-integracion-microsoft-teams.md)).

### Nivel 2 · Contenedores por capas

```mermaid
flowchart TB
    U(("Usuario web"))
    BS(("Azure Bot Service"))

    subgraph L1["1 · Entrada"]
        WEB["<b>web</b> · frontend/<br/>Caddy + Nuxt<br/>TLS, / · /api · /teams"]
    end

    subgraph L1b["1b · Canales"]
        TC["<b>teams-channel</b> · teams_channel/<br/>Agents SDK · valida JWT<br/>202 inmediato · turno en 2º plano"]
    end

    subgraph L2["2 · Orquestación"]
        API["<b>api</b> · agent/<br/>FastAPI + LangGraph<br/>JWT de usuario o token de servicio"]
    end

    subgraph L3["3 · Conocimiento y herramientas"]
        RAG["<b>rag-api</b>"]
        MCP["<b>mcp-server</b>"]
        WRK["<b>rag-ingest-worker</b>"]
    end

    subgraph L4["4 · Datos"]
        SB[("Supabase<br/>pgvector · Auth · chats · memoria<br/>channel_identities · channel_conversations")]
        S3[("S3")]
    end

    U -- "HTTPS :443" --> WEB
    BS -- "POST /teams/messages" --> WEB
    WEB -- "/api" --> API
    WEB -- "/teams" --> TC
    TC -- "token de servicio +<br/>X-Channel-Principal" --> API
    TC -- "rol teams_channel" --> SB
    API --> RAG
    API -- MCP --> MCP
    API --> SB
    API --> S3
    RAG --> SB
    WRK --> S3
    WRK --> SB
```

### División de responsabilidades

| Capa | Responsabilidad | Componentes | Lo que no hace |
|---|---|---|---|
| 1 · Entrada | TLS y enrutamiento de `/`, `/api` y `/teams` | `web` (Caddy + Nuxt) | Sin lógica de negocio ni secretos |
| 1b · Canales | Traducir Teams ↔ agente: validar el JWT de Bot Service, responder `202`, transmitir la respuesta, armar citas y tarjetas, procesar comandos y feedback | `teams-channel` | No razona ni busca: todo lo pide al agente. No conoce el LLM ni el RAG |
| 2 · Orquestación | Autenticar usuarios web (JWT) y canales (token de servicio), mapear la identidad del canal a un usuario sombra y ejecutar el grafo | `api` | No recupera ni genera: se lo pide al RAG |
| 3 · Conocimiento | Recuperar, generar con citas validadas, indexar y consultar fuentes externas | `rag-api`, `rag-ingest-worker`, `mcp-server` | No expuestos a Internet |
| 4 · Datos | Vectores, usuarios, conversaciones, memoria, identidades de canal y mapa de conversaciones de Teams | Supabase, S3 | Sobreviven a la destrucción de la EC2 |
| 5 · Infraestructura | AWS: EC2, IP elástica, IAM y SSM. Azure: app de Entra ID, Azure Bot y canal de Teams | Terraform (`infra/main`, `infra/teams-bot`) | No conoce las aplicaciones |

### Nivel 3 · Componentes del canal Teams

`teams_channel/` sigue la misma **Clean Architecture + Hexagonal** que el resto de los servicios.

```mermaid
flowchart LR
    subgraph tc["Contenedor: teams-channel"]
        IN["<b>Entrada</b><br/>entrypoints/bot<br/>Agents SDK, dedupe 15 min,<br/>turnos en 2º plano, /teams/health"]
        APP["<b>Aplicación</b><br/>handle_message, comandos,<br/>feedback · puertos"]
        OUT["<b>Infraestructura</b><br/>cliente SSE del agente · TeamsReply<br/>(streaming, citas, tarjetas)<br/>mapa de conversaciones (Postgres)"]
        DOM["<b>Dominio</b><br/>numeración de citas del stream,<br/>tarjetas, mensajes"]
    end
    IN --> APP
    OUT -- implementa --> APP
    APP --> DOM
```

### Un turno desde Teams

```mermaid
sequenceDiagram
    participant T as Teams
    participant B as Azure Bot Service
    participant C as teams-channel
    participant A as api (agente)
    participant L as LangSmith
    T->>B: mensaje del usuario
    B->>C: POST /teams/messages + JWT
    C-->>B: 202 (antes de 15 s)
    C->>A: POST /api/chat (SSE) · token de servicio + identidad
    A-->>C: fases, tokens, citas y reporte
    C->>T: informativas → stream de texto → final con citas, etiqueta IA y tarjeta
    T->>C: 👍/👎 (message/submitAction)
    C->>A: POST /api/feedback
    A->>L: user_score sobre el run_id
```

El grafo LangGraph del turno es **idéntico** al de la v1: start, memory_load, planner, tools / result_check,
rag_augment, rag_generate, rag_live_ingest, memory_write y memory_archive. La traza en LangSmith lleva además el tag
`channel:teams`.

---

## Identidad, datos y observabilidad del canal

**Identidad.** El usuario de Teams no tiene cuenta en Supabase Auth. El agente crea un **usuario sombra** por
`teams:<tenant>:<aadObjectId>` (tabla `channel_identities`), con su propia memoria, estilo y conversaciones, igual que
un usuario web. El canal no puede hacerse pasar por usuarios web: su token de servicio solo admite identidades de
canal.

**Datos nuevos.**

| Tabla | Dueño | Para qué |
|---|---|---|
| `channel_identities` (migración 0008) | agente | Identidad del canal → usuario sombra |
| `channel_conversations` (migración 0009) | canal, rol `teams_channel` con permisos mínimos | Conversación de Teams → conversación del agente y `last_run_id` |

**Comandos en Teams.** `/tools` (capacidades y estado del MCP), `/perfil`, `/olvidar` (con confirmación), `/historial`
y `/nuevo`.

**Observabilidad.** El `run_id` de la tarjeta del turno, la traza de LangSmith y la fila de `channel_conversations`
coinciden. Los votos 👍/👎 se registran como `user_score` en esa traza.

---

## Ciclo de entrega

El pipeline es el de la v1, con estos cambios:

| Cambio | Detalle |
|---|---|
| CI | Lint y tests de `teams_channel`, imagen del canal, validación del paquete de la app de Teams y de `infra/teams-bot` |
| CD · secretos | `AGENT_SERVICE_TOKEN`, `TEAMS_BOT_CLIENT_SECRET` y `TEAMS_DATABASE_URL` (secrets), más `TEAMS_BOT_CLIENT_ID` y `TEAMS_BOT_TENANT_ID` (variables), se copian a SSM. Si un valor opcional está vacío, se **borra** de SSM para no dejar credenciales viejas |
| CD · health check | Espera a la web, `/api` y `/teams/health` |
| Azure | `infra/teams-bot` se aplica **a mano**, solo al crear el bot o al cambiar el endpoint. No hay Azure DevOps: todo el CI/CD sigue en GitHub Actions |

Flujo de ramas: `feature/teams-channel` → `develop` (CI) → `main` (CD).

---

## Estado de validación

| Área | Estado | Evidencia |
|---|---|---|
| Tests | Probado | 119 en verde en local (agent 39, rag 9, mcp 5, teams 66), sin red. El conector falso replica las reglas de Teams |
| Despliegue en AWS (v1) | Probado | Ver informe v1 |
| Canal en local sin Microsoft (nivel 1) | Probado | Microsoft 365 Agents Playground contra el stack en Docker |
| Registro en Azure por Terraform | Probado | App de Entra ID SingleTenant, secreto, Azure Bot F0 y canal de Teams creados |
| Teams real contra Docker local (nivel 2) | Probado | Dev Tunnels → `teams-channel`. App cargada como app personalizada en el tenant |
| Streaming, citas nativas y etiqueta IA | Probado | 19 envíos por turno, final aceptado sin 403, hover de citas con título, año y origen, insignia "AI agent" |
| Tarjeta del reporte del turno | Probado | Rondas, herramientas, evidencias, *refine & retry*, citas y `run_id` |
| Feedback 👍/👎 → LangSmith | Probado | `POST /api/feedback` 204 y `user_score` con `session_id` y `trace_id` |
| `/tools`, `/perfil`, `/olvidar` | Probado | MCP 🟢 conectado. El borrado de memoria se confirmó con `/perfil` |
| `/historial`, `/nuevo` | Tests | Cubiertos por los tests de integración; no se ejecutaron en Teams real |
| Canal Teams en AWS (nivel 3) | Sin validar | Listo para desplegar; pendientes los pasos previos al merge |
| Workflow `destroy` | Sin validar | Igual que en la v1 |

### Incidencias y aprendizajes de la integración

| Problema | Causa | Solución |
|---|---|---|
| Teams reintentaba los mensajes y se duplicaban respuestas | Un turno tarda más que el límite de 15 s de Teams | `202` inmediato, turno en segundo plano y deduplicación por id de actividad durante 15 minutos |
| `Connector is closed` en el turno en segundo plano | El SDK cierra su cliente HTTP al terminar el request original | El turno usa `continue_conversation_with_claims`, que crea su propio conector |
| Teams rechazó el paquete de la app | Con manifiesto ≥ 1.25 y scope `team`, debe declararse `supportsChannelFeatures: tier1` | Campo agregado y test de regresión |
| `403 ContentStreamNotAllowed` al cerrar el stream: llegaba el texto sin citas ni tarjeta | El cierre reescribía el texto ya transmitido; Teams exige que el final lo contenga tal cual | El stream nunca se reescribe y las citas usan la numeración transmitida. El conector falso de los tests ahora responde 403 como Teams |
| Aviso de LangSmith por feedback sin `session_id` | LangSmith ≥ 0.16 exige el proyecto en el feedback | El adaptador resuelve el id del proyecto y envía `session_id` y `trace_id` |
| La opción de cargar apps no aparecía en el Admin Center | Esa opción está en el **cliente** de Teams. El Admin Center migraba a la administración unificada | Directivas del tenant verificadas por PowerShell; carga desde el cliente |

**Lección principal:** un doble de pruebas que acepta todo oculta las reglas del servicio real. Los fakes deben
replicar las restricciones del proveedor.

---

## Seguridad, costes y operación

### Seguridad

Se mantiene todo lo de la v1: OIDC sin claves de AWS, sin SSH, servicios internos sin puertos públicos, secretos en
GitHub y SSM, RLS, contenedores sin root e IMDSv2. Se agrega:

- **Autenticación del canal entrante:** cada `POST /teams/messages` trae un JWT firmado por Bot Service que el SDK
  valida. Las llamadas sin token reciben `401`. El modo anónimo existe **solo** para el Playground local y nunca se
  configura en la nube.
- **App de Entra ID SingleTenant** sin permisos de API: solo sirve para la identidad del bot. Su secreto rota cada
  365 días por Terraform, con 30 días de margen.
- **Canal → agente con token de servicio** por la red interna de Docker. El token solo permite actuar como identidades
  de canal.
- **Mínimo privilegio:** `teams-channel` recibe en el compose solo sus variables, no el `.env` completo. En la base usa
  un rol propio (`teams_channel`) limitado a su tabla.
- **Superficie expuesta:** en local, el túnel publica solo el puerto del bot (`127.0.0.1:3978`), no la web ni `/api`.
- **Datos del usuario de Teams:** `/olvidar` borra su perfil y sus recuerdos, igual que en la web.

### Costes

| Concepto | Estimación |
|---|---|
| AWS (EC2, IP, disco, S3, SSM) | Sin cambios respecto de la v1: unos 35 USD/mes con la EC2 encendida todo el mes |
| Azure Bot Service, plan F0 | 0 USD. Teams es un canal estándar, sin cargo por mensaje |
| App de Entra ID | 0 USD |
| Microsoft 365 | El tenant ya existente. No se compraron licencias para el bot |
| OpenAI | Variable según el uso. Los usuarios de Teams comparten el rate limit por usuario |

### Operación

Además de lo descrito en la v1:

- **Cambiar adónde apunta el bot** (túnel local ↔ EC2): editar `messaging_endpoint` en `infra/teams-bot` y aplicar
  `terraform apply`. El plan debe mostrar un solo cambio.
- **Publicar una nueva versión de la app:** `teams_channel/scripts/package_app.py` con el mismo `TEAMS_APP_ID` y una
  versión mayor. Luego, *Actualizar* en Teams.
- **Salud del canal:** `/teams/health` informa si hay credenciales, si hay token de servicio, el almacén de
  conversaciones y los turnos en curso.
- **Rotación:** el secreto del bot rota con Terraform. Después hay que actualizar el secret de GitHub y redesplegar.

---

## Limitaciones y próximos pasos

**Limitaciones aceptadas**

- Las de la v1: una sola EC2, build en la instancia, límite de certificados de `sslip.io`, `AdministratorAccess` en el
  rol de deploy y migraciones manuales.
- Un turno en curso se pierde si la EC2 se reemplaza. No hay cola ni checkpointer.
- En una misma respuesta aparecen dos filas de 👍/👎 (en el texto y en la tarjeta). Ambas registran el voto sobre el
  mismo `run_id`.
- Las reacciones con emoji de Teams no se toman como feedback.
- El `terraform state` de `infra/teams-bot` es local, en el equipo del operador.

**Pendiente inmediato (nivel 3)**

1. Aplicar las migraciones 0008 y 0009 en Supabase cloud y dar contraseña al rol `teams_channel`.
2. Cargar en GitHub los secrets y variables de Teams, con un token de servicio nuevo para producción.
3. Apuntar el bot a `https://<ip>.sslip.io/teams/messages` y hacer el merge a `main`.
4. Generar el paquete de producción (versión 1.0.1), actualizar la app en Teams y repetir la lista de verificación,
   incluidos `/historial` y `/nuevo`.

**Evolución prevista**

1. Lo previsto en la v1: ECS Fargate, checkpointer en Postgres, evaluaciones en CI y promoción del conocimiento de
   sesión.
2. Llevar el state de `infra/teams-bot` a un backend remoto y aplicarlo desde el pipeline.
3. Publicar la app en el catálogo de la organización con aprobación del administrador.
4. Visión de plataforma (bitácora a futuro, sin compromiso): plano de control con RBAC/ABAC, runtime de agentes con
   Dapr y KEDA, gateway MCP y RAG con permisos. Ver [future-platform](../adr/future-platform.md).

---

## Documentación del proyecto

| Documento | Contenido |
|---|---|
| [README](../../README.md) | Qué hace, puesta en marcha, configuración, despliegue y canal Teams (§12) |
| [Informe v1](informe-ejecutivo.md) | El MVP antes de la integración con Teams |
| [ADR-0001](../adr/0001-arquitectura-mvp-agentic-rag.md) | Arquitectura del MVP |
| [ADR-0002](../adr/0002-integracion-microsoft-teams.md) | Decisión e implementación de la integración con Teams |
| [Bitácora de la integración](../teams-integracion-paso-a-paso.md) | Paso a paso: secretos, Entra ID, Azure, tenant, niveles 0 a 3 e incidentes |
| [Guía del día D](../teams-dia-d.md) | Checklist operativo para el paso a producción |
| [future-platform](../adr/future-platform.md) | Visión de plataforma a futuro |
| [`infra/teams-bot/`](../../infra/teams-bot/) | Terraform de Azure: Entra ID, Azure Bot y canal de Teams |
| [`teams_channel/`](../../teams_channel/) | Código del canal y paquete de la app |

Este informe no incluye ningún valor secreto.
