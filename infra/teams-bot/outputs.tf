# Valores para GitHub (Settings → Secrets and variables → Actions) y para el paquete de la app de Teams.

output "client_id" {
  description = "→ variable TEAMS_BOT_CLIENT_ID y BOT_ID del manifiesto"
  value       = azuread_application.bot.client_id
}

output "tenant_id" {
  description = "→ variable TEAMS_BOT_TENANT_ID"
  value       = var.tenant_id
}

output "client_secret" {
  description = "→ secreto TEAMS_BOT_CLIENT_SECRET (terraform output -raw client_secret)"
  value       = azuread_application_password.bot.value
  sensitive   = true
}

output "client_secret_expires" {
  description = "Vencimiento del secreto: rotar con terraform apply antes de esta fecha"
  value       = azuread_application_password.bot.end_date
}

output "messaging_endpoint" {
  value = azurerm_bot_service_azure_bot.bot.endpoint
}

output "bot_name" {
  value = azurerm_bot_service_azure_bot.bot.name
}
