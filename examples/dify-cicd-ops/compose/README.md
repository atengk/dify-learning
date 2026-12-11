# Dify v1.20.0 生产高可用 Compose 配置模板

本目录提供与 **Dify Community v1.20.0** 官方 `docker/docker-compose.yaml` 配套的生产级叠加编排与环境配置模板，重点解决默认 `docker compose up -d` 直接上线的 4 类典型隐患：

1. **外部 PostgreSQL 隔离与双库准备**：通过 `COMPOSE_PROFILES` 省略 `postgresql`，并显式分离 `DB_DATABASE=dify` 与 `DB_PLUGIN_DATABASE=dify_plugin`。
2. **外部 Redis 解耦**：通过 [`docker-compose.prod-override.yml`](./docker-compose.prod-override.yml) 为 `redis` 注入 `profiles: ["internal-redis"]`，并将 `api`、`api_websocket`、`worker`、`worker_external_agents`、`worker_knowledge_fs_upgrade`、`worker_beat`、`agent_backend` 的 `depends_on.redis` 覆盖为 `required: false`。
3. **Nginx TLS 终结与长流式 SSE 透传**：参考 [`nginx.prod.env.example`](./nginx.prod.env.example) 开启 `TLSv1.2/TLSv1.3`，复用官方 `proxy_buffering off` 与 `proxy_read_timeout=3600s` 防止客户端 `504` / 缓冲卡顿。
4. **向量数据库基线与 Sandbox 边界**：收口 `Qdrant`（`nofile=524288`）/ `pgvector` 资源配额及 `SANDBOX_ENABLE_NETWORK=true` + `ssrf_proxy` 安全隔离策略。

## 文件清单

| 文件 | 适用目标路径（官方 `/opt/dify/docker/` 下） | 说明 |
| :--- | :--- | :--- |
| [`docker-compose.prod-override.yml`](./docker-compose.prod-override.yml) | `./docker-compose.prod-override.yml` | 解耦内置 `redis`、`depends_on` 降级为可选及服务资源限额 |
| [`.env.prod.example`](./.env.prod.example) | `./.env`（合并替换后） | 外部 PG/Redis、Qdrant/pgvector 及高可用安全凭据占位模板 |
| [`nginx.prod.env.example`](./nginx.prod.env.example) | `./envs/infrastructure/nginx.env` | HTTPS TLS 与 SSE 长流式代理参数模板 |

## 快速校验与部署流程

### 1. 预先在外部 PostgreSQL 创建业务库与插件库

```sql
CREATE USER dify_app WITH PASSWORD 'YOUR_EXTERNAL_PG_PASSWORD';
CREATE DATABASE dify OWNER dify_app;
CREATE DATABASE dify_plugin OWNER dify_app;
```

### 2. 放置 TLS 证书并校验合并后的 Compose 拓扑

```bash
cd /opt/dify/docker

# 1) 放入正式证书或测试自签名证书（文件名需与 nginx.env 中配置一致）
ls -l ./nginx/ssl/dify.crt ./nginx/ssl/dify.key

# 2) 复制并编辑脱敏模板，务必使用 openssl rand 轮换所有 YOUR_* 密钥
cp /path/to/docker-compose.prod-override.yml ./docker-compose.prod-override.yml
cp /path/to/.env.prod.example ./.env.prod
cp /path/to/nginx.prod.env.example ./envs/infrastructure/nginx.env

# 3) 静态校验合并语法（确认 db_postgres 与 redis 均不再出现在启用服务列表中）
docker compose -f docker-compose.yaml -f docker-compose.prod-override.yml --env-file .env.prod config --quiet
docker compose -f docker-compose.yaml -f docker-compose.prod-override.yml --env-file .env.prod config --services
```

### 3. 启动生产栈

```bash
docker compose -f docker-compose.yaml -f docker-compose.prod-override.yml --env-file .env.prod up -d
```
