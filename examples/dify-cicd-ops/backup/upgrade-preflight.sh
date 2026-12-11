#!/usr/bin/env bash
# ==============================================================================
# Dify 1.x 平滑升级前检查（Preflight Checklist）脚本
#
# 检查 Docker Compose v2 版本基线、宿主可用磁盘空间、PostgreSQL / Redis 运行健康状态、
# dify-env-sync.py 环境变量同步差异，以及多副本升级 MIGRATION_ENABLED 锁防踩坑检查。
#
# @author Ateng
# @since 2026-12-11
# ==============================================================================
set -euo pipefail

DOCKER_DIR="/opt/dify/docker"
PG_CONTAINER="docker-db_postgres-1"
REDIS_CONTAINER="docker-redis-1"
MIN_DISK_GB="10"
RUN_ENV_SYNC="false"

usage() {
  cat <<'EOF'
用法: upgrade-preflight.sh [选项]
  --docker-dir <dir>       Dify Compose 目录（默认: /opt/dify/docker）
  --pg-container <name>    PostgreSQL 容器名（默认: docker-db_postgres-1）
  --redis-container <name> Redis 容器名（默认: docker-redis-1）
  --min-disk-gb <int>      最小可用磁盘空间 GB（默认: 10）
  --run-env-sync           在临时镜像副本上试跑官方 dify-env-sync.py 观察同步日志
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --docker-dir) DOCKER_DIR="$2"; shift 2 ;;
    --pg-container) PG_CONTAINER="$2"; shift 2 ;;
    --redis-container) REDIS_CONTAINER="$2"; shift 2 ;;
    --min-disk-gb) MIN_DISK_GB="$2"; shift 2 ;;
    --run-env-sync) RUN_ENV_SYNC="true"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "[ERROR] 未知参数: $1" >&2; usage; exit 2 ;;
  esac
done

echo "=== Dify 1.x 升级 Preflight Checklist ==="

# 1. Docker Compose v2 版本检查（v1.20.0 官方 .env.example 要求 >= v2.35.0 保障 .env 优先级）
COMPOSE_VER="$(docker compose version --short 2>/dev/null || echo "unknown")"
echo "[CHECK 1] Docker Compose 版本: ${COMPOSE_VER}（Dify v1.20.0 建议 >= v2.35.0）"

# 2. 宿主机磁盘剩余容量检查（确保镜像拉取 + 双库转储 + 升级空间充足）
AVAIL_KB="$(df -Pk "${DOCKER_DIR}" | awk 'NR==2 {print $4}')"
AVAIL_GB=$(( AVAIL_KB / 1024 / 1024 ))
echo "[CHECK 2] ${DOCKER_DIR} 所在分区可用空间: ${AVAIL_GB} GB（阈值 >= ${MIN_DISK_GB} GB）"
if [[ "${AVAIL_GB}" -lt "${MIN_DISK_GB}" ]]; then
  echo "[FAIL] 可用空间不足 ${MIN_DISK_GB} GB，请先清理无用镜像/旧备份！" >&2
  exit 1
fi

# 3. PostgreSQL（双库存在性）与 Redis 健康检查
docker exec "${PG_CONTAINER}" pg_isready -U postgres >/dev/null
DBS_FOUND="$(docker exec "${PG_CONTAINER}" sh -c 'psql -U "${POSTGRES_USER:-postgres}" -tAc "SELECT datname FROM pg_database WHERE datname IN ('\''dify'\'','\''dify_plugin'\'') ORDER BY datname;"' | tr '\n' ' ')"
echo "[CHECK 3a] PostgreSQL 就绪，关键库列表: ${DBS_FOUND}"

