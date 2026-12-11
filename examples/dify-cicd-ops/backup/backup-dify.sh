#!/usr/bin/env bash
# ==============================================================================
# Dify v1.20.0 全链路备份脚本（双库 dify + dify_plugin、Redis RDB 快照与持久卷）
#
# 在线热备不会停止应用进程；传入 --cold 可在备份前先停服 api/worker 以保证严格静默一致性。
# 切勿在脚本内硬编码数据库密码，脚本直接复用目标容器内受管环境变量。
#
# @author Ateng
# @since 2026-12-11
# ==============================================================================
set -euo pipefail

DOCKER_DIR="/opt/dify/docker"
OUTPUT_ROOT="/var/backups/dify"
PG_CONTAINER="docker-db_postgres-1"
REDIS_CONTAINER="docker-redis-1"
MODE="hot"
KEEP_DAYS="7"

usage() {
  cat <<'EOF'
用法: backup-dify.sh [选项]
  --docker-dir <dir>        Dify Compose 根目录（默认: /opt/dify/docker）
  --output-dir <dir>        备份输出根目录（默认: /var/backups/dify）
  --pg-container <name>     PostgreSQL 容器名（默认: docker-db_postgres-1）
  --redis-container <name>  Redis 容器名（默认: docker-redis-1）
  --cold                    冷备模式：停服 api/worker/beat 后执行导出并自动拉起
  --keep-days <days>        历史备份保留天数（默认: 7）
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --docker-dir) DOCKER_DIR="$2"; shift 2 ;;
    --output-dir) OUTPUT_ROOT="$2"; shift 2 ;;
    --pg-container) PG_CONTAINER="$2"; shift 2 ;;
    --redis-container) REDIS_CONTAINER="$2"; shift 2 ;;
    --cold) MODE="cold"; shift ;;
    --keep-days) KEEP_DAYS="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "[ERROR] 未知参数: $1" >&2; usage; exit 2 ;;
  esac
done

TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP_DIR="${OUTPUT_ROOT%/}/${TIMESTAMP}"
mkdir -p "${BACKUP_DIR}/db" "${BACKUP_DIR}/redis" "${BACKUP_DIR}/volumes" "${BACKUP_DIR}/config"

STOPPED_FOR_COLD="false"
cleanup_on_exit() {
  if [[ "${STOPPED_FOR_COLD}" == "true" ]]; then
    echo "[INFO] 冷备收尾：重新启动 api / worker / worker_beat ..."
    (cd "${DOCKER_DIR}" && docker compose start api api_websocket worker worker_beat >/dev/null 2>&1 || true)
  fi
}
trap cleanup_on_exit EXIT

echo "[INFO] 开始 Dify 备份（mode=${MODE}, target=${BACKUP_DIR}）"

# 1. 可选冷备：优雅暂停写流量容器
if [[ "${MODE}" == "cold" ]]; then
  echo "[INFO] 冷备模式：优雅停止 api / worker / worker_beat 写入口..."
  (cd "${DOCKER_DIR}" && docker compose stop api api_websocket worker worker_beat)
  STOPPED_FOR_COLD="true"
fi

# 2. PostgreSQL 双库逻辑全备（dify 业务主库 + dify_plugin 插件守护库）
for DB_NAME in dify dify_plugin; do
  echo "[INFO] 正在导出 PostgreSQL 数据库 '${DB_NAME}' (custom format)..."
  docker exec "${PG_CONTAINER}" sh -c \
    "pg_dump -U \"\${POSTGRES_USER:-postgres}\" -d '${DB_NAME}' -Fc -Z 6 --no-owner --no-privileges" \
    > "${BACKUP_DIR}/db/${DB_NAME}.dump"
done

# 采集源库核心业务表行数基线，供后续隔离恢复校验脚本对比
SOURCE_COUNTS="$(docker exec "${PG_CONTAINER}" sh -c '
  psql -U "${POSTGRES_USER:-postgres}" -d dify -tAc "
    SELECT '\''tenants='\'' || count(*) FROM tenants
    UNION ALL SELECT '\''accounts='\'' || count(*) FROM accounts
    UNION ALL SELECT '\''apps='\'' || count(*) FROM apps
    UNION ALL SELECT '\''datasets='\'' || count(*) FROM datasets
    UNION ALL SELECT '\''workflows='\'' || count(*) FROM workflows;
  "
