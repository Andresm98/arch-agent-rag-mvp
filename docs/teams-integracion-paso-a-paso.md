# Integración con Microsoft Teams · bitácora paso a paso

Registro de **todo el proceso real** de integración del agente con Microsoft Teams, en el orden en que se hizo:
comandos, qué se creó, qué se verificó y qué problemas aparecieron. Sirve para repetir la integración en otro tenant
(p. ej. el de la organización) sin depender de nadie.

- Diseño y decisiones: [ADR-0002](adr/0002-integracion-microsoft-teams.md).
- Resumen operativo para el despliegue en la nube: [teams-dia-d.md](teams-dia-d.md).
- **Nunca** se escriben secretos en este documento. Los IDs de tenant y de suscripción van como `<marcador>`; sus
  valores reales salen de `terraform output` o del portal.

| Nivel | Qué valida | Estado |
|---|---|---|
| 0 · Tenant | Tenant M365 de prueba con Teams y apps personalizadas | ✅ 2026-12-12/13 |
| 1 · Local | Todo el flujo contra el agente real, sin Microsoft (conector falso + Agents Playground) | ✅ 2026-12-13 |
| 2 · Teams real → Docker local | Registro del bot en Azure, autenticación real y experiencia en Teams, vía Dev Tunnels | ✅ 2026-12-13 |
| 3 · Producción | El mismo bot apuntando a la EC2 (AWS), desplegado por el CD | ⏳ siguiente paso ([§3](#nivel-3--producción-aws)) |

**Índice**: [A. Arquitectura híbrida](#a-arquitectura-híbrida-aws--azure) ·
[B. Inventario de secretos](#b-inventario-de-secretos-y-configuración-sensible) ·
[C. Identidades y recursos de Microsoft](#c-identidades-y-recursos-de-microsoft-entra-id-azure-teams) ·
[D. Configuración de Teams](#d-configuración-de-teams-tenant-y-app) ·
[E. Azure DevOps (no se usa)](#e-azure-devops-decisión-no-se-usa) ·
[F. Archivos de configuración](#f-archivos-de-configuración-del-repositorio) ·
[G. Cambios de código](#g-cambios-de-código-de-la-integración) ·
[H. Herramientas locales](#h-herramientas-locales) · [Niveles 0–3](#nivel-0--tenant-de-microsoft-365) ·
[I. Operación](#i-operación-túnel-rotación-de-secretos-y-desmontaje) · [J. Revisión previa al push](#j-revisión-previa-al-push-2026-12-13)

---

## A. Arquitectura híbrida (AWS + Azure)

```
 Usuario en Teams
      │  (Microsoft 365 · tenant <tenant>.onmicrosoft.com)
      ▼
 Azure Bot Service ──────────────────────────────── AZURE (solo registro del canal)
   · Azure Bot "astro-agent-teams" (F0, global)      · Entra ID: app SingleTenant + secreto
   · Canal Microsoft Teams                            · Grupo de recursos rg-astro-agent-teams
      │  HTTPS POST /teams/messages + JWT firmado por Bot Service
      ▼
 Caddy (TLS) en la EC2 ───────────────────────────── AWS (todo el cómputo y los datos)
      ├─ /teams/*  → teams-channel:3978  (Agents SDK: valida el JWT, 202 inmediato, turno en 2º plano)
      │                  │  token de servicio + X-Channel-Principal (red interna de Docker)
      │                  ▼
      ├─ /api/*    → api:8000 (agente LangGraph) → rag-api · mcp-server · S3 · LangSmith
      └─ /         → web (Nuxt)
 Supabase (Postgres): channel_identities (agente) · channel_conversations (canal, rol teams_channel)
```

- **Azure solo registra el canal**: no ejecuta código ni guarda datos. Si mañana el hosting se mueve a Azure, cambia
  la URL del endpoint y el tipo de credencial (Managed Identity); el código no cambia (ADR-0002 §10).
- **AWS ejecuta todo**: la EC2 (IP elástica → dominio estable `<ip-con-guiones>.sslip.io`) corre los 6 contenedores
  detrás de Caddy, y GitHub Actions despliega (CI/CD sin cambios de proveedor).
- En **local (nivel 2)** el tramo AWS se reemplaza por Docker en el equipo + Microsoft Dev Tunnels:
  `Azure Bot → https://<id>-3978.<región>.devtunnels.ms/teams/messages → 127.0.0.1:3978 (teams-channel)`.

---

## B. Inventario de secretos y configuración sensible

Ningún secreto está en el repositorio. `.env`, `*.tfvars`, `*.tfstate`, `tfplan`, `.terraform/` y
`teams_channel/build/` están en `.gitignore`.

| Secreto / valor | Qué es | Cómo se genera | Dónde vive en local | Dónde vive en la nube | Rotación |
|---|---|---|---|---|---|
| `AGENT_SERVICE_TOKEN` | Token compartido entre `teams-channel` y el agente (patrón *trusted subsystem*) | `python -c "import secrets; print(secrets.token_urlsafe(32))"` | `.env` | GitHub Secret → SSM `/astro-agent/agent_service_token` → `.env` de la EC2 | Manual: cambiar el secreto y redesplegar (los dos servicios lo leen del mismo `.env`) |
| Client secret del bot | Credencial de la app de Entra ID con la que el bot obtiene tokens de Bot Service | `terraform apply` en `infra/teams-bot` (`azuread_application_password`) | `.env` → `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTSECRET` + `terraform.tfstate` (local, ignorado) | GitHub Secret `TEAMS_BOT_CLIENT_SECRET` → SSM `/astro-agent/teams_bot_client_secret` | `time_rotating` a 365 días (vence `client_secret_expires`, hoy **2028-01-12**): `terraform apply` genera uno nuevo → actualizar el secreto de GitHub → redesplegar |
| Contraseña del rol `teams_channel` | Login de Postgres de privilegios mínimos para `channel_conversations` | Se elige y se aplica con `alter role teams_channel with login password '…'`. Evitar `$` (Compose interpola el `.env`) y codificar `@ : /` en la URL | Dentro de `TEAMS_DATABASE_URL` en `.env` | GitHub Secret `TEAMS_DATABASE_URL` → SSM `/astro-agent/teams_database_url` | Manual: `alter role` + actualizar el secreto |
| `TEAMS_BOT_CLIENT_ID` | `client_id` de la app de Entra ID (= `botId` del manifiesto). **No es secreto** | `terraform output -raw client_id` | `.env` → `…__CLIENTID` | GitHub **Variable** → SSM `/astro-agent/teams_bot_client_id` | No rota |
| `TEAMS_BOT_TENANT_ID` | Tenant de Entra ID. **No es secreto** | `terraform output -raw tenant_id` | `.env` → `…__TENANTID` | GitHub **Variable** → SSM `/astro-agent/teams_bot_tenant_id` | No rota |
| `ANONYMOUS_ALLOWED` | Desactiva la validación JWT del SDK | — | Solo para Agents Playground (nivel 1). **Eliminado** en el nivel 2 | **Nunca** se define en la nube (no está en `user_data`) | — |
| Sesiones de las CLIs | `az login`, `devtunnel user login`, `Connect-MicrosoftTeams` | Inicio de sesión con código de dispositivo | Caché de cada CLI en el perfil del usuario | — | Expiran solas |

Flujo en la nube: **GitHub Secrets/Variables → (CD) → SSM Parameter Store `/astro-agent/*` (SecureString) → EC2
(rol IAM) → `.env` → contenedores**. Si falta alguno de los valores de Teams, el canal arranca **deshabilitado pero
sano** (`/teams/health` responde `teams_configured: false` y `/teams/messages` responde 503).

---

## C. Identidades y recursos de Microsoft (Entra ID, Azure, Teams)

Todo lo crea **Terraform** (`infra/teams-bot`), salvo el tenant, la suscripción y la carga de la app.

| Recurso | Nombre / valor | Detalles |
|---|---|---|
| Tenant de Microsoft 365 | `<tenant>.onmicrosoft.com` (`tenant_id` `<tenant-id>`) | Business Basic de prueba, cancelación programada el 12-ene-2027 |
| Suscripción de Azure | `Azure subscription 1` (`<subscription-id>`) | Prueba gratuita dentro del mismo tenant, rol Owner |
| **Entra ID · registro de app** | "Astro Agent" (`client_id` `d960eb2e-5f21-48fd-a537-cd5c5e05bc9f`) | `sign_in_audience = AzureADMyOrg` (**SingleTenant**: los bots multi-tenant nuevos ya no se permiten). **Sin permisos de API ni consentimiento de administrador**: el bot solo usa su identidad para Bot Service |
| Entra ID · service principal | de esa app | Necesario para que la app se autentique en el tenant |
| Entra ID · secreto | `azuread_application_password` | Rotación con `time_rotating` (365 días). El valor solo sale con `terraform output -raw client_secret` |
| Grupo de recursos | `rg-astro-agent-teams` (eastus) | Tags `project=astro-agent`, `adr=0002`, `component=teams-channel-registration` |
| **Azure Bot** | `astro-agent-teams` (location `global`, SKU **F0**) | `microsoft_app_type = SingleTenant`, `microsoft_app_id` = el `client_id`. Endpoint = `messaging_endpoint` (validado con regex `^https://[^/]+/teams/messages$`) |
| Canal de Teams | `azurerm_bot_channel_ms_teams` | Canal estándar: gratis con F0 |
| **App de Teams** | `TEAMS_APP_ID` `9be9b25e-599b-470e-a39e-43bef6ed9525`, versión `1.0.0` | Paquete `appPackage.zip` (manifiesto v1.31). Cargada como app personalizada por el administrador |

> Los IDs de app (`client_id`, `TEAMS_APP_ID`) no son secretos: viajan dentro del manifiesto que se sube a Teams.
> El **client secret** sí lo es, y solo vive en `terraform.tfstate` (local), el `.env` local y GitHub Secrets/SSM.

---

## D. Configuración de Teams (tenant y app)

No existe un archivo "teams.conf": la configuración de Teams está repartida entre el **tenant** (Admin Center) y el
**manifiesto de la app** (`teams_channel/appPackage/manifest.json`).

**Tenant (Teams Admin Center)**

| Ajuste | Dónde | Valor verificado (PowerShell `MicrosoftTeams` 8.1.0) |
|---|---|---|
| Carga de apps personalizadas | *Aplicaciones de Teams → Directivas de configuración → Global* → "Cargar aplicaciones personalizadas" | `Get-CsTeamsAppSetupPolicy` → `Global: AllowSideLoading = True` |
| Directiva del usuario | — | `TeamsAppSetupPolicy` vacío = usa la Global |
| Apps personalizadas en la organización | *Administrar aplicaciones → Actions → Configuración de la aplicación para toda la organización* | `Get-CsTeamsSettingsCustomApp` → `IsSideloadedAppsInteractionEnabled = True` |
| Permisos de apps (heredado) | — | `Global`: solo listas de bloqueo (nada bloqueado) |
| Administración unificada de apps | Aviso en *Administrar aplicaciones* (MC796790) | Migración en curso durante la prueba ("hasta 30 minutos"). No afecta a la carga de apps personalizadas |

**Manifiesto de la app**

| Campo | Valor | Por qué |
|---|---|---|
| `manifestVersion` | `1.31` | Última versión; validado contra los esquemas oficiales v1.25 y v1.31 |
| `id` | `${{TEAMS_APP_ID}}` | Identidad de la app. Se reutiliza en todas las versiones |
| `version` | `${{APP_VERSION}}` (por defecto `1.0.0`) | Se incrementa en cada carga nueva (nivel 3) |
| `bots[].botId` | `${{BOT_ID}}` = `client_id` de Entra ID | Une la app de Teams con el Azure Bot |
| `bots[].scopes` | `personal`, `team`, `groupChat` | En grupos y canales responde solo con @mención |
| `bots[].commandLists` | `tools`, `perfil`, `olvidar`, `nuevo`, `historial`, `grafo`, `ayuda` | "View prompts" en el chat; el móvil no muestra el bot sin `commandLists` |
| `validDomains` | `${{BOT_DOMAIN}}` | Dominio del hosting (túnel en el nivel 2, dominio de la EC2 en el nivel 3) |
| `supportsChannelFeatures` | `"tier1"` | **Obligatorio** con scope `team` y manifiesto ≥ 1.25 (si no, Teams rechaza el paquete) |
| `permissions` | `identity`, `messageTeamMembers` | — |
| Íconos | `color.png` 192×192 · `outline.png` 32×32 blanco sobre transparente | Verificados píxel a píxel |

---

## E. Azure DevOps (decisión: no se usa)

Se evaluó y se **descartó por ahora**. CI/CD sigue en **GitHub Actions**, que ya despliega en AWS. Azure solo aloja
el registro del canal (Entra ID + Azure Bot), que se gestiona con Terraform desde el equipo del administrador.
Motivos: todo el pipeline ya existe y funciona en GitHub; las imágenes son Docker agnósticas del proveedor; y
migrar el pipeline no aporta nada a la integración con Teams. Si en el futuro el hosting se mueve a Azure, la ruta
prevista es Azure Container Apps + Managed Identity, y opcionalmente Azure DevOps con Workload Identity Federation
(ADR-0002 §17). Ningún archivo del repo depende de Azure DevOps.

---

## F. Archivos de configuración del repositorio

| Archivo | Qué configura para Teams |
|---|---|
| `.env.example` | Bloque de Teams: `AGENT_SERVICE_TOKEN`, `TRUSTED_CHANNELS`, `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__*`, `TEAMS_DATABASE_URL`, `WEB_URL` (sin valores) |
| `docker-compose.yml` | Servicio `teams-channel` (imagen `./teams_channel`, `AGENT_URL=http://api:8000`, **sin puertos publicados**). **Mínimo privilegio**: sin `env_file`; recibe solo `AGENT_SERVICE_TOKEN`, `CONNECTIONS__*`, `TEAMS_DATABASE_URL` y `WEB_URL` (no ve `OPENAI_API_KEY` ni `SUPABASE_SERVICE_KEY`) |
| `docker-compose.devtunnel.yml` | **Solo local (nivel 2)**: publica `127.0.0.1:3978` para el túnel. No se usa en la nube |
| `frontend/Caddyfile` | `handle /teams/*` → `teams-channel:3978` (antes de `/api`). En `/api/*` borra `X-Channel-Principal` y `X-Channel-Display-Name` que vengan de afuera |
| `infra/teams-bot/*.tf` | Entra ID + Azure Bot + canal de Teams. `terraform.tfvars` (ignorado): `tenant_id`, `subscription_id`, `messaging_endpoint` |
| `infra/main/user_data.sh.tftpl` | Escribe en el `.env` de la EC2 los valores de Teams leídos de SSM. `ANONYMOUS_ALLOWED` nunca |
| `.github/workflows/ci.yml` | `teams_channel` en la matriz de lint/tests/imagen, validación de Terraform de `infra/teams-bot` y job `teams-app-package` |
| `.github/workflows/cd.yml` | Sincroniza los secretos de Teams a SSM (`put_optional`: si están vacíos en GitHub, los **borra** de SSM), construye la imagen y el health check incluye `/teams/health` |
| `teams_channel/appPackage/manifest.json` | Manifiesto de la app (ver §D) |
| `supabase/migrations/0008_*.sql`, `0009_*.sql` | `channel_identities` (agente, `service_role`) y `channel_conversations` (rol `teams_channel`, RLS) |

---

## G. Cambios de código de la integración

- **Servicio nuevo `teams_channel/`** (hexagonal: dominio, aplicación, infraestructura, entrypoint): M365 Agents
  SDK 1.10 + FastAPI. Streaming en 1:1, respuesta completa en grupos y canales con @mención, comandos, tarjetas
  adaptables 1.5, feedback, mapa de conversaciones en Postgres y guardarraíles de imports (ruff TID251).
  **66 tests.**
- Ajustes hechos durante las pruebas reales (detalle en cada nivel):
  `BackgroundTurns` + `continue_conversation_with_claims` (regla de los 15 s), descarte de reintentos, límites de
  citas e informativas, `supportsChannelFeatures: tier1`, stream que nunca se reescribe y citas con la numeración
  del stream, `_missing_hint`.
- **Agente**: `ServiceChannelAuth` (token de servicio + principal del canal), usuarios sombra
  (`channel_identities`), `GET /api/agent/capabilities`, `POST /api/feedback` → LangSmith (`user_score`, con
  `session_id` + `trace_id`), `channel` en la traza y `run_id` en el evento `done`. **39 tests.**
- **Infra/CI/CD**: ver §F.

---

## H. Herramientas locales

| Herramienta | Versión | Para qué |
|---|---|---|
| Docker Desktop | — | Stack completo en local |
| Terraform | 1.14.5 | `infra/teams-bot` |
| Azure CLI | 2.94.1 (`winget install Microsoft.AzureCLI`) | Credenciales de Terraform (`az login`) |
| Dev Tunnels CLI | 1.0.2214 (`winget install Microsoft.devtunnel`) | URL pública para el bot local (nivel 2) |
| Módulo PowerShell `MicrosoftTeams` | 8.1.0 (`Install-Module MicrosoftTeams -Scope CurrentUser`) | Verificar las directivas del tenant (solo lectura) |
| Node + `@microsoft/m365agentsplayground` | 0.2.31 (`npx`) | Prueba local sin Microsoft (nivel 1) |

---

## Nivel 0 · Tenant de Microsoft 365

1. **Tenant de prueba propio**: suscripción *Microsoft 365 Business Basic* (prueba) → tenant
   `<tenant>.onmicrosoft.com` con una cuenta de administrador global. Una cuenta personal o de la universidad no
   sirve: hace falta ser administrador del tenant para registrar apps y cargar apps personalizadas.
   - La renovación automática se desactivó: la suscripción queda con cancelación programada al terminar la prueba
     (en nuestro caso, **12-ene-2027**). Hasta entonces funciona con normalidad.
2. **Teams Admin Center → Aplicaciones de Teams**:
   - *Administrar aplicaciones → Actions → Configuración de la aplicación para toda la organización* → permitir apps
     personalizadas.
   - *Directivas de configuración → Global* → activar **"Cargar aplicaciones personalizadas"**.
   - Propagación: "unas horas" para la configuración de la organización y hasta 24 h para la directiva.
3. **Aviso "administración unificada de aplicaciones"** (GA nov-2026, MC796790): unifica qué apps están
   permitidas o bloqueadas y quién las tiene instaladas, entre el Teams Admin Center y *Aplicaciones integradas* del
   Microsoft 365 admin center. **No cambia** la carga de apps personalizadas, que sigue en el Teams Admin Center.
   Lo único que cambia es que las directivas de configuración ya no **instalan** apps.

---

## Nivel 1 · Prueba local de punta a punta (sin Microsoft)

**Objetivo**: comprobar que el canal, el agente, la base y el proxy funcionan juntos antes de tocar la nube.

### 1.1 Base de datos local

```bash
# Migraciones nuevas sobre Supabase local
supabase db push            # o aplicar 0008_channel_identities.sql y 0009_channel_conversations.sql
```

```sql
-- Rol de privilegios mínimos del canal (la contraseña NO va al repo)
alter role teams_channel with login password '<secreto-local>';
```

### 1.2 `.env` local (bloque de Teams)

| Variable | Valor en nivel 1 |
|---|---|
| `AGENT_SERVICE_TOKEN` | `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `TRUSTED_CHANNELS` | `teams` |
| `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__{CLIENTID,CLIENTSECRET,TENANTID}` | vacíos |
| `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__ANONYMOUS_ALLOWED` | `true` (**solo local**, sin credenciales) |
| `TEAMS_DATABASE_URL` | `postgresql://teams_channel:<secreto-local>@host.docker.internal:54322/postgres` |
| `WEB_URL` | `http://localhost` |

### 1.3 Levantar el stack

```bash
docker compose up -d --build
curl -s http://localhost/teams/health
# {"status":"ok","teams_configured":true,"agent_token_configured":true,"conversation_store":"postgres","turns_running":0}
```

### 1.4 Prueba automática con conector falso

Un script levanta en el host un conector falso (hace de Bot Service) y envía a `http://localhost/teams/messages`
una pregunta, `/tools`, `/perfil` y `/historial`. Resultado contra el **agente real**:

- POST respondido con `202` al instante. Unas 16 informativas por fase, streaming del texto y mensaje final con
  6 citas dentro de los límites de Teams, etiqueta IA, 👍/👎 y la tarjeta del reporte.
- Comandos: tarjeta adaptable en ~2,6 s cada uno.

### 1.5 Microsoft 365 Agents Playground

```bash
npx @microsoft/m365agentsplayground@0.2.31 -p 56150 \
  -e http://localhost/teams/messages -c msteams \
  --service-url http://host.docker.internal:56151/_connector --disable-telemetry
# + relay local :56151 → 127.0.0.1:56150 que reescribe Host=localhost (ver problemas)
```

Abrir `http://localhost:56150`: bienvenida, pregunta con streaming y citas, comandos y 👍/👎. ✅

### 1.6 Problemas encontrados en el nivel 1 y su solución

| Problema | Causa | Solución |
|---|---|---|
| El POST a `/teams/messages` tardaba 25–45 s | El turno del agente corría dentro del request. **Teams reintenta si no hay respuesta en 15 s** (duplicados) | `202` inmediato y turno en segundo plano (`BackgroundTurns`) + descarte de reintentos por id de actividad (ADR §8.3) |
| `Connector is closed` en el turno en segundo plano | El SDK cierra su cliente HTTP al terminar el request | El turno se abre con `adapter.continue_conversation_with_claims` (cliente propio, misma actividad → sigue siendo respuesta con streaming) |
| "Falta evidencia de Falta evidencia…" | El juez del agente redacta en lenguaje libre | `_missing_hint`: quita el prefijo y recorta a 80 caracteres |
| Playground responde `403 Invalid Host header` | Rechaza peticiones con `Host` ≠ localhost (desde Docker llega `host.docker.internal`) | Relay local que reescribe el encabezado. Solo para pruebas locales |
| `ConversationNotFound` en Playground | Quedaron dos instancias (56150 y 56999): el bot respondía a la que no tenía la conversación | Detener todo y levantar una sola con `-p 56150` |

---

## Nivel 2 · Teams real contra el Docker local (Dev Tunnels)

**Objetivo**: validar el registro del bot en Azure, la autenticación real y la experiencia en Teams sin desplegar.

### 2.1 Herramientas

```powershell
winget install --id Microsoft.AzureCLI -e      # 2.94.1
winget install --id Microsoft.devtunnel -e     # 1.0.2214
terraform -version                             # 1.14.5 (ya instalado)
```

Abrir una terminal nueva para que tome el PATH actualizado.

### 2.2 Suscripción de Azure en el mismo tenant

1. `portal.azure.com` con la cuenta de administrador del tenant. Verificar arriba a la derecha que el directorio sea
   el del tenant M365.
2. *Start with an Azure free trial* → teléfono + tarjeta (solo verificación).
3. *Subscriptions* → copiar el **Subscription ID**. Estado *Active*, rol *Owner*.

> El plan **F0** de Azure Bot no cobra los canales estándar (Teams incluido). La prueba gratuita dura 30 días; si
> al vencer no se actualiza a pago por uso, la suscripción se deshabilita y el bot deja de responder.

### 2.3 Iniciar sesión en las CLIs

```powershell
az login --tenant <tenant>.onmicrosoft.com --use-device-code
az account set --subscription <subscription-id>
devtunnel user login            # si no abre ventana, cae a código de dispositivo
```

> En Windows, sin ventana del navegador, ambas CLIs piden un **código de dispositivo**: abrir
> `https://login.microsoft.com/device` e ingresar el código que muestran.

### 2.4 Túnel persistente

```powershell
devtunnel create astro-teams --allow-anonymous
devtunnel port create astro-teams -p 3978 --protocol http
devtunnel host astro-teams
# Connect via browser: https://<id>-3978.<región>.devtunnels.ms   ← URL fija mientras exista el túnel
```

- La URL **solo aparece al hospedar** (`devtunnel show` no la muestra).
- `--allow-anonymous`: Bot Service no se autentica en Dev Tunnels. La protección la da el SDK validando el JWT de
  Bot Service en cada mensaje.
- El túnel vence a los 30 días sin uso.
- El túnel se apaga (Ctrl+C) hasta que el bot tenga credenciales reales y el modo anónimo esté apagado.

### 2.5 Registro del bot con Terraform

```bash
cd infra/teams-bot
cp terraform.tfvars.example terraform.tfvars   # ignorado por git
#   tenant_id          = "<tenant-id>"
#   subscription_id    = "<subscription-id>"
#   messaging_endpoint = "https://<id>-3978.<región>.devtunnels.ms/teams/messages"
terraform init
terraform plan -out=tfplan      # revisar: 7 recursos a crear, nada a modificar ni destruir
terraform apply tfplan
terraform output                # client_id, tenant_id, client_secret_expires, messaging_endpoint
```

Recursos creados:

| Recurso | Detalle |
|---|---|
| `azuread_application` + `azuread_service_principal` | Identidad del bot, **SingleTenant** |
| `azuread_application_password` + `time_rotating` | Secreto con rotación a 365 días (vence `client_secret_expires`) |
| `azurerm_resource_group` | `rg-astro-agent-teams` (eastus) |
| `azurerm_bot_service_azure_bot` | `astro-agent-teams`, SKU **F0**, endpoint del túnel |
| `azurerm_bot_channel_ms_teams` | Canal de Teams |

> **Incidente**: el primer `apply` se interrumpió a mitad de ejecución. Revisión con `terraform state list` +
> `az resource list`: solo se había creado `time_rotating` (local, sin efecto en Azure). Se volvió a planificar
> (6 recursos pendientes) y a aplicar sin problemas. **Regla**: ante un apply cortado, revisar el state y Azure
> antes de reintentar. No reutilizar un `tfplan` viejo.

### 2.6 Credenciales en el `.env` local

Se cargan los tres valores sin imprimir el secreto (`terraform output -raw client_secret` va directo al archivo) y
se **elimina** `ANONYMOUS_ALLOWED`:

```
CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTID=<terraform output -raw client_id>
CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTSECRET=<terraform output -raw client_secret>
CONNECTIONS__SERVICE_CONNECTION__SETTINGS__TENANTID=<terraform output -raw tenant_id>
```

> Desde aquí, Agents Playground en modo anónimo ya no funciona contra este bot. Es lo esperado.

### 2.7 Publicar solo el bot y encender el túnel

```bash
docker compose -f docker-compose.yml -f docker-compose.devtunnel.yml up -d teams-channel
# 3978/tcp -> 127.0.0.1:3978   (solo loopback; la web y /api no se exponen)
devtunnel host astro-teams
```

Verificación de seguridad a través del túnel:

| Petición | Resultado esperado | Obtenido |
|---|---|---|
| `GET /teams/health` | 200 | ✅ `teams_configured: true` |
| `POST /teams/messages` sin token | 401 | ✅ 401 |
| `POST /teams/messages` con token falso | 401 | ✅ 401 |
| `GET /` y `GET /api/health` | No expuestos | ✅ 404 |

### 2.8 Paquete de la app

```bash
TEAMS_APP_ID=9be9b25e-599b-470e-a39e-43bef6ed9525 \
BOT_ID=d960eb2e-5f21-48fd-a537-cd5c5e05bc9f \
BOT_DOMAIN=<id>-3978.<región>.devtunnels.ms \
python teams_channel/scripts/package_app.py     # → teams_channel/build/appPackage.zip (ignorado por git)
```

- **`TEAMS_APP_ID` es la identidad de la app en Teams**: se reutiliza en todas las versiones (en el nivel 3 solo
  cambian `version` y el dominio). No es un secreto: viaja en el manifiesto.
- `BOT_ID` = `client_id` de Terraform (también público en el manifiesto).
- Contenido verificado: `manifest.json` v1.31, `version 1.0.0`, `botId` correcto, `validDomains` con el dominio del
  túnel, scopes `personal`, `team` y `groupChat`, y los dos íconos.

### 2.9 Carga en Teams

**Verificar primero la configuración del tenant** (solo lectura, módulo oficial `MicrosoftTeams` 8.1.0):

```powershell
Install-Module MicrosoftTeams -Scope CurrentUser
Connect-MicrosoftTeams -UseDeviceAuthentication
Get-CsTeamsAppSetupPolicy | Select Identity, AllowSideLoading      # Global → AllowSideLoading = True
(Get-CsOnlineUser -Identity <admin@tenant>).TeamsAppSetupPolicy     # vacío = usa la Global
Get-CsTeamsSettingsCustomApp                                       # IsSideloadedAppsInteractionEnabled = True
```

Resultado (2026-12-13): `Global → AllowSideLoading = True`, el usuario usa la Global y
`IsSideloadedAppsInteractionEnabled = True`. **La configuración del tenant es correcta.**

> **Confusión frecuente**: la opción "Cargar una aplicación personalizada" **no está en el Teams Admin Center**,
> sino en el **cliente de Teams** (escritorio o `teams.microsoft.com`). En el Admin Center la opción equivalente es
> otra: *Administrar aplicaciones → Actions → Cargar nueva aplicación* (publica en el catálogo de la organización).
> Durante la migración a la administración unificada, el Admin Center muestra "Estamos configurando su nueva
> experiencia… hasta 30 minutos". Si el cliente no muestra la opción con la directiva ya en `True`, es caché:
> cerrar sesión y volver a entrar, o usar `teams.microsoft.com` en una ventana privada.

**Vía A · Carga de desarrollador (recomendada para el nivel 2):** en el cliente de Teams, **Aplicaciones →
Administrar sus aplicaciones → Cargar una aplicación → Cargar una aplicación personalizada** → `appPackage.zip` →
**Agregar**.

> **Incidente al cargar (2026-12-13)**: *"Your app package failed the validation · We couldn't parse the app
> manifest… Update your manifest to include `supportsChannelFeatures=tier1`"*. Con manifiesto ≥ 1.25 y scope
> `team`, Teams exige declarar que la app está lista para canales compartidos y privados. **Solución**: agregar
> `"supportsChannelFeatures": "tier1"` en la raíz de `appPackage/manifest.json`, validar contra el esquema oficial
> (v1.25 y v1.31 OK), agregar un test de regresión y regenerar el paquete con el **mismo** `TEAMS_APP_ID` (la carga
> fallida no crea la app, así que la versión 1.0.0 sigue libre). Ref.:
> https://learn.microsoft.com/en-us/microsoftteams/platform/build-apps-for-shared-private-channels

**Vía B · Catálogo de la organización (administrador):** Teams Admin Center → *Administrar aplicaciones → Actions →
Cargar nueva aplicación* → `appPackage.zip`. Visible para los usuarios en "unas horas".

**Primer mensaje real (2026-12-13, 06:11)**: la app se cargó con *Upload a custom app* y el chat 1:1 con
Astro Agent respondió a "Hablemos de gravedad cuántica de bucles" con la respuesta completa del agente real.
En los registros: `installationUpdate` y `conversationUpdate` con token válido de Bot Service (`202`) y el turno
contra `/api/chat` (`200`). Las IPs de origen eran de Microsoft (`52.112.x`/`52.123.x`), y los `401` previos eran
nuestras pruebas de seguridad.

> **Incidente: el cierre del stream falló** (`403 ContentStreamNotAllowed: "Request streamed content should contain
> the previously streamed content"`). El texto llegó, pero **sin** citas nativas, etiqueta IA, 👍/👎 ni tarjeta del
> reporte.
> **Causa**: al cerrar, el canal reemplazaba el texto transmitido por una versión "limpia": renumeraba las citas
> que el RAG había descartado y quitaba espacios antes de la puntuación. Teams exige que cada actualización y el
> mensaje final **contengan** exactamente lo ya transmitido.
> **Solución**: (1) el texto transmitido nunca se reescribe; (2) las citas se arman con la **misma numeración que
> salió en el stream** (`StreamingCitationNumberer.citations`). Una referencia que el RAG descartó conserva su
> posición con la cita "Referencia no verificada", en lugar de desplazar al resto. (3) El conector falso de los
> tests de integración ahora aplica la regla de Teams (responde 403 igual que Teams), con un test de regresión. Los
> 61 tests pasan.
> **Lección**: un conector falso que acepta todo oculta las reglas del servicio real. Hay que replicarlas.

Lista de verificación. Resultado tras la corrección del stream (2026-12-13, 06:19, pregunta sobre entrelazamiento cuántico):

- [x] App cargada (*Upload a custom app*), chat 1:1 abierto
- [x] Informativas por fase → streaming → mensaje final **aceptado** por Teams (19 envíos, sin 403)
- [x] Citas nativas `[n]`: al pasar el mouse muestran título, año, origen y referencia (p. ej. "2020 · openalex · 1907.03776")
- [x] Tarjeta **Reporte del turno**: 4 rondas del planner, 9 herramientas (`search_kb`, `search_ads` y `search_openalex` ×3), 45 evidencias, 1 refine & retry, 9 citas validadas, memoria de estilo actualizada, `run_id` y "Ver detalle"
- [x] Traza en LangSmith con el mismo `run_id`, tag `channel:teams` y metadata `channel` (planner → result_check → rag_augment → rag_generate → rag_live_ingest → memory_write → memory_archive)
- [x] Etiqueta de IA: insignia **"AI agent"** junto al nombre y aviso "AI-generated content may be incorrect" al pasar el mouse
- [x] Botones 👍/👎 del feedback del agente visibles al pie de la respuesta (debajo de la tarjeta)
- [x] Pulsar 👍/👎 → `message/submitAction` → `POST /api/feedback` (204) → `user_score` en LangSmith (06:28, dos votos registrados). **Ojo**: la reacción 👍 de Teams (menú de emojis) es otra cosa: llega como `messageReaction` y hoy no se procesa
- [x] `/tools`: tarjeta "Capacidades del agente" con las 4 herramientas (`search_kb` · rag, `search_openalex` · mcp_openalex, `search_ads` · mcp_ads, `recall_user` · memory), el servidor MCP `astro-mcp` 🟢 connected con sus 2 herramientas, y los modelos (planner gpt-5.4-mini · light gpt-5.4-nano)
- [x] "View prompts" muestra los comandos del manifiesto (`commandLists`)
- [x] `/olvidar`: tarjeta de confirmación → "Sí, borrar" → `DELETE /api/me/memory` (204), que borra `user_memories` y `user_profiles` del usuario sombra → "Listo: olvidé tu perfil de estilo y tus recuerdos"
- [x] `/perfil` después de `/olvidar`: perfil por defecto (nivel "intermedio", lo demás vacío), lo que confirma el borrado
- [ ] `/historial`, `/nuevo`: no se ejecutaron en esta sesión (cubiertos por los tests de integración; probarlos en el nivel 3)
- [x] Usuario sombra en `channel_identities` (`teams:<tenant real>:<aadObjectId>`) y conversación `a:…` en `channel_conversations` con `last_run_id` = el `run_id` de la tarjeta y de LangSmith

---

### 2.10 Observaciones y ajustes tras la prueba real

| Observación | Detalle | Acción |
|---|---|---|
| `LangSmithWarning: Creating feedback for a run without session_id is deprecated` | LangSmith ≥ 0.16 exige el proyecto (`session_id`) en el feedback; los despliegues SmithDB ya fallan sin él | `LangSmithFeedback` resuelve el id del proyecto una vez (`read_project`) y envía `session_id` + `trace_id` (= `run_id` raíz). Test agregado; 39 tests del agente pasan |
| Dos filas de 👍/👎 en una misma respuesta | Teams muestra el feedback en el texto y también en la tarjeta adjunta (misma actividad). Ambos votos se registran sobre el mismo `run_id` | Aceptado por ahora. Alternativa futura: mandar la tarjeta como mensaje aparte sin feedback |
| `No route found for activity type: installationUpdate / messageReaction` | Avisos del SDK por eventos que el bot no procesa (instalar la app, reacciones con emoji) | Inofensivo. Opcional: tomar 👍/👎 por reacción como feedback |

## Nivel 3 · Producción (AWS)

**Objetivo**: el mismo bot de Azure apuntando a la EC2. No se crea otro bot y no cambia ningún ID.

### 3.1 Base de datos (Supabase cloud)

1. Aplicar `0008_channel_identities.sql` y `0009_channel_conversations.sql` (igual que las migraciones anteriores).
2. En el SQL editor: `alter role teams_channel with login password '<secreto-fuerte>';`
3. `TEAMS_DATABASE_URL` = cadena del **pooler** con el usuario `teams_channel.<project-ref>` (el canal usa
   `statement_cache_size=0`, compatible con el pooler en modo transacción).

### 3.2 Apuntar el bot a la EC2

```bash
cd infra/teams-bot
# terraform.tfvars: messaging_endpoint = "https://<ip-con-guiones>.sslip.io/teams/messages"
#   (el dominio sale del resumen del CD o de `terraform output` en infra/main; la IP es elástica y no cambia)
terraform plan      # debe mostrar SOLO el cambio de endpoint del Azure Bot (1 a cambiar, 0 a crear/destruir)
terraform apply
```

> Desde ese momento, el túnel del nivel 2 deja de recibir mensajes. Para volver a probar en local, se repite el
> `apply` con la URL del túnel.

### 3.3 Secretos y variables de GitHub (*Settings → Secrets and variables → Actions*)

| Tipo | Nombre | Valor |
|---|---|---|
| Secret | `AGENT_SERVICE_TOKEN` | Uno **nuevo** para producción (no reutilizar el local) |
| Secret | `TEAMS_BOT_CLIENT_SECRET` | `terraform output -raw client_secret` |
| Secret | `TEAMS_DATABASE_URL` | §3.1 (opcional: sin él, el mapa de conversaciones queda en memoria) |
| Variable | `TEAMS_BOT_CLIENT_ID` | `terraform output -raw client_id` |
| Variable | `TEAMS_BOT_TENANT_ID` | `terraform output -raw tenant_id` |

### 3.4 Desplegar

1. **Antes del merge a `main`**: §3.1–§3.3 listos (en especial los secretos de GitHub).
2. Commit y PR `feature/teams-channel` → `develop` → `main`. El CI valida lint, tests, imágenes, Terraform y el
   paquete de la app. **El merge a `main` dispara el CD solo**: sincroniza los secretos a SSM, despliega la EC2 y
   espera a que respondan la web, `/api` y `/teams/health`. No hace falta "Run workflow". Cada deploy pide un
   certificado nuevo para el mismo dominio `sslip.io`, y Let's Encrypt permite 5 por semana.
3. Comprobar: `curl -s https://<dominio>/teams/health` → `teams_configured: true`, `conversation_store: postgres`.

### 3.5 Paquete de producción y actualización en Teams

```bash
TEAMS_APP_ID=9be9b25e-599b-470e-a39e-43bef6ed9525 \
BOT_ID=d960eb2e-5f21-48fd-a537-cd5c5e05bc9f \
BOT_DOMAIN=<ip-con-guiones>.sslip.io \
APP_VERSION=1.0.1 \
python teams_channel/scripts/package_app.py
```

En Teams: *Aplicaciones → Administrar sus aplicaciones → Astro Agent → Actualizar* (o volver a cargarla como app
personalizada). Mismo `TEAMS_APP_ID` y versión mayor que la anterior.

### 3.6 Verificación

Repetir la lista del nivel 2 (§2.9) contra la nube, más `/historial` y `/nuevo`.

### 3.7 Registro de ejecución (2026-12-13)

| Paso | Cómo se hizo | Resultado |
|---|---|---|
| §3.1 Migraciones | `supabase db query --linked -f supabase/migrations/000{8,9}_*.sql`. La CLI está vinculada al proyecto `astro-agent` y usa la Management API, sin contraseña de la base. Antes se confirmó que la 0007 ya estaba aplicada (columna `messages.report`) | `channel_identities`, `channel_conversations` y rol `teams_channel` creados |
| §3.1 Rol | Contraseña aleatoria de 64 caracteres hex aplicada con `alter role … with login password` desde un archivo temporal que se borra al terminar. No se guarda en ningún archivo local; solo queda en el secret de GitHub | Conexión por el pooler en modo transacción (`:6543`) con `statement_cache_size=0`: `channel_conversations` visible y `conversations` **denegada** (mínimo privilegio comprobado) |
| §3.3 GitHub | `gh secret set … --env production` y `gh variable set … --env production`, pasando los valores por stdin o desde `terraform output` sin imprimirlos. `AGENT_SERVICE_TOKEN` es nuevo (`openssl rand -hex 32`) | 3 secrets y 2 variables en el environment `production` |
| §3.2 Endpoint | `terraform plan`: 1 cambio, 0 altas y 0 bajas. Luego `apply`. Se ejecutó desde PowerShell porque Git Bash no encuentra `az` | El bot apunta a `https://52-3-205-67.sslip.io/teams/messages` |
| §3.5 Paquete | `package_app.py` con `APP_VERSION=1.0.1` y `BOT_DOMAIN=52-3-205-67.sslip.io` | `appPackage.zip` con `validDomains` de la EC2 y `tier1` |

> **Tropiezo al automatizar**: un script que usaba una variable llamada `TMP` hizo fallar a la CLI de Supabase
> (*"Failed to set cwd to temp dir"*). En Windows, `TMP` ya es una variable de entorno exportada, y al reasignarla
> la CLI tomó un archivo como su carpeta temporal. **Lección**: no reutilizar nombres de variables del sistema
> (`TMP`, `TEMP`, `PATH`, `HOME`) en scripts.

> Hasta el merge a `main`, la EC2 corre la versión anterior: `/teams/health` devuelve la página de Nuxt y los
> mensajes de Teams no tienen quién los atienda. Es esperado.

---

## I. Operación (túnel, rotación de secretos y desmontaje)

| Tarea | Comandos |
|---|---|
| Volver a probar en local con Teams real | `docker compose -f docker-compose.yml -f docker-compose.devtunnel.yml up -d teams-channel` + `devtunnel host astro-teams` + `terraform apply` con la URL del túnel |
| Ver qué recibe el bot | `docker compose logs -f teams-channel` (los `401` sin token son normales: ruido de internet o pruebas) |
| Rotar el client secret | `terraform apply -replace=time_rotating.bot_secret` en `infra/teams-bot` → actualizar `TEAMS_BOT_CLIENT_SECRET` (GitHub) y el `.env` local → redesplegar |
| Rotar `AGENT_SERVICE_TOKEN` | Nuevo valor en GitHub Secrets → redesplegar (el agente y el canal lo leen del mismo `.env`) |
| Pausar el canal en la nube | Borrar `TEAMS_BOT_CLIENT_ID` de GitHub y redesplegar → el CD lo borra de SSM → `teams_configured: false`, el resto de la app sigue igual |
| `CD → destroy` | Libera la IP elástica: al volver a desplegar cambia el dominio `<ip>.sslip.io` → repetir §3.2 (`terraform apply` del bot) y §3.5 (paquete con el nuevo `BOT_DOMAIN`) |
| Eliminar el túnel | `devtunnel delete astro-teams` (vence solo a los 30 días sin uso, el **12-ene-2027**) |
| Desmontar Azure | `terraform destroy` en `infra/teams-bot` (borra el Azure Bot, el canal, el grupo de recursos y la app de Entra ID) |
| Fechas a vigilar | Tenant M365 de prueba: **12-ene-2027** · prueba de Azure: 30 días desde el alta (actualizar a pago por uso; F0 sigue siendo gratis) · secreto del bot: rotar desde el **2027-12-13** (vence el **2028-01-12**, 30 días de margen) |

---

## J. Revisión previa al push (2026-12-13)

Un revisor independiente (subagente, solo lectura) verificó que la rama esté lista para subir a GitHub y desplegar.
**Bloqueantes: ninguno.**

**Verificado OK**: ningún secreto en los 80 archivos a subir (`.env`, `*.tfvars`, `*.tfstate`, `tfplan`,
`.terraform/` y `teams_channel/build/` ignorados) · ruff y tests de `agent` (39) y `teams_channel` · la imagen de
`teams_channel` se construye, sin credenciales queda sana (`teams_configured:false`, 503) y con credenciales responde
401 sin JWT · `terraform fmt` y `validate` en `bootstrap`, `main` y `teams-bot` · `docker compose config` (con y sin
el override del túnel) · `caddy validate` · los nombres de SSM coinciden entre `cd.yml`, IAM y `user_data` · la
regex del endpoint acepta el dominio `sslip.io` · enlaces relativos de la documentación sin errores.

**Corregido a partir de la revisión**

| Hallazgo | Corrección |
|---|---|
| Vaciar un secreto de Teams en GitHub no lo quitaba de SSM (la EC2 seguía usando el valor viejo) | `cd.yml`: `put_optional` **borra** el parámetro de SSM si el valor está vacío (solo los 5 de Teams; los secretos base nunca se borran) |
| Un deploy de más en el orden del día D (el merge a `main` ya dispara el CD) | Docs: cargar los secretos **antes** del merge y no lanzar "Run workflow" (límite de 5 certificados por semana de Let's Encrypt) |
| `teams-channel` recibía todos los secretos del `.env` (`OPENAI_API_KEY`, `SUPABASE_SERVICE_KEY`…) | `docker-compose.yml`: sin `env_file`, solo sus variables. Verificado en el contenedor: no ve secretos ajenos, sigue sano y responde 401 sin token |
| `APP_VERSION` sin validar | `package_app.py` exige semver (5 tests nuevos → **66 tests**) |
| Dos pools de Postgres si llegan dos turnos a la vez al arrancar | `PgConversationMap`: creación protegida con `asyncio.Lock` |
| ADR §14 decía `MICROSOFT_APP_ID` | Ahora dice `BOT_ID` |
| La guía generaba un `TEAMS_APP_ID` nuevo | Ahora usa primero el existente con `APP_VERSION=1.0.1` |
| `destroy` libera la IP elástica | Advertido en §I y en el README |

**Pendientes conocidos (después del MVP)**: `/teams/health` no comprueba la conexión a Postgres · `/api/feedback`
no verifica que el `run_id` sea del mismo usuario · sin lockfile para `microsoft-agents-*` (`>=1.10,<2`) · el
manifiesto enlaza `/privacidad` y `/terminos`, que la web aún no tiene (alcanza para una app personalizada, no para
la tienda) · `api` también recibe `CONNECTIONS__*` por su `env_file` · los IDs públicos de la app y el nombre del
tenant de prueba figuran en la documentación (no son secretos).
