terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
  # bucket se pasa con -backend-config="bucket=<tf_state_bucket>"
  backend "s3" {
    key          = "astro-agent/main.tfstate"
    region       = "us-east-1"
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region
  default_tags { tags = { Project = var.project } }
}

data "aws_caller_identity" "me" {}

locals {
  name       = var.project
  app_domain = var.app_domain != "" ? var.app_domain : "${replace(aws_eip.api.public_ip, ".", "-")}.sslip.io"
  account_id = data.aws_caller_identity.me.account_id
}
