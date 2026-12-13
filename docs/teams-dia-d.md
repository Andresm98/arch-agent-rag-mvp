# Activar el bot en Teams · "Día D"

Guía operativa del [ADR-0002](adr/0002-integracion-microsoft-teams.md) (el proceso real, paso a paso y con sus incidentes, está en [teams-integracion-paso-a-paso.md](teams-integracion-paso-a-paso.md)). Todo el código ya está desplegado. Activar
el bot solo requiere **configuración**: registro del canal en Azure, secretos en GitHub y la carga de la app en
Teams. Son unos 30 minutos.

> **Estado (2026-12-13)**: el bot **ya está registrado** en Azure (tenant de prueba) y probado en Teams real contra el
> stack local. En la nube no se crea otro: basta con el paso 2 cambiando solo `messaging_endpoint` (el plan debe
> mostrar **1 recurso a cambiar**, 0 a crear o destruir) y con volver a empaquetar la app con el **mismo**
> `TEAMS_APP_ID` (`9be9b25e-599b-470e-a39e-43bef6ed9525`) y una `APP_VERSION` mayor (p. ej. `1.0.1`). Detalle en la
> [bitácora, nivel 3](teams-integracion-paso-a-paso.md#nivel-3--producción-aws).

> Antes de empezar: en el **Teams Admin Center** debe estar activo "Cargar aplicaciones personalizadas" (directiva de
> configuración Global + configuración de toda la organización). Puede tardar hasta 24 h en aplicarse.
>
> **Administración unificada de aplicaciones** (aviso en *Administrar aplicaciones*, GA desde nov-2026, MC796790):
> unifica **qué apps están permitidas o bloqueadas y quién las tiene instaladas** entre el Teams Admin Center y
> *Aplicaciones integradas* del Microsoft 365 admin center. **No** cambia la carga de apps personalizadas: el permiso
> "Cargar aplicaciones personalizadas" sigue en *Aplicaciones de Teams → Directivas de configuración*, y la carga al
> catálogo sigue en *Administrar aplicaciones → Acciones → Cargar nueva aplicación*. Lo que ya no hacen las directivas
> de configuración es **instalar** apps a los usuarios.

## 0. Requisitos

| Qué | Dónde |
|---|---|
| Tenant M365 con Teams (cuenta de administrador) | p. ej. `admin@<tenant>.onmicrosoft.com` |
| Suscripción de Azure **dentro de ese mismo tenant** | `portal.azure.com` con la cuenta del tenant → Suscripciones |
| Azure CLI + Terraform ≥ 1.10 | en tu máquina |
| La app desplegada en la EC2 | URL del resumen del CD (`https://<ip>.sslip.io`) |

## Nivel 2 (opcional, recomendado): Teams real contra el stack local

Antes de desplegar, se prueba el registro del bot y la autenticación real con Teams contra el Docker local.
Microsoft Dev Tunnels expone **solo el bot** con una URL pública fija.

```bash
# 1. Túnel persistente (una vez). Bot Service no se autentica en Dev Tunnels: el túnel acepta conexiones anónimas
#    y la protección la da el SDK validando el JWT de Bot Service en cada mensaje.
devtunnel user login
devtunnel create astro-teams --allow-anonymous
devtunnel port create astro-teams -p 3978
devtunnel host astro-teams          # la URL solo aparece al hospedar: "Connect via browser: https://<id>-3978.<región>.devtunnels.ms"
                                    # (es fija mientras el túnel exista; vence a los 30 días sin uso). Ctrl+C hasta el paso 3

# 2. Registrar el bot (paso 2) con messaging_endpoint = https://<id>-3978.<región>.devtunnels.ms/teams/messages

# 3. .env local: CONNECTIONS__SERVICE_CONNECTION__SETTINGS__{CLIENTID,CLIENTSECRET,TENANTID} con los valores reales
#    y SIN ANONYMOUS_ALLOWED. Luego:
docker compose -f docker-compose.yml -f docker-compose.devtunnel.yml up -d teams-channel
devtunnel host astro-teams

# 4. Paquete (paso 4) con BOT_DOMAIN=<id>-3978.<región>.devtunnels.ms y carga en Teams.
```

Para pasar a la nube (nivel 3), basta con volver a correr `terraform apply` con el `messaging_endpoint` del dominio
real. El bot y sus IDs no cambian. Después se carga el paquete con una versión nueva y el dominio real.

## 1. Base de datos (una vez por ambiente)

Las migraciones `0008_channel_identities` y `0009_channel_conversations` se aplican como las demás. Después, en el
SQL editor de Supabase, activa el rol de privilegios mínimos del canal (la contraseña **no** va en el repo):

```sql
alter role teams_channel with login password '<secreto-fuerte>';
```

`TEAMS_DATABASE_URL` = cadena de conexión de Supabase con el usuario `teams_channel`. Con el pooler, el usuario
lleva el sufijo del proyecto: `teams_channel.<project-ref>`.

## 2. Registrar el bot (Terraform, en local)

```bash
az login --tenant <tenant-id>
cd infra/teams-bot
cp terraform.tfvars.example terraform.tfvars   # tenant_id, subscription_id, messaging_endpoint
terraform init
terraform apply
terraform output                     # client_id, tenant_id, client_secret_expires
terraform output -raw client_secret  # se copia una sola vez a GitHub
```

`messaging_endpoint` = `https://<dominio-de-la-app>/teams/messages` (la IP de la EC2 es elástica: el dominio
`<ip-con-guiones>.sslip.io` no cambia entre deploys, pero sí tras un `destroy`).

## 3. Secretos y variables en GitHub (Settings → Secrets and variables → Actions)

| Tipo | Nombre | Valor |
|---|---|---|
| Secret | `AGENT_SERVICE_TOKEN` | `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| Secret | `TEAMS_BOT_CLIENT_SECRET` | `terraform output -raw client_secret` |
| Secret | `TEAMS_DATABASE_URL` | Paso 1 (opcional: sin él, el mapa de conversaciones queda en memoria) |
| Variable | `TEAMS_BOT_CLIENT_ID` | `terraform output -raw client_id` |
| Variable | `TEAMS_BOT_TENANT_ID` | `terraform output -raw tenant_id` |

**Cárgalos ANTES del merge a `main`**: el merge dispara el CD solo (`on: push`), que lleva los valores a SSM, crea
la EC2 nueva (que los escribe en `.env`) y verifica también `/teams/health`. Si ya estaba desplegado, usa
**Actions → CD → Run workflow → deploy** una sola vez. Cada deploy pide un certificado nuevo para el mismo dominio
`sslip.io`, y Let's Encrypt permite 5 por semana.

> Vaciar uno de estos valores en GitHub y redesplegar lo **borra** de SSM (pausa el canal Teams). Los secretos
> base del MVP (OpenAI, Supabase…) no se borran nunca: si faltan, se omiten con un aviso.

## 4. Paquete de la app y carga en Teams

```bash
# App que YA existe en el tenant (caso actual): mismo id y versión mayor
TEAMS_APP_ID=9be9b25e-599b-470e-a39e-43bef6ed9525 \
BOT_ID=<client_id> \
BOT_DOMAIN=<dominio-de-la-app sin https://> \
APP_VERSION=1.0.1 \
python teams_channel/scripts/package_app.py      # → teams_channel/build/appPackage.zip
```

Solo para un tenant **nuevo** se genera otro id: `TEAMS_APP_ID=$(python -c "import uuid; print(uuid.uuid4())")`.
Guárdalo y reutilízalo en cada versión nueva del paquete (es la identidad de la app). `APP_VERSION` debe ser semver
(`MAYOR.MENOR.PARCHE`).
**Si la app ya existe en el tenant** (caso actual), usa su `TEAMS_APP_ID` y sube `APP_VERSION` (p. ej. `1.0.1`); en
Teams se actualiza la app existente en lugar de cargar otra.

En Teams: **Aplicaciones → Administrar sus aplicaciones → Cargar una aplicación → Cargar una aplicación
personalizada** → `appPackage.zip` → **Agregar**.

## 5. Verificación (criterio de "terminado" de F3)

- [ ] Chat 1:1: las fases aparecen como actualizaciones, la respuesta llega en streaming, con citas [n] y la
      etiqueta "Generado por IA".
- [ ] La tarjeta **Reporte del turno** se expande y muestra herramientas y reintentos.
- [ ] `/tools` muestra las herramientas del agente y el servidor MCP con su estado.
- [ ] 👍/👎 → feedback `user_score` en LangSmith sobre el run del turno (filtrable por `channel:teams`).
- [ ] `/nuevo`, `/historial` y `/perfil` responden.

## Problemas frecuentes

| Síntoma | Causa probable |
|---|---|
| No aparece "Cargar una aplicación personalizada" | La directiva de Teams aún no se aplicó (esperar) o falta habilitarla |
| El bot no responde y `/teams/health` dice `teams_configured: false` | Faltan `TEAMS_BOT_*` en GitHub o no se redesplegó |
| 401 en los logs de `teams-channel` | `TENANTID` o `CLIENTID` no coinciden con el registro del bot |
| El canal responde "no pude contactar al agente" | `AGENT_SERVICE_TOKEN` vacío o distinto entre `api` y `teams-channel` |
| Cambió la IP o el dominio de la EC2 | `terraform apply` en `infra/teams-bot` con el nuevo `messaging_endpoint` |

## Pasar al tenant de la organización

Se repiten los pasos 1 a 4 con el `tenant_id` y la suscripción de la organización. El código no cambia (ADR-0002 §10).
La carga del paso 4 la hace el administrador desde el **Teams Admin Center → Aplicaciones de Teams → Administrar
aplicaciones → Acciones → Cargar nueva aplicación** (catálogo de la organización, sin aprobación; visible para los
usuarios en unas horas). En un tenant con administración unificada, permitir o bloquear la app y asignar quién la
tiene instalada se puede hacer desde ese centro o desde *Aplicaciones integradas* del Microsoft 365 admin center: el
cambio se refleja en ambos.
