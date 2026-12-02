output "app_url" {
  description = "Front + API (/api) servidos por el mismo Caddy"
  value       = "https://${local.app_domain}"
}

output "docs_bucket" {
  value = data.aws_s3_bucket.docs.bucket
}

output "instance_id" {
  value = aws_instance.api.id
}
