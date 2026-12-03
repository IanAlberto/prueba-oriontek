#!/usr/bin/env bash
# empaqueta los reportes y los sube a OCI Object Storage
# se llama al final del pipeline y también cuando una etapa falla, para no perder las evidencias
# BUCKET_REPORTES es un parámetro del pipeline, se autentica con el Resource Principal (sin llaves)
set -euo pipefail

# igual que en el compose: si falta la variable se detiene con el mensaje
: "${BUCKET_REPORTES:?Falta BUCKET_REPORTES}"
: "${OCI_BUILD_RUN_ID:?Falta OCI_BUILD_RUN_ID (lo define OCI DevOps)}"

mkdir -p reportes
tar -czf reportes.tar.gz reportes

# cada ejecución queda en su propia carpeta: reportes/<fecha>/<id de ejecución>/
prefijo="reportes/$(date -u +%Y-%m-%d)/${OCI_BUILD_RUN_ID}"
oci os object bulk-upload \
  --auth resource_principal \
  --bucket-name "${BUCKET_REPORTES}" \
  --src-dir reportes \
  --object-prefix "${prefijo}/" \
  --overwrite

echo "Reportes publicados en oci://${BUCKET_REPORTES}/${prefijo}/"
