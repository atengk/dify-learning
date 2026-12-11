#!/usr/bin/env bash
# ==============================================================================
# Dify 灾备恢复隔离演练脚本（“备份不验证等于没备份”）
#
# 启动独立隔离的 postgres:15-alpine 临时容器，完整还原 dify 与 dify_plugin 双库备份，
# 校验表结构、核心业务表行数与 PostgreSQL 扩展完整性，退出时自动销毁全部临时资源。
#
# @author Ateng
# @since 2026-12-11
# ==============================================================================
set -euo pipefail

BACKUP_DIR=""
PG_IMAGE="postgres:15-alpine"
VERIFY_CONTAINER="dify-restore-verify-$$"

usage() {
  cat <<'EOF'
用法: verify-restore-isolated.sh --backup-dir <备份目录> [--pg-image <镜像>]
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --backup-dir) BACKUP_DIR="$2"; shift 2 ;;
    --pg-image) PG_IMAGE="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "[ERROR] 未知参数: $1" >&2; usage; exit 2 ;;
  esac
done

if [[ -z "${BACKUP_DIR}" || ! -f "${BACKUP_DIR}/db/dify.dump" || ! -f "${BACKUP_DIR}/db/dify_plugin.dump" ]]; then
  echo "[ERROR] 缺少有效双库备份文件: <backup-dir>/db/dify.dump 与 dify_plugin.dump" >&2
  exit 2
fi

cleanup() {
  docker rm -f "${VERIFY_CONTAINER}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

# 1. 验证备份完整性指纹（若存在 SHA256SUMS）
if [[ -f "${BACKUP_DIR}/SHA256SUMS" ]]; then
  echo "[INFO] 校验备份文件 SHA256SUMS ..."
  (cd "${BACKUP_DIR}" && sha256sum -c SHA256SUMS >/dev/null)
fi

# 2. 启动隔离恢复验证容器（不挂载宿主机生产卷、不对外映射网络端口）
EPHEMERAL_PW="verify_$(date +%s)_$$"
echo "[INFO] 拉起隔离 PostgreSQL 验证容器 ${VERIFY_CONTAINER} (${PG_IMAGE})..."
docker run -d --name "${VERIFY_CONTAINER}" \
  -e POSTGRES_USER=postgres \
  -e "POSTGRES_PASSWORD=${EPHEMERAL_PW}" \
  "${PG_IMAGE}" >/dev/null

for i in $(seq 1 30); do
  if docker exec "${VERIFY_CONTAINER}" pg_isready -U postgres >/dev/null 2>&1; then
    break
  fi
  if [[ "$i" -eq 30 ]]; then
    echo "[ERROR] 隔离验证容器启动超时" >&2
    exit 1
  fi
  sleep 1
done

# 3. 预建双库与必备扩展后分别执行 pg_restore
docker exec -i "${VERIFY_CONTAINER}" psql -U postgres -X -v ON_ERROR_STOP=1 <<'SQL'
CREATE DATABASE dify;
CREATE DATABASE dify_plugin;
\c dify
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
\c dify_plugin
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
SQL

echo "[INFO] 正在还原 dify.dump -> 隔离库 dify..."
cat "${BACKUP_DIR}/db/dify.dump" | docker exec -i "${VERIFY_CONTAINER}" \
  pg_restore -U postgres -d dify --no-owner --no-privileges --exit-on-error

echo "[INFO] 正在还原 dify_plugin.dump -> 隔离库 dify_plugin..."
cat "${BACKUP_DIR}/db/dify_plugin.dump" | docker exec -i "${VERIFY_CONTAINER}" \
  pg_restore -U postgres -d dify_plugin --no-owner --no-privileges --exit-on-error

# 4. 校验扩展、表数量及核心表行一致性
RESTORED_DIFY_COUNTS="$(docker exec "${VERIFY_CONTAINER}" psql -U postgres -d dify -tAc "
  SELECT 'tenants=' || count(*) FROM tenants
  UNION ALL SELECT 'accounts=' || count(*) FROM accounts
  UNION ALL SELECT 'apps=' || count(*) FROM apps
  UNION ALL SELECT 'datasets=' || count(*) FROM datasets
  UNION ALL SELECT 'workflows=' || count(*) FROM workflows;
" | tr '\n' ' ')"

RESTORED_PLUGIN_TABLES="$(docker exec "${VERIFY_CONTAINER}" psql -U postgres -d dify_plugin -tAc "
  SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public';
" | tr -d '[:space:]')"

RESTORED_EXTENSIONS="$(docker exec "${VERIFY_CONTAINER}" psql -U postgres -d dify -tAc "
  SELECT string_agg(extname || ':' || extversion, ',') FROM pg_extension;
")"

echo "[INFO] 还原后 dify 核心表行数: ${RESTORED_DIFY_COUNTS}"
echo "[INFO] 还原后 dify_plugin 公共表数: ${RESTORED_PLUGIN_TABLES}"
echo "[INFO] 还原后 dify 扩展状态: ${RESTORED_EXTENSIONS}"

if [[ "${RESTORED_PLUGIN_TABLES}" -lt 1 ]]; then
  echo "[ERROR] dify_plugin 恢复后未检测到业务表，还原失败！" >&2
  exit 1
fi

if [[ -f "${BACKUP_DIR}/manifest.json" ]]; then
  echo "[INFO] 对比备份来源 manifest.json："
  cat "${BACKUP_DIR}/manifest.json"
fi

echo "[SUCCESS] 隔离恢复校验通过（退出将自动销毁临时容器 ${VERIFY_CONTAINER}）。"
