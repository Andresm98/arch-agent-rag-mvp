variable "tenant_id" {
  description = "Tenant de Entra ID (M365) donde viven el bot y los usuarios de Teams (single-tenant)"
  type        = string
}

variable "subscription_id" {
  description = "Suscripción de Azure DENTRO de ese tenant (solo aloja el registro del bot, no cómputo)"
  type        = string
}

variable "messaging_endpoint" {
  description = "URL pública HTTPS del canal: https://<dominio del hosting>/teams/messages (hoy la EC2: <ip>.sslip.io)"
  type        = string
  validation {
    condition     = can(regex("^https://[^/]+/teams/messages$", var.messaging_endpoint))
    error_message = "Debe ser https://<dominio>/teams/messages (Caddy enruta /teams/* a teams-channel)."
  }
}

variable "project" {
  description = "Nombre del proyecto (etiquetas)"
  type        = string
  default     = "astro-agent"
}

variable "bot_name" {
  description = "Nombre del recurso Azure Bot (único global, minúsculas y guiones)"
  type        = string
  default     = "astro-agent-teams"
}

variable "bot_display_name" {
  description = "Nombre visible del bot y de la app registration"
  type        = string
  default     = "Astro Agent"
}

variable "resource_group_name" {
  description = "Resource group que contiene solo el registro del bot"
  type        = string
  default     = "rg-astro-agent-teams"
}

variable "location" {
  description = "Región del resource group (el bot en sí es 'global')"
  type        = string
  default     = "eastus"
}

variable "secret_rotation_days" {
  description = "Cada cuántos días se recrea el client secret (máximo permitido por Entra: 730)"
  type        = number
  default     = 365
  validation {
    condition     = var.secret_rotation_days >= 30 && var.secret_rotation_days <= 700
    error_message = "Entre 30 y 700 días (se suman 30 de margen y Entra permite 730 como máximo)."
  }
}
