# Visión a futuro: plataforma de agentes, MCP y RAG gobernada

| Campo | Valor |
|---|---|
| **Estado** | **Bitácora a futuro · sin decisión ni implementación.** No cambia nada de lo construido (ADR-0001, ADR-0002) |
| **Fecha** | 2026-12-13 |
| **Origen** | Conversación de diseño al cerrar la integración con Microsoft Teams (ADR-0002) |
| **Relacionado** | [ADR-0001](0001-arquitectura-mvp-agentic-rag.md) · [ADR-0002](0002-integracion-microsoft-teams.md) |

> Este documento registra hacia dónde puede crecer la arquitectura. Si alguna parte se adopta, se escribirá su
> propio ADR con contexto, alternativas y consecuencias.

---

## 1. Idea

Pasar de **un agente con sus servicios** a una **plataforma de agentes**: varios runtimes especializados, para uso
de agentes y de humanos, gobernados por un **plano de control común**. Debe admitir MCP **remotos, locales e
híbridos**, agentes que escalen horizontalmente y un RAG compartido por todos.

```
                ┌──────────── PLANO DE CONTROL (transversal) ────────────┐
                │ Identidad (humanos + agentes) · Políticas RBAC/ABAC    │
                │ Registro/catálogo · Auditoría · Observabilidad · Costos│
                └────────────────────────────────────────────────────────┘
 Canales (web, Teams, Slack…)
      │
      ▼
 RUNTIME DE AGENTES ──► RUNTIME/GATEWAY MCP ──► MCP remotos · locales · híbridos
 (orquestador, planner,        │
  ReAct, workers)              └──► RUNTIME RAG (simple, híbrido, ontológico)
 Dapr + KEDA                         compartido por todos los agentes
```

---

## 2. Componentes

### 2.1 Plano de control: identidad y políticas (RBAC + ABAC)

- **RBAC**: qué puede hacer un rol. **ABAC**: en qué contexto (datos, hora, clasificación, tenant). Se resuelven
  con un motor de políticas (**OPA** o **Cedar**) evaluado en el gateway MCP y en el RAG.
- **Identidad delegada**: cuando un agente actúa en nombre de una persona, la herramienta debe saber "agente X en
  nombre de la usuaria Y". Se resuelve con *token exchange* (RFC 8693, *on-behalf-of*) y evita el **confused
  deputy** (el agente usando sus propios permisos, más amplios que los de la persona).
- **Identidades separadas**: *workload identity* para agentes y servicios; OIDC/Entra ID para personas.
- **Antecedente en el MVP**: el patrón *trusted subsystem* del ADR-0002 (token de servicio +
  `X-Channel-Principal`) es la versión mínima de esta capa.

### 2.2 Runtime de agentes (Dapr + KEDA)

- **Dapr**: Workflows (orquestación duradera, reintentos, compensaciones), Actors (un agente o una conversación por
  actor, con estado), pub/sub y estado gestionado. Existe además **Dapr Agents**, orientado a este caso.
- **KEDA**: escala los workers según el largo de la cola, y llega a cero cuando no hay carga.
- Orquestador, planner, ReAct y workers pasan a ser **tipos de agentes registrados** en el catálogo, no código fijo.
- **Antecedente en el MVP**: el turno en segundo plano de `teams_channel` vive en memoria del proceso
  (`BackgroundTurns`). En la plataforma sería un **mensaje en una cola** consumido por workers: escala
  horizontalmente y sobrevive a reinicios.

### 2.3 Runtime y gateway MCP (seguro, apto para gobierno)

- **Gateway único** para todos los MCP: autenticación OAuth 2.1 (como pide la especificación de MCP),
  **autorización por herramienta** (no solo por servidor), cuotas, auditoría inmutable de cada llamada y control del
  tráfico de salida.
- **Riesgos propios de MCP y mitigaciones**:
  - *Tool poisoning* (descripciones maliciosas): manifiestos firmados y versionados en el registro, lista blanca de
    servidores.
  - *Prompt injection* a través de lo que devuelven las herramientas: sanitización de salidas.
  - Herramientas de escritura: aprobación humana.
- **Modelo híbrido** (lo más difícil de gobernar, porque los MCP locales/stdio quedan fuera del perímetro):
  - Los **agentes** solo usan MCP **remotos**, gobernados por el gateway.
  - Las **personas** pueden usar MCP locales mediante un **conector local** que se registra en el gateway y hereda
    sus políticas.
  - Los MCP locales con código de terceros corren aislados (contenedor o sandbox).
- **Requisitos de gobierno**: mTLS entre servicios, residencia de datos, cifrado con claves propias y trazabilidad
  de punta a punta.
- **Antecedente en el MVP**: `mcp_server` detrás de un puerto del agente, con herramientas descubiertas en tiempo de
  ejecución (`list_tools()` → `/api/agent/capabilities` → `/tools` en Teams).

### 2.4 Runtime RAG compartido (simple, híbrido, ontológico)

- Un servicio con varias estrategias (vectorial, híbrida BM25 + vectores, grafo u ontología, reranking) expuestas
  como **una API o un MCP** que cualquier agente consume.
- **Condición no negociable: recuperación consciente de permisos.** Los permisos de cada documento viajan con el
  índice y se filtran **en la consulta** (ABAC). Sin eso, un RAG compartido filtra información entre equipos o
  niveles de clasificación.
- **Antecedente en el MVP**: `rag_service`, consumido hoy por el agente a través de un puerto.

### 2.5 Capacidades transversales adicionales

- **Registro o catálogo** de agentes, MCP, herramientas, índices RAG y prompts, con versiones, dueños y estado de
  aprobación. Es lo que hace gobernable el resto.
- **Evaluación continua**: conjuntos de evaluación por agente antes de promover versiones (LangSmith ya está en el
  MVP).
- **FinOps**: costo por agente, por equipo y por consulta, con cuotas.
- **Aprobaciones humanas** como capacidad de la plataforma, no de cada agente.

---

## 3. Qué tan preparada está la arquitectura actual

| Agregar… | Esfuerzo hoy | Por qué |
|---|---|---|
| Otro MCP | Bajo | Servicio nuevo + URL en el adaptador MCP; `/tools` lo descubre solo |
| Otra herramienta o RAG | Bajo | Adaptador nuevo detrás de un puerto (arquitectura hexagonal) |
| Otro canal (Slack, WhatsApp, M365 Copilot) | Bajo–medio | Copiar el patrón de `teams_channel/` (probado: Teams se integró sin tocar el núcleo del agente) |
| Otro agente | Medio | Las piezas están desacopladas, pero la coordinación entre agentes (enrutador, supervisor) es diseño nuevo |

**Lo demostrado** con la integración híbrida AWS + Azure (ADR-0002) es **portabilidad y extensibilidad**: Azure solo
registra el canal, AWS ejecuta todo, sin cambios de código.

**Lo que falta demostrar** es la **escalabilidad horizontal**: hoy todo corre en una sola EC2, sin autoescalado y con
2–4 min de caída por deploy. Acoplamientos aceptados a propósito en el MVP: todos los servicios comparten la misma
base Supabase (cada uno con sus tablas) y el turno en segundo plano del canal vive en memoria.

---

## 4. Orden sugerido (si se emprende)

1. **Identidad y políticas** (plano de control). Sin esto, escalar agentes solo multiplica el riesgo.
2. **Gateway MCP** gobernado.
3. **RAG con permisos** por documento.
4. **Runtime de agentes** con Dapr + KEDA (colas, workers, escalado horizontal).

No conviene construir los cuatro a la vez: cada paso se apoya en el anterior.
