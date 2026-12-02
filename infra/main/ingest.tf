# Base de conocimiento: bucket S3 EXISTENTE (compartido por local, CI y la EC2).
# No lo gestiona Terraform: así destruir/recrear la infraestructura nunca borra los documentos.
# El ingest-worker sincroniza el prefijo docs/ por ETag; ingest_rag.yml sube los archivos de muestra.

data "aws_s3_bucket" "docs" {
  bucket = var.docs_bucket
}