REDIS_PING="$(docker exec "${REDIS_CONTAINER}" sh -c 'redis-cli -a "${REDISCLI_AUTH:-${REDIS_PASSWORD:-}}" --no-auth-warning ping' 2>/dev/null || echo "ERR")"
REDIS_POLICY="$(docker exec "${REDIS_CONTAINER}" sh -c 'redis-cli -a "${REDISCLI_AUTH:-${REDIS_PASSWORD:-}}" --no-auth-warning CONFIG GET maxmemory-policy' 2>/dev/null | tail -n 1 || echo "unknown")"
echo "[CHECK 3b] Redis Ping=${REDIS_PING} | maxmemory-policy=${REDIS_POLICY}（生产建议 noeviction）"

# 4. 检查 MIGRATION_ENABLED 与 Alembic 迁移锁注意事项
CUR_MIGRATION="$(grep -E '^MIGRATION_ENABLED=' "${DOCKER_DIR}/.env" 2>/dev/null || echo 'MIGRATION_ENABLED=<unset, defaults to true in api-worker.defaults>')"
echo "[CHECK 4] ${CUR_MIGRATION}"
echo "          提示：多副本部署升级时，应先以 MODE=migration MIGRATION_ENABLED=true 单独执行一次迁移，再将业务 api/worker 设为 MIGRATION_ENABLED=false。"

# 5. 检查官方环境变量同步脚本（Python >= 3.10 优先用 dify-env-sync.py，否则回退 dify-env-sync.sh）
if [[ -f "${DOCKER_DIR}/dify-env-sync.py" || -f "${DOCKER_DIR}/dify-env-sync.sh" ]]; then
  PY_VER="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || echo "0.0")"
  PY_OK="$(python3 -c 'import sys; print(int(sys.version_info >= (3, 10)))' 2>/dev/null || echo "0")"
  echo "[CHECK 5] 宿主机 Python 版本: ${PY_VER}；官方同步脚本: dify-env-sync.py (需 >=3.10) / dify-env-sync.sh (Bash)"
  if [[ "${RUN_ENV_SYNC}" == "true" ]]; then
    TMP_SYNC_DIR="$(mktemp -d /tmp/dify-env-sync-check.XXXXXX)"
    trap 'rm -rf "${TMP_SYNC_DIR}"' EXIT
    cp "${DOCKER_DIR}/.env" "${DOCKER_DIR}/.env.example" "${TMP_SYNC_DIR}/"
    if [[ "${PY_OK}" == "1" && -f "${DOCKER_DIR}/dify-env-sync.py" ]]; then
      cp "${DOCKER_DIR}/dify-env-sync.py" "${TMP_SYNC_DIR}/"
      echo "[INFO] 在临时影子目录运行 dify-env-sync.py（零修改线上 .env）："
      python3 "${TMP_SYNC_DIR}/dify-env-sync.py" --dir "${TMP_SYNC_DIR}"
    elif [[ -f "${DOCKER_DIR}/dify-env-sync.sh" ]]; then
      cp "${DOCKER_DIR}/dify-env-sync.sh" "${TMP_SYNC_DIR}/"
      sed -i 's/\r$//' "${TMP_SYNC_DIR}/dify-env-sync.sh"
      echo "[WARN] Python ${PY_VER} < 3.10（官方 dify-env-sync.py 使用 PEP 604 语法），自动回退试跑 dify-env-sync.sh（敏感差异值已脱敏）："
      (cd "${TMP_SYNC_DIR}" && bash ./dify-env-sync.sh) | awk '
        /PASSWORD|SECRET|KEY|TOKEN|AUTH/ { mask=1 }
        mask && /\.env \(current\)/ { sub(/: .*/, ": <REDACTED>"); mask=0 }
        { print }
      '
    else
      echo "[WARN] Python ${PY_VER} < 3.10 且未找到 dify-env-sync.sh，请通过 uv run --python 3.12 执行同步脚本。"
    fi
  fi
else
  echo "[WARN] 未在 ${DOCKER_DIR} 检测到官方 env-sync 脚本"
fi

echo "[PASS] Preflight 基础检查完成。请继续执行备份并验证隔离还原后方可替换镜像 Tag。"
