# Dify v1.20.0 升级检查与双库回滚标准作业程序 (SOP)

## 1. 升级前检查清单（Preflight）

1. **Docker Compose 版本底线**：确认宿主机满足 Dify `v1.20.0` 官方要求的 `docker compose >= v2.35.0`。
2. **环境变量增量同步**：先备份现有 `.env`，使用官方 `dify-env-sync.py` 对齐新版本 `.env.example` 新增变量，确保用户自定义密钥不被覆盖。
3. **双库无损备份与隔离预演**：
   - 同时导出主应用库 `dify` 与插件守护库 `dify_plugin`（`pg_dump -Fc`），并留存 Redis RDB 与 `volumes/app/storage`、`volumes/plugin_daemon` 及向量卷；
   - 拉起独立隔离 PostgreSQL 容器验证 `pg_restore` 成功且业务表行数为正。

## 2. 多副本 Alembic 迁移锁注意事项

Dify API 容器在 `MIGRATION_ENABLED=true` 时通过 Redis 分布式锁（`db_upgrade_lock`，TTL `60s`）执行 `flask upgrade-db`：
- 若多实例并发抢锁，未抢到锁的副本会打印 `Database migration skipped` 并直接启动服务；
- **生产建议**：升级期间先执行一次性 `MODE=migration`（`MIGRATION_ENABLED=true`）任务完成数据库 Schema 变更，待其退出码 `0` 后再将 `api` 与 `worker`（设为 `MIGRATION_ENABLED=false`）滚动切换至新镜像。

## 3. 版本回退准则

- 仅镜像回退（无破坏性 DDL）：恢复 `.env` 备份并回切稳定版 `docker-compose.yaml` 后 `docker compose up -d`；
- 含破坏性迁移回退：先停服写入口（`api` / `worker` / `plugin_daemon`），按时间点同时还原 `dify` 与 `dify_plugin` 双库及匹配插件存储卷，严禁“新库配旧代码”混跑。
