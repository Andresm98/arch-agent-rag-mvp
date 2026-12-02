#!/usr/bin/env bash
# Sube a S3 los archivos de muestra de files_ingest/ que AÚN NO existan en el bucket.
# Si un archivo ya está en s3://<bucket>/<prefijo><nombre>, no se sube ni se sobrescribe.
# El ingest-worker los detecta en su siguiente ciclo y los indexa.
#
# Uso: scripts/upload_files_ingest.sh <bucket> [prefijo=docs/] [carpeta=files_ingest]
# Lo usa .github/workflows/ingest_rag.yml y sirve igual en local.
set -euo pipefail

BUCKET="${1:?Uso: $0 <bucket> [prefijo] [carpeta]}"
PREFIX="${2:-docs/}"
DIR="${3:-files_ingest}"

uploaded=0
skipped=0
for file in "$DIR"/*; do
  [ -f "$file" ] || continue
  key="${PREFIX}$(basename "$file")"
  if aws s3api head-object --bucket "$BUCKET" --key "$key" >/dev/null 2>&1; then
    echo "ya existe   s3://$BUCKET/$key  → no se sube"
    skipped=$((skipped + 1))
  else
    aws s3 cp "$file" "s3://$BUCKET/$key" --only-show-errors
    echo "subido      s3://$BUCKET/$key"
    uploaded=$((uploaded + 1))
  fi
done

echo "Resumen: $uploaded subidos, $skipped ya existían."
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  echo "### Ingesta RAG: $uploaded subidos, $skipped ya existían (s3://$BUCKET/$PREFIX)" >> "$GITHUB_STEP_SUMMARY"
fi
