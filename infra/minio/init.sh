#!/bin/sh
# 创建数据湖桶并收紧访问策略（幂等）
set -eu

ALIAS="local"
ENDPOINT="http://minio:9000"

echo "[minio-init] alias -> ${ENDPOINT}"
mc alias set "$ALIAS" "$ENDPOINT" "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" > /dev/null

if mc ls "$ALIAS/$MINIO_BUCKET" > /dev/null 2>&1; then
  echo "[minio-init] bucket ${MINIO_BUCKET} already exists"
else
  echo "[minio-init] creating bucket ${MINIO_BUCKET}"
  mc mb -p "$ALIAS/$MINIO_BUCKET"
fi

# 默认私有：仅凭 AK/SK 访问，避免本地误暴露
mc anonymous set none "$ALIAS/$MINIO_BUCKET" > /dev/null 2>&1 || true

echo "[minio-init] done:"
mc ls "$ALIAS"
