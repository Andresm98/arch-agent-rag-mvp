variable "region" {
  type    = string
  default = "us-east-1"
}

variable "project" {
  type    = string
  default = "astro-agent"
}

variable "git_sha" {
  type        = string
  description = "Commit a desplegar. Cambiarlo reemplaza la EC2 (que construye las imágenes en ese commit)."
}

variable "repo_url" {
  type    = string
  default = "https://github.com/Andresm98/arch-agent-rag-mvp.git"
}

variable "supabase_anon_key" {
  type        = string
  description = "Anon key de Supabase (pública por diseño): se hornea en el front."
}

variable "openai_model" {
  type    = string
  default = "gpt-5.4-mini"
}

variable "docs_bucket" {
  type        = string
  description = "Bucket S3 existente con la base de conocimiento (variable DOCS_BUCKET de GitHub)."
}

variable "langsmith_project" {
  type        = string
  default     = "agentic-platform"
  description = "Proyecto de LangSmith donde llegan las trazas."
}

variable "instance_type" {
  type    = string
  default = "t3.medium" # construye 5 imágenes (incluido Nuxt) al arrancar
}

variable "app_domain" {
  type        = string
  default     = ""
  description = "Dominio de la app (front + /api). Vacío = <ip>.sslip.io (HTTPS sin dominio propio)."
}

variable "ssm_prefix" {
  type        = string
  default     = "/astro-agent"
  description = "Prefijo de los parámetros SSM con secretos (/astro-agent/*, los sincroniza el CD desde GitHub Secrets)."
}
