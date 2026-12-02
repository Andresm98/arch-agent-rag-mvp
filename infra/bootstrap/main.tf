# Se aplica UNA vez, a mano, con credenciales de administrador:
#   terraform -chdir=infra/bootstrap init
#   terraform -chdir=infra/bootstrap apply -var github_repo=<owner>/<repo>
# Crea lo que el CD necesita antes de existir: bucket de estado de Terraform y rol OIDC (sin ECR:
# la EC2 construye las imágenes desde el repo).

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "project" {
  type    = string
  default = "astro-agent"
}

variable "github_repo" {
  type        = string
  description = "owner/repo de GitHub autorizado a desplegar"
}

provider "aws" {
  region = var.region
  default_tags { tags = { Project = var.project } }
}

data "aws_caller_identity" "me" {}

# ---------- Estado de Terraform ----------
resource "aws_s3_bucket" "tfstate" {
  bucket = "${var.project}-tfstate-${data.aws_caller_identity.me.account_id}"
}

resource "aws_s3_bucket_versioning" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_public_access_block" "tfstate" {
  bucket                  = aws_s3_bucket.tfstate.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# ---------- GitHub OIDC ----------
# El proveedor OIDC de GitHub es único por cuenta AWS: se reutiliza si ya existe (otros proyectos lo usan).
data "aws_iam_openid_connect_provider" "github" {
  url = "https://token.actions.githubusercontent.com"
}

resource "aws_iam_role" "github_deploy" {
  name = "${var.project}-github-deploy"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = data.aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = { "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com" }
        # Jobs sin environment usan el sub de la rama; jobs con `environment: production`, el del environment.
        # GitHub puede emitir el `sub` clásico (repo:owner/repo:...) o el inmutable con IDs numéricos
        # (repo:owner@<id>/repo@<id>:...): se aceptan ambos.
        StringLike = { "token.actions.githubusercontent.com:sub" = flatten([
          for prefix in [
            "repo:${var.github_repo}",
            "repo:${split("/", var.github_repo)[0]}@*/${split("/", var.github_repo)[1]}@*",
            ] : [
            "${prefix}:ref:refs/heads/main",
            "${prefix}:ref:refs/heads/master",
            "${prefix}:environment:production",
          ]
        ]) }
      }
    }]
  })
}

# MVP: permisos amplios para que Terraform cree EC2, IAM y S3.
# Endurecer antes de producción (ver ADR-0001 §9).
resource "aws_iam_role_policy_attachment" "github_deploy_admin" {
  role       = aws_iam_role.github_deploy.name
  policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
}

output "tf_state_bucket" { value = aws_s3_bucket.tfstate.bucket }
output "github_deploy_role_arn" { value = aws_iam_role.github_deploy.arn }
