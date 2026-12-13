# Registro del canal Microsoft Teams (ADR-0002 §12.4 · anillo 2: plataforma del canal).
#
# NO despliega cómputo: el bot corre donde corra el hosting (hoy la EC2 de AWS). Esto solo crea:
#   1) la identidad del bot en Entra ID (app registration single-tenant + secreto rotable)
#   2) el Azure Bot Service (F0, gratis) que le dice a Teams a qué URL HTTPS enviar los mensajes
#   3) el canal Teams habilitado
#
# Se aplica EN LOCAL (cambia muy poco): `terraform init && terraform apply`. Otro tenant = otro apply con otras
# variables. Su state es independiente de infra/main: destruir la EC2 nunca borra el registro del bot.
# El state contiene el client secret: guárdalo fuera del repo (*.tfstate ya está en .gitignore) o usa un backend
# remoto cifrado (bloque comentado abajo).

terraform {
  required_version = ">= 1.10"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.0" }
    azuread = { source = "hashicorp/azuread", version = "~> 3.0" }
    time    = { source = "hashicorp/time", version = "~> 0.12" }
  }
  # backend "azurerm" {
  #   resource_group_name  = "<rg-del-state>"
  #   storage_account_name = "<cuenta>"
  #   container_name       = "tfstate"
  #   key                  = "astro-agent/teams-bot.tfstate"
  # }
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
  tenant_id       = var.tenant_id
}

provider "azuread" {
  tenant_id = var.tenant_id
}

locals {
  tags = { project = var.project, adr = "0002", component = "teams-channel-registration" }
}

# ---------- 1) Identidad del bot (Entra ID, single-tenant) ----------

resource "azuread_application" "bot" {
  display_name     = var.bot_display_name
  sign_in_audience = "AzureADMyOrg" # single-tenant: Microsoft ya no permite bots multi-tenant nuevos
  notes            = "Identidad del bot de Teams de ${var.project} (ADR-0002). Gestionado por Terraform."
}

resource "azuread_service_principal" "bot" {
  client_id = azuread_application.bot.client_id
}

# El secreto se rota recreándolo cada `secret_rotation_days` (terraform apply después de esa fecha).
resource "time_rotating" "bot_secret" {
  rotation_days = var.secret_rotation_days
}

resource "azuread_application_password" "bot" {
  application_id = azuread_application.bot.id
  display_name   = "teams-channel (${var.project})"
  end_date       = timeadd(time_rotating.bot_secret.rotation_rfc3339, "720h") # 30 días de margen para rotar
  rotate_when_changed = {
    rotation = time_rotating.bot_secret.id
  }
}

# ---------- 2) Azure Bot Service (registro del canal) ----------

resource "azurerm_resource_group" "bot" {
  name     = var.resource_group_name
  location = var.location
  tags     = local.tags
}

resource "azurerm_bot_service_azure_bot" "bot" {
  name                    = var.bot_name
  resource_group_name     = azurerm_resource_group.bot.name
  location                = "global"
  sku                     = "F0" # gratis para canales estándar (Teams)
  display_name            = var.bot_display_name
  endpoint                = var.messaging_endpoint
  microsoft_app_id        = azuread_application.bot.client_id
  microsoft_app_type      = "SingleTenant"
  microsoft_app_tenant_id = var.tenant_id
  tags                    = local.tags
}

# ---------- 3) Canal Teams ----------

resource "azurerm_bot_channel_ms_teams" "teams" {
  bot_name            = azurerm_bot_service_azure_bot.bot.name
  location            = azurerm_bot_service_azure_bot.bot.location
  resource_group_name = azurerm_resource_group.bot.name
}