' | tr '\n' ' ')"
PLUGIN_TABLES_COUNT="$(docker exec "${PG_CONTAINER}" sh -c '
  psql -U "${POSTGRES_USER:-postgres}" -d dify_plugin -tAc "
    SELECT count(*) FROM information_schema.tables WHERE table_schema = '\''public'\'';
  "
' | tr -d '[:space:]')"

# 3. Redis RDB 快照备份（触发 BGSAVE 并等待落盘完成）
if docker ps --format '{{.Names}}' | grep -qx "${REDIS_CONTAINER}"; then
  echo "[INFO] 触发 Redis BGSAVE 快照..."
  PREV_SAVE="$(docker exec "${REDIS_CONTAINER}" sh -c 'redis-cli -a "${REDISCLI_AUTH:-${REDIS_PASSWORD:-}}" --no-auth-warning LASTSAVE' 2>/dev/null || echo "0")"
  docker exec "${REDIS_CONTAINER}" sh -c 'redis-cli -a "${REDISCLI_AUTH:-${REDIS_PASSWORD:-}}" --no-auth-warning BGSAVE >/dev/null'
  for _ in $(seq 1 30); do
    CURR_SAVE="$(docker exec "${REDIS_CONTAINER}" sh -c 'redis-cli -a "${REDISCLI_AUTH:-${REDIS_PASSWORD:-}}" --no-auth-warning LASTSAVE' 2>/dev/null || echo "0")"
    if [[ "${CURR_SAVE}" != "${PREV_SAVE}" ]]; then
      break
    fi
    sleep 1
  done
  if [[ -f "${DOCKER_DIR}/volumes/redis/dump.rdb" ]]; then
    cp -a "${DOCKER_DIR}/volumes/redis/dump.rdb" "${BACKUP_DIR}/redis/dump.rdb"
  else
    docker cp "${REDIS_CONTAINER}:/data/dump.rdb" "${BACKUP_DIR}/redis/dump.rdb" 2>/dev/null || true
  fi
fi

# 4. 关键持久卷打包（应用存储、插件存储及已存在的向量存储目录；排除可再生缓存并采用快速压缩）
for VOL_NAME in app/storage plugin_daemon weaviate qdrant pgvector; do
  SRC_PATH="${DOCKER_DIR}/volumes/${VOL_NAME}"
  if [[ -d "${SRC_PATH}" ]]; then
    SAFE_NAME="${VOL_NAME//\//_}"
    echo "[INFO] 归档持久卷 volumes/${VOL_NAME} -> ${SAFE_NAME}.tar.gz"
    tar --exclude='*/__pycache__' --exclude='*/.uv-cache' -cf - -C "${DOCKER_DIR}/volumes" "${VOL_NAME}" \
      | gzip -1 > "${BACKUP_DIR}/volumes/${SAFE_NAME}.tar.gz"
  fi
done

# 5. 保存脱敏配置文件拓扑与版本清单（明文口令替换为占位符）
if [[ -f "${DOCKER_DIR}/.env" ]]; then
  sed -E 's/^([A-Z0-9_]*(PASSWORD|SECRET|KEY|TOKEN|AUTH)[A-Z0-9_]*)=.+$/\1=REDACTED_IN_MANIFEST/' \
    "${DOCKER_DIR}/.env" > "${BACKUP_DIR}/config/.env.redacted"
fi
cp -a "${DOCKER_DIR}/docker-compose.yaml" "${BACKUP_DIR}/config/docker-compose.yaml"

cat > "${BACKUP_DIR}/manifest.json" <<EOF
{
  "timestamp": "${TIMESTAMP}",
  "mode": "${MODE}",
  "dify_source_counts": "${SOURCE_COUNTS}",
  "dify_plugin_public_tables": ${PLUGIN_TABLES_COUNT:-0}
}
EOF

# 6. 生成校验和并按保留天数清理历史备份目录
(cd "${BACKUP_DIR}" && sha256sum db/*.dump config/* volumes/*.tar.gz 2>/dev/null > SHA256SUMS || true)
find "${OUTPUT_ROOT%/}" -mindepth 1 -maxdepth 1 -type d -mtime "+${KEEP_DAYS}" -exec rm -rf {} + 2>/dev/null || true

echo "[SUCCESS] 备份完成: ${BACKUP_DIR}"
echo "[INFO] 源库校验基线: ${SOURCE_COUNTS} | dify_plugin_tables=${PLUGIN_TABLES_COUNT:-0}"
