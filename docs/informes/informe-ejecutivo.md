# Astro Agent

**Agentic RAG para analizar controversias de astrofísica**

Informe ejecutivo · Diciembre de 2026 · Repositorio [Andresm98/arch-agent-rag-mvp](https://github.com/Andresm98/arch-agent-rag-mvp)

---

## Resumen ejecutivo

El proyecto construye un **agente conversacional** que analiza temas científicos en disputa. El caso inicial es la
**tensión de Hubble**. Ante cada pregunta, el agente planifica, busca evidencia de **todas las posturas** en una base
de conocimiento propia y en fuentes científicas externas, **comprueba si la evidencia alcanza**, reintenta si falta y
responde **citando solo fuentes que existen**.

Además, **recuerda la conversación**, **aprende el estilo del usuario** y **aprende del dominio en vivo**: lo que
descubre en una conversación queda disponible para los siguientes turnos de esa misma conversación.

**Resultado:** un push a `main` prueba los servicios, sube la base de conocimiento a S3 y levanta en AWS una EC2 nueva
con el **mismo `docker-compose.yml` que se usa en local**, sin pasos manuales. El primer despliegue terminó en verde y
la aplicación respondió por HTTPS a los 4 minutos de crearse la instancia.

| 4 | 10 | 31 | ~5 min |
|:---:|:---:|:---:|:---:|
| servicios con una sola responsabilidad | nodos en el grafo LangGraph del agente | tests en verde en el pipeline | de push a la app respondiendo en AWS |

### Qué se ha demostrado

- **Agentic RAG real, no un RAG clásico:** el agente decide qué buscar, verifica si la evidencia cubre todas las
  posturas y, si no, reformula y reintenta una vez (*refine & retry*).
- **Respuestas con citas verificadas:** las referencias se validan contra la evidencia recuperada y las inventadas se
  descartan.
- **Aprendizaje en vivo sin contaminar la base curada:** lo descubierto se indexa con alcance de sesión y solo lo
  recupera esa conversación.
- **Paridad local ↔ AWS:** el mismo archivo de compose y las mismas imágenes en los dos entornos; solo cambia el `.env`.
- **Portabilidad del modelo:** OpenAI, NVIDIA y Bedrock están detrás del mismo puerto. Se cambia de proveedor solo con
  configuración.
- **Observabilidad de punta a punta:** cada pregunta es una sola traza en LangSmith que cruza agente y RAG, y la app
  muestra el grafo del agente ejecutándose en tiempo real.

### Puntos a tener en cuenta

- **No es alta disponibilidad:** corre en una sola EC2 que se reemplaza en cada despliegue, sin autoescalado y con
  algunos minutos sin servicio mientras arranca la nueva.
- **Latencia de 25 a 45 segundos por turno** cuando consulta fuentes externas. NASA ADS varía de menos de 1 s a más de
  10 s según la consulta.
- **La EC2 construye las imágenes al arrancar:** no hay registro de imágenes. Es más simple, pero cada despliegue
  repite el build.

---

## Arquitectura (modelo C4)

### Nivel 1 · Contexto

Quién usa el sistema y de qué servicios depende.

```mermaid
flowchart LR
    U["Usuario<br/><i>Pregunta desde el navegador</i>"]
    OP["Operador<br/><i>Push a main o deploy / destroy manual</i>"]
    SYS["<b>Astro Agent</b><br/>Agente que investiga controversias<br/>con evidencia citada"]
    GH["GitHub<br/><i>Código, CI/CD y secretos</i>"]
    AWS["AWS<br/><i>EC2, S3, SSM e IAM</i>"]
    SB["Supabase<br/><i>Postgres, pgvector y Auth</i>"]
    OAI["OpenAI<br/><i>LLM y embeddings</i>"]
    EXT["OpenAlex y NASA ADS<br/><i>Literatura científica</i>"]
    LS["LangSmith<br/><i>Trazas LLM</i>"]

    U -- HTTPS --> SYS
    OP --> GH
    GH -- "OIDC · Terraform" --> AWS
    AWS -- aloja --> SYS
    SYS -- "git clone del commit" --> GH
    SYS --> SB
    SYS --> OAI
    SYS --> EXT
    SYS -.-> LS
```

### Nivel 2 · Contenedores por capas

Cada capa tiene una responsabilidad única. Todo lo que está dentro de la EC2 se levanta con el mismo
`docker-compose.yml` que se usa en local.

```mermaid
flowchart TB
    U(("Usuario"))

    subgraph L1["1 · Entrada"]
        WEB["<b>web</b> · frontend/<br/>Caddy + Nuxt estático<br/>HTTPS automático y proxy de /api"]
    end

    subgraph L2["2 · Orquestación"]
        API["<b>api</b> · agent/<br/>FastAPI + grafo LangGraph<br/>auth, memoria, planner, Result Check"]
    end

    subgraph L3["3 · Conocimiento y herramientas"]
        RAG["<b>rag-api</b> · rag_service/<br/>Retrieval · Augmentation · Generation<br/>ingesta en vivo"]
        MCP["<b>mcp-server</b> · mcp_server/<br/>OpenAlex y NASA ADS por MCP"]
        WRK["<b>rag-ingest-worker</b> · rag_service/<br/>S3 docs/ → chunks → embeddings"]
    end

    subgraph L4["4 · Datos"]
        SB[("Supabase<br/>pgvector · Auth · chats · memoria")]
        S3[("S3<br/>docs/ · interactions/")]
    end

    subgraph L5["5 · Infraestructura"]
        INF["Terraform · EC2 efímera t3.medium<br/>Elastic IP · rol IAM · SSM · Session Manager"]
    end

    U -- "HTTPS :443" --> WEB
    WEB -- "/api" --> API
    API -- HTTP --> RAG
    API -- "MCP (HTTP)" --> MCP
    API --> SB
    API -- "archivo episódico" --> S3
    RAG --> SB
    WRK -- "sync por ETag" --> S3
    WRK --> SB
    INF -. aloja .-> L1 & L2 & L3
```

### División de responsabilidades

| Capa | Responsabilidad | Componentes | Lo que no hace |
|---|---|---|---|
| 1 · Entrada | Servir el front, terminar TLS y enrutar `/api` al agente | `web` (Caddy + Nuxt) | No tiene lógica de negocio ni secretos |
| 2 · Orquestación | Autenticar, limitar el gasto, decidir qué buscar, verificar la evidencia y gestionar la memoria del usuario | `api` (agente) | No recupera ni genera la respuesta: se lo pide al RAG |
| 3 · Conocimiento y herramientas | Recuperar, armar el prompt, generar con citas validadas, indexar y consultar fuentes externas | `rag-api`, `rag-ingest-worker`, `mcp-server` | No deciden cuándo la evidencia alcanza; no están expuestos a Internet |
| 4 · Datos | Persistir vectores, usuarios, conversaciones, memoria y el archivo de cada turno | Supabase, S3 | No contienen lógica; sobreviven a la destrucción de la EC2 |
| 5 · Infraestructura | Crear la EC2, su red, su rol IAM y la IP fija; leer los secretos al arrancar | Terraform, EC2, Elastic IP, SSM | No conoce las aplicaciones: solo clona el repo y ejecuta el compose |

### Nivel 3 · Componentes del agente

Los tres servicios Python siguen **Clean Architecture + Hexagonal**: los casos de uso dependen solo de puertos, y los
adaptadores (OpenAI, Supabase, cliente RAG, cliente MCP, S3, LangSmith) se pueden cambiar o reemplazar por fakes en
los tests.

```mermaid
flowchart LR
    subgraph agent["Contenedor: api (agent/)"]
        IN["<b>Entrada</b><br/>entrypoints/api<br/>FastAPI, JWT, rate limit, SSE"]
        APP["<b>Aplicación</b><br/>application/<br/>grafo LangGraph, casos de uso, prompts<br/>ports: contratos hacia fuera"]
        OUT["<b>Infraestructura</b><br/>infrastructure/<br/>llm · embeddings · persistence<br/>rag · search · archive · tracing"]
        DOM["<b>Dominio</b><br/>domain/<br/>modelos, sin dependencias"]
    end
    IN -- usa --> APP
    OUT -- implementa --> APP
    APP --> DOM
```

### El turno como grafo LangGraph

```mermaid
graph TD
    S([inicio]) --> start --> memory_load --> planner
    planner -. herramientas .-> tools
    planner -. verificar .-> result_check
    tools -. reintentar .-> planner
    result_check -. "refine & retry" .-> planner
    tools -. responder .-> rag_augment
    result_check -. responder .-> rag_augment
    rag_augment --> rag_generate --> rag_live_ingest --> memory_write --> memory_archive --> E([fin])
```

| Fase | Qué pasa | Servicio |
|---|---|---|
| Memoria | Carga el historial, el perfil de estilo y los recuerdos relevantes | agente |
| Planificación | El LLM elige herramientas en rondas paralelas: base de conocimiento, OpenAlex, NASA ADS, memoria | agente → RAG / MCP |
| Result Check | ¿La evidencia responde y cubre las posturas? Si no, reformula y reintenta una vez | agente |
| Augmentation y Generation | Arma el prompt con reglas, estilo, historial y evidencia; genera en streaming y valida citas | RAG |
| Aprendizaje | Indexa lo descubierto con alcance de sesión, actualiza el estilo del usuario y archiva el turno en S3 | RAG y agente |

---

## Modelo, datos y observabilidad

**Modelo.** OpenAI `gpt-5.4-mini` planifica y genera; `gpt-5.4-nano` hace el Result Check y extrae la memoria. Los
embeddings son `text-embedding-3-small` a 1024 dimensiones. NVIDIA y Claude en Bedrock están implementados como
adaptadores alternativos y se eligen con `LLM_PROVIDER`.

**Datos y memoria en capas.**

| Capa | Dónde | Para qué |
|---|---|---|
| De trabajo | Supabase `conversations`, `messages` | Historial y preguntas de seguimiento |
| Semántica | Supabase `user_profiles`, `user_memories` (vectores) | Personalizar cada respuesta |
| Episódica | S3 `interactions/<usuario>/<conversación>.json` | Auditoría, replay y datasets de evaluación |
| Conocimiento global | S3 `docs/` → pgvector `knowledge_*` | Base curada, sincronizada por ETag |
| Conocimiento de sesión | pgvector con alcance `session:<conversación>` | Lo aprendido en vivo, sin contaminar la base curada |

**Observabilidad.** Con `LANGSMITH_API_KEY`, cada pregunta es una traza que cruza agente y RAG, con cada nodo del
grafo, cada llamada al LLM (tokens y latencia) y las fases `rag.retrieve`, `rag.augment`, `rag.generate` y
`rag.ingest_live`. La pestaña **Arquitectura en vivo** de la app anima el grafo real mientras responde, y cada
respuesta guarda su informe de turno para consultarlo al reabrir la conversación.

---

## Ciclo de entrega

```mermaid
flowchart LR
    P["push a main"] --> T["Tests<br/>ruff + pytest<br/>por servicio"]
    T --> I["Ingest RAG<br/>files_ingest/ → S3<br/>solo lo que falta"]
    T --> S["GitHub Secrets<br/>→ SSM SecureString"]
    S --> TF["terraform apply<br/>EC2 nueva"]
    TF --> B["La EC2 clona el commit<br/>y ejecuta docker compose<br/>up --build"]
    B --> H["Health check<br/>/health y front<br/>por HTTPS"]
```

| Workflow | Se ejecuta | Qué hace |
|---|---|---|
| [`ci.yml`](../../.github/workflows/ci.yml) | Push a `develop`, pull requests hacia `develop`/`main`/`master` y manual | Lint, formato, tests e imagen por servicio; typecheck e imagen del front; valida el compose y Terraform |
| [`cd.yml`](../../.github/workflows/cd.yml) | Push a `main`/`master` y manual (`deploy` o `destroy`) | Tests, secretos a SSM, `terraform apply` y health check. `destroy` da de baja la EC2 y conserva Supabase y S3 |
| [`ingest_rag.yml`](../../.github/workflows/ingest_rag.yml) | Invocado por el CD y manual | Sube a S3 los documentos de muestra que aún no existen |

Un cambio que solo toca `docs/` o archivos Markdown de la raíz **no ejecuta** el CI ni el CD.

---

## Estado de validación

Solo se considera probado lo que tiene evidencia: una ejecución de GitHub Actions o el registro del
[README §11](../../README.md#11-estado-actual-y-limitaciones).

| Área | Estado | Evidencia |
|---|---|---|
| Tests y arquitectura de código | Probado | 31 tests en verde en el CD (agent 17, rag_service 9, mcp_server 5), con adaptadores falsos y sin red |
| CI | Probado | Lint, formato, tests, imágenes, compose y Terraform en verde en `develop` |
| Acceso de GitHub a AWS por OIDC | Probado | El CD asumió el rol de despliegue sin claves de AWS |
| Despliegue en AWS desde cero | Probado | CD en verde en 6 min 17 s: 8 recursos creados por Terraform y secretos sincronizados a SSM |
| App en AWS por HTTPS | Probado | `/health` y el front respondieron 200 en `<ip>.sslip.io`, unos 4 minutos después de crear la EC2 |
| Ingesta de la base de conocimiento | Probado | 1 documento subido a S3 y 4 omitidos porque ya existían |
| Stack completo en local | Probado | Los 5 contenedores con `docker compose up` |
| Chat multiturno, RAG en vivo y memoria | Probado en local | Conversaciones retomables, recuperación de lo aprendido en la sesión, perfil de estilo y archivo en S3 |
| Fuentes externas por MCP | Probado en local | OpenAlex y NASA ADS |
| Trazas distribuidas | Probado en local | Una traza por pregunta en LangSmith, agente → RAG |
| Turno completo en AWS | Sin validar | Falta registrar una conversación de extremo a extremo contra la instancia desplegada |
| Workflow `destroy` | Sin validar | Definido, todavía no ejecutado |

### Incidencias y aprendizajes

| Problema | Causa | Solución |
|---|---|---|
| GitHub no podía asumir el rol de AWS | GitHub emite ahora el *subject* OIDC en formato inmutable, con IDs numéricos de cuenta y repositorio | La política de confianza acepta el formato clásico y el inmutable |

---

## Seguridad, costes y operación

### Seguridad

- **Sin credenciales de larga duración en CI:** GitHub entra en AWS por **OIDC**, con un rol limitado a las ramas
  `main`/`master` y al environment `production`.
- **Sin SSH:** el acceso a la EC2 es por **Session Manager**. Solo están abiertos los puertos 80 y 443, hacia Caddy.
- **Servicios internos no expuestos:** `rag-api` y `mcp-server` no publican puertos; solo el agente los consume.
- **Secretos fuera de Git y de las imágenes:** viven en **GitHub Secrets**; el CD los copia a **SSM Parameter Store**
  como `SecureString` y la EC2 los vuelca a un `.env` con permisos `600` al arrancar.
- **Control de gasto en el LLM:** la API exige un JWT de **Supabase Auth** y limita a 10 consultas por minuto por
  usuario (HTTP 429 al superarlo).
- **Datos por usuario:** Row Level Security en Supabase; el usuario puede ver y borrar lo que el agente aprendió de él.
- **Contenedores sin root** y metadatos de instancia con **IMDSv2 obligatorio**.

### Costes

Estimación mensual con precios on-demand de `us-east-1`, sin contrastar todavía con una factura.

| Concepto | Estimación |
|---|---|
| EC2 `t3.medium` encendida todo el mes | Unos 30 USD (unos 0,04 USD por hora) |
| IP pública (Elastic IP) | Unos 3,6 USD |
| Disco gp3 de 20 GB | Unos 1,6 USD |
| S3, SSM y estado de Terraform | Céntimos |
| Supabase, LangSmith y GitHub Actions | 0 en los planes gratuitos, dentro de sus límites |
| OpenAI | Variable según el uso; acotado por el rate limit por usuario |

Con `destroy` se apaga todo lo facturable de la EC2; Supabase y S3 se conservan.

### Operación

- **Desplegar:** push a `main`, o *Actions → CD → Run workflow → deploy*. Cada despliegue crea una EC2 nueva y retira
  la anterior; la Elastic IP mantiene la misma URL.
- **Apagar:** *Actions → CD → Run workflow → destroy*.
- **Ver el arranque:** Session Manager → `sudo cat /var/log/astro-bootstrap.log`.
- **Logs:** `cd /opt/astro && sudo docker compose logs -f`, con los mismos servicios y comandos que en local.
- **Añadir conocimiento:** subir documentos a `s3://<DOCS_BUCKET>/docs/`; el worker los indexa en su siguiente ciclo.

---

## Limitaciones y próximos pasos

**Limitaciones aceptadas en el MVP**

- Una sola EC2, sin autoescalado y con minutos sin servicio en cada despliegue.
- Cada despliegue reconstruye las 5 imágenes en la EC2.
- Cada EC2 nueva pide un certificado TLS para `sslip.io`. Let's Encrypt limita a 5 idénticos por semana; con un
  dominio propio desaparece el problema.
- El rol de despliegue de GitHub tiene `AdministratorAccess` por simplicidad.
- Dependencia de servicios gestionados externos: Supabase, OpenAI y LangSmith.
- Las migraciones de Supabase se aplican a mano; no forman parte del pipeline.

**Pendiente inmediato**

1. Registrar una conversación completa contra la instancia de AWS, con su traza en LangSmith.
2. Probar el workflow `destroy` y volver a desplegar desde cero.
3. Actualizar las acciones de GitHub que todavía usan Node.js 20, que GitHub ya marca como obsoleto.

**Evolución prevista**

1. De EC2 + compose a ECS Fargate, con imágenes construidas en CI.
2. Checkpointer de LangGraph en Postgres para reanudar turnos y añadir *human-in-the-loop*.
3. Evaluaciones automáticas en CI a partir de `interactions/`, con datasets de LangSmith.
4. Promoción curada del conocimiento de sesión a la base global.
5. Reducir los permisos del rol de despliegue al mínimo necesario.

---

## Documentación del proyecto

| Documento | Contenido |
|---|---|
| [README](../../README.md) | Qué hace, puesta en marcha local, configuración y despliegue |
| [ADR-0001](../adr/0001-arquitectura-mvp-agentic-rag.md) | Decisiones de arquitectura y su justificación |
| [`.env.example`](../../.env.example) | Todas las variables de configuración |
| [`supabase/migrations/`](../../supabase/migrations/) | Esquema de datos, vectores y RLS |
| [`infra/`](../../infra/) | Terraform: `bootstrap/` (una vez) y `main/` (cada despliegue) |

Este informe no incluye ningún valor secreto.
