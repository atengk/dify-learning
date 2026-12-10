---
title: Docker Compose 私有化部署与配置详解
order: 2
prev:
  text: Dify 1.20.0 核心架构与能力全景
  link: /01-foundations/01-architecture-overview
next:
  text: 模型供应商配置与首个应用实战
  link: /01-foundations/03-model-provider-and-first-app
---

# Docker Compose 私有化部署与配置详解

> [!IMPORTANT]
> **实机验证基线**：本文涉及的服务拓扑、`COMPOSE_PROFILES`、三层环境变量覆盖逻辑、容器健康检查、向量库 Profile 切换（Weaviate / Qdrant / pgvector）及 Sandbox 网络策略行为，已对照 `langgenius/dify` 官方 `v1.20.0` Tag 源码并在 **Rocky Linux 9.7 x86_64（`Docker 29.10.1` + `Docker Compose v5.8.1`）** 宿主机完成全链路实机启动与故障复现验证（默认 `weaviate,postgresql,collaboration` 组合共 16 个服务）。

---

## 1. 应用场景与部署基线

通过 Docker Compose 私有化部署 **Dify Community v1.20.0** 时，与早期 Dify 版本最大的差异在于：**官方把原本上百行的单体 `.env.example` 重构为“16 行极简根模板 + `docker/envs/` 分层默认模板（`.defaults` / `.env`）”架构**，同时强制要求 **Docker Compose v2.35.0 及以上版本**，确保根 `.env` 的覆盖优先级能正确生效。

阅读本篇后，你将能够：

1. **理清 v1.20.0 编排依赖与网络拓扑**：掌握 `init_permissions`、`db_postgres`、`redis`、`agent_backend`、`plugin_daemon`、`api`、`worker`、`sandbox` 与 `nginx` 的启动顺序及三张内部隔离网桥；
2. **正确使用分层环境变量体系**：区分何时修改根目录 `docker/.env`、何时复制修改 `docker/envs/**/*.defaults` 为 `*.env`；
3. **按需切换向量库与扩展 Profile**：理解默认 `COMPOSE_PROFILES=weaviate,postgresql,collaboration` 及切换至 `qdrant`、`pgvector`、`knowledge-fs` 等 Profile 的完整流程；
4. **加固生产凭据与排查部署故障**：识别 `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN`、`PLUGIN_DAEMON_KEY`、`SANDBOX_API_KEY` 与健康检查机制的常见坑点。

---

## 2. 官方 v1.20.0 编排拓扑与网络隔离图

以下依赖与网络关系均整理自官方 `v1.20.0` 的 `docker/docker-compose.yaml`：

```mermaid
flowchart TB
  subgraph PublicIngress["公开接入层"]
    Nginx["nginx (80 / 443)"]
    Certbot["certbot (可选 profile: certbot)"]
  end

  subgraph CoreNetwork["default + ssrf_proxy_network"]
    Init["init_permissions<br/>(busybox · 一次退出 exit 0)"]
    DB["db_postgres (profile: postgresql)<br/>/ db_mysql (profile: mysql)"]
    Redis["redis (redis:6-alpine)"]
    Plugin["plugin_daemon (v0.6.15)<br/>port 5002 · debug 5003"]
    Api["api & api_websocket<br/>(profile: collaboration)"]
    Worker["worker & worker_beat"]
    Web["web (dify-web:1.20.0)"]
    Sandbox["sandbox (v0.2.15)<br/>仅挂载 ssrf_proxy_network"]
    SSRF["ssrf_proxy (Squid:3128)"]
    Vector["向量库 Profile<br/>weaviate / qdrant / pgvector ..."]
  end

  subgraph AgentIsolation["Agent 双网络隔离域"]
    AgentBackend["agent_backend (v1.20.0)"]
    LocalSandbox["local_sandbox (v1.20.0 · shellctl:5004)"]
    AgentSSRF["agent_ssrf_proxy (Squid:3128)"]
  end

  Nginx --> Web
  Nginx --> Api
  Init -.->|目录属主 1001:1001| Api
  Init -.-> Worker
  Init -.-> Plugin
  DB --> Api
  DB --> Worker
  DB --> Plugin
  Redis --> Api
  Redis --> Worker
  Redis --> AgentBackend
  Plugin --> AgentBackend
  AgentBackend --> Api
  AgentBackend --> Worker
  Sandbox -->|出站强制走代理| SSRF
  AgentBackend -->|agent_sandbox_network| LocalSandbox
  LocalSandbox -->|local_sandbox_proxy_network| AgentSSRF
  AgentSSRF -->|仅允许访问 /agent-stub 与 /files| Api
  Api --> Vector
  Worker --> Vector
```

---

## 3. 核心原理解析

### 3.1 v1.20.0 分层配置体系与覆写优先级

在 Dify `v1.20.0` 中，`docker/.env.example` 仅保留 **2 个必须人工确认的根配置项**（`COMPOSE_PROFILES` 与 `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN`），其余数百项默认配置收敛进 `docker/envs/` 子目录：

| 配置文件位置 | 职责说明 | Compose 是否直接读取 |
| :--- | :--- | :--- |
| `docker/.env.example` | 极简根部署输入模板（仅 16 行） | 否（需复制为 `docker/.env`） |
| `docker/.env` | 全局部署开关、端口映射、Profile 与跨服务共享密钥 | 是（**最高优先级**） |
| `docker/envs/**/*.env` | 局部服务或向量库覆写配置（由 `.defaults` 复制改名而来） | 是（`required: false` 按需加载） |
| `docker/envs/**/*.defaults` | 官方随版本跟踪的服务默认值文件 | 是（最低优先级兜底） |
| `docker/envs/security.env.example` | 密钥集中安全模板（含 `CODE_EXECUTION_API_KEY`、`SECRET_KEY` 等） | 否（需复制为 `envs/security.env`） |

当多个文件定义了同名变量时，针对加载了根 `.env` 的核心服务（如 `api`、`worker`、`web`、`sandbox`、`plugin_daemon`、`agent_backend`），生效优先级从高到低严格为：

1. 调用 Shell 环境变量 & `docker-compose.yaml` 中显式声明的 `environment:` 条目；
2. 根目录 **`docker/.env`**；
3. 局部服务覆写文件 **`docker/envs/**/<service>.env`**（例如 `envs/core-services/urls.env`、`envs/core-services/api-worker.env`）；
4. 官方受控默认文件 **`docker/envs/**/<service>.defaults`**。

> [!WARNING]
> **新手高频误区**：`COMPOSE_PROFILES`、`VECTOR_STORE`、宿主机映射端口（如 `EXPOSE_NGINX_PORT`）以及跨服务共享凭证（`PLUGIN_DAEMON_KEY`、`PLUGIN_DIFY_INNER_API_KEY`、`DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN`）**必须写在根目录 `docker/.env`**，因为 Compose 模型解析与跨服务鉴权依赖根配置统一下发；写在单个子服务 `.env` 中会导致 Profile 不生效或服务间接口报 `401`。

### 3.2 `COMPOSE_PROFILES` 与多隔离网络机制

Dify 1.20.0 默认在 `docker/.env.example` 中启用 `COMPOSE_PROFILES=weaviate,postgresql,collaboration`，其中：

- **`postgresql` / `mysql`**：决定拉起容器化关系数据库 `db_postgres`（`postgres:15-alpine`）或 `db_mysql`（`mysql:8.0`）。若使用外部云数据库，只需从 `COMPOSE_PROFILES` 中移除它们并配置连接串。
- **`collaboration`**：拉起 `api_websocket` 服务，为工作流画布多人实时协同提供 WebSocket 通道。
- **向量库 Profile（如 `weaviate` / `qdrant` / `pgvector`）**：Compose 会自动按根 `.env` 中的 `${VECTOR_STORE:-weaviate}` 加载对应的 `envs/vectorstores/<provider>.defaults`。
- **可选扩展 Profile**：`knowledge-fs` 与 `knowledge-fs-celery`（1.20.0 新增知识文件系统集成，默认不启用）、`certbot`（自动化 TLS 证书续签）、`unstructured`（增强文档解析）。

安全网络方面，`docker-compose.yaml` 定义了三张 `internal: true` 的内部隔离网桥：
- `ssrf_proxy_network`：将 `sandbox`（`0.2.15`）隔离在内网中，阻断其直接访问外部未授权资产，外呼须经 `ssrf_proxy`；
- `agent_sandbox_network` 与 `local_sandbox_proxy_network`：`local_sandbox` 不加入 `default` 网络，不能直连数据库或 Redis，其外呼强制通过 `agent_ssrf_proxy`，仅放行 `agent_backend` 的 `/agent-stub/` 与 Dify API 的 `/files/*`。

---

## 4. 分步部署实操指南（Dify v1.20.0 实机验证）

以下步骤均对照 `langgenius/dify` `v1.20.0` 官方 `docker/README.md`、`docker/docker-compose.yaml` 并在 Rocky Linux 9.7 实验宿主机实测通过，可直接作为标准部署清单使用。

### 4.1 前置环境核对与模板初始化

1. 首先核验宿主机 Docker Compose 版本（**必须 `>= v2.35.0`**，否则根 `.env` 优先级无法覆盖 `.defaults`）：

```bash
docker compose version
```

2. 获取 Dify `v1.20.0` 发布包并进入 `docker/` 目录初始化根配置：

```bash
git clone --branch 1.20.0 --depth 1 https://github.com/langgenius/dify.git
cd dify/docker
cp .env.example .env
```

3. 生成 Agent 本地沙箱共享密钥，并填入 `docker/.env`：

```bash
openssl rand -hex 32
```

打开 `docker/.env` 查看并填入生成后的密钥：

```dotenv
# 启用内置 Weaviate + PostgreSQL + 协同 WebSocket 服务
COMPOSE_PROFILES=weaviate,postgresql,collaboration

# 必填：Agent backend 与 local_sandbox 共享鉴权密钥（使用 openssl rand -hex 32 生成）
DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN=YOUR_GENERATED_HEX_32_TOKEN
```

### 4.2 切换向量存储（如改用 Qdrant 或 pgvector）

如果在初始化部署时希望使用 **Qdrant** 或 **pgvector** 替代默认的 Weaviate（为 Stage 2 与 Stage 5 生产调优做准备），只需在根目录 `docker/.env` 中同步修改 `VECTOR_STORE` 与 `COMPOSE_PROFILES`：

::: code-group
```dotenv [启用 Qdrant 方案]
VECTOR_STORE=qdrant
COMPOSE_PROFILES=qdrant,postgresql,collaboration
```

```dotenv [启用 pgvector 方案]
VECTOR_STORE=pgvector
COMPOSE_PROFILES=pgvector,postgresql,collaboration
```
:::

> [!TIP]
> 在已有数据的环境中切换 `VECTOR_STORE` **只会改变新建知识库的默认索引后端**，不会自动迁移历史知识库向量。如果历史知识库仍使用 Weaviate，务必在 `COMPOSE_PROFILES` 中同时保留原服务（例如 `COMPOSE_PROFILES=weaviate,qdrant,postgresql,collaboration`）。
>
> **实机切换验证结论**：
> - 切至 `qdrant` 后会拉起 `docker-qdrant-1`（`langgenius/qdrant:v1.8.3`），`api` 容器注入 `VECTOR_STORE=qdrant` 与 `QDRANT_URL=http://qdrant:6333`，未带凭据直连 Qdrant HTTP 端口会触发 `Invalid api-key` 鉴权拦截；
> - 切至 `pgvector` 后会拉起 `docker-pgvector-1`（`pgvector/pgvector:pg16`，状态 `Up (healthy)`），`api` 容器注入 `VECTOR_STORE=pgvector` 与 `PGVECTOR_HOST=pgvector`，扩展目录已预置 `vector.control`；
> - 修改 `.env` 的 `COMPOSE_PROFILES` 并执行 `docker compose up -d` **不会自动停止此前已经启动的旧向量库容器**（例如从 `weaviate` 切往 `qdrant` 后原 `weaviate` 容器仍保持运行），彻底下线旧服务须显式停止并移除旧容器；
> - 若需启用 `knowledge-fs` Profile，注意其镜像 `langgenius/dify-knowledge-fs-api:deploy-konwledge` 在默认公共仓库会返回 `denied: requested access to the resource is denied` / `unauthorized: authentication required`（社区默认标准部署无需开启该 Profile）。

### 4.3 生产前必改的安全凭证与公开 URL 配置

官方 `v1.20.0` 在默认文件中使用了开发级占位密码，在公网或团队内网正式投产前，必须按如下两步加固：

1. **加固根 `.env` 中的插件与端口变量**：在 `docker/.env` 追加如下安全覆盖（密钥均使用 `openssl rand -hex 32` 单独生成）：

```dotenv
# 自定义对外 HTTP 端口（可选，默认 80）
EXPOSE_NGINX_PORT=80

# 跨服务共享插件通信凭证（务必设在根 .env，避免各服务不一致触发 401）
PLUGIN_DAEMON_KEY=YOUR_PLUGIN_DAEMON_KEY
PLUGIN_DIFY_INNER_API_KEY=YOUR_INNER_API_KEY

# Code 节点沙箱双端共享密钥（亦可设在 envs/core-services/sandbox.env 与 envs/security.env）
SANDBOX_API_KEY=YOUR_SANDBOX_KEY
CODE_EXECUTION_API_KEY=YOUR_SANDBOX_KEY
```

2. **配置统一公开域名（`urls.env`）**：若通过域名或反代暴露服务，复制 `urls.defaults` 并设置浏览器可访问基地址（**不要**带 `/console/api` 或 `/v1` 后缀）：

```bash
cp envs/core-services/urls.defaults envs/core-services/urls.env
```

编辑 `envs/core-services/urls.env`：

```dotenv
CONSOLE_API_URL=https://your-dify-domain.example.com
CONSOLE_WEB_URL=https://your-dify-domain.example.com
SERVICE_API_URL=https://your-dify-domain.example.com
APP_API_URL=https://your-dify-domain.example.com
APP_WEB_URL=https://your-dify-domain.example.com
```

3. **高频核心变量速查表**（均已核对 `v1.20.0` `.defaults` 原文件）：

<VpApiTable
  title="Dify v1.20.0 核心部署与安全配置变量"
  description="覆盖根目录 .env 与常用服务覆盖文件中的关键配置契约"
  :searchable="true"
>
  <VpApiItem
    name="COMPOSE_PROFILES"
    type="string"
    default="weaviate,postgresql,collaboration"
    required
    version="v1.20.0"
    description="控制 Compose 拉起的数据库、向量库及 WebSocket 服务组合，须配置在根目录 docker/.env"
  />
  <VpApiItem
    name="DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN"
    type="string"
    required
    version="v1.20.0"
    description="agent_backend 与 local_sandbox (shellctl:5004) 通信的共享密钥，须配置在根目录 docker/.env"
  />
  <VpApiItem
    name="VECTOR_STORE"
    type="string"
    default="weaviate"
    version="v1.20.0"
    description="指定默认向量库引擎，决定加载 envs/vectorstores/<provider>.defaults；须写在根目录 docker/.env"
  />
  <VpApiItem
    name="PLUGIN_DAEMON_KEY"
    type="string"
    version="v1.20.0"
    description="API/Worker/Agent 调用 plugin_daemon 的共享鉴权密钥，修改时须放在根目录 docker/.env 保持全链路同步"
  />
  <VpApiItem
    name="SANDBOX_ENABLE_NETWORK"
    type="boolean"
    default="true"
    version="v1.20.0"
    description="位于 envs/core-services/sandbox.defaults；Sandbox 0.2.15 需保持 true 以避免 Python 触发 epoll_pwait 权限异常"
  />
  <VpApiItem
    name="NGINX_CLIENT_MAX_BODY_SIZE"
    type="string"
    default="100M"
    version="v1.20.0"
    description="位于 envs/infrastructure/nginx.defaults；控制经由 Nginx 上传知识库文档与文件的最大请求体限制"
  />
  <VpApiItem
    name="COMPOSE_WORKER_HEALTHCHECK_DISABLED"
    type="boolean"
    default="true"
    version="v1.20.0"
    description="位于 docker-compose.yaml worker/worker_beat；设为 false 可开启 Celery Worker 定期 ping 健康检查"
  />
</VpApiTable>

### 4.4 配置校验、启动与健康检查验证清单

1. 先使用静默语法校验检查变量替换与 Profile 展开是否合法（无输出即代表 Compose 模型有效）：

```bash
docker compose config --quiet
```

2. 拉起全部选定服务并核对容器状态：

```bash
docker compose up -d
docker compose ps --all
```

3. 预期容器与健康检查收敛状态对照（默认 16 个服务实测收敛状态）：

| 服务名 | 内置健康检查探针（`v1.20.0` 原定义） | 正常收敛状态 |
| :--- | :--- | :--- |
| `init_permissions` | 一次性初始化 `/app/api/storage` 与 `/app/plugin_daemon/storage` 属主为 `1001:1001` | `Exited (0)`（正常退出） |
| `db_postgres` | `pg_isready -h db_postgres -U "$POSTGRES_USER" -d "$POSTGRES_DB"`（间隔 `1s`） | `Up (healthy)` |
| `redis` | `redis-cli ping \| grep -q PONG` | `Up (healthy)` |
| `api` | `curl -f http://localhost:5001/health`（间隔 `30s`，启动宽限 `30s`，就绪返回 `{"pid": ..., "status": "ok", "version": "1.20.0"}`） | `Up (healthy)` |
| `sandbox` | `curl -f http://localhost:$SANDBOX_PORT/health`（默认 `8194`） | `Up (healthy)` |
| `local_sandbox` | `curl -f http://localhost:5004/healthz` | `Up (healthy)` |
| `worker` / `worker_beat` | 默认 `COMPOSE_WORKER_HEALTHCHECK_DISABLED=true` 不启用探针（开启见下方注意事项） | `Up` |
| `api_websocket` / `web` / `nginx` / `weaviate` / `plugin_daemon` / `agent_backend` / `ssrf_proxy` / `agent_ssrf_proxy` | 长驻工作进程、网关与向量/沙箱代理服务 | `Up` |

> [!NOTE]
> **冷启动并发迁移实测现象**：默认状态下 `api`、`api_websocket`、`worker`、`worker_beat` 的 `MIGRATION_ENABLED` 均为 `true`，启动时都会执行 `flask upgrade-db`（4 核 CPU 下单个容器加载期间约占 `45%` CPU）。`worker` 抢先获得 Redis 迁移锁后打印 `Preparing database migration...` → `Database migration successful!`，其余容器（如 `api`）打印 `Database migration skipped`；因此首次冷启动或重启阶段 `api` 会短暂处于 `Up (unhealthy)`，待 Gunicorn 监听 `5001` 端口后自动转绿。

4. 确认健康状态全部就绪后，浏览器访问 `http://localhost/install`（或已配置的自定义端口/域名）完成管理员账号初始化：

![Dify v1.20.0 初始化管理员界面](./assets/docker-install-setup.png)

---

## 5. 常见部署坑点与排查手册

1. **修改 `.env` 后执行 `docker compose restart` 不生效（已实机验证）**：
   - `docker compose restart` 仅重启容器进程，**不会重新解析 `.env` 或 `envs/**/*.env`**；任何环境变量改动后都必须执行 `docker compose up -d --no-deps <service>` 让 Compose 重建对应容器。
   - **实机验证记录**（以 `NGINX_CLIENT_MAX_BODY_SIZE` 为例）：仅 `.defaults` 存在时容器值为 `100M`；写入 `envs/infrastructure/nginx.env`（`150M`）+ `up -d` 后变为 `150M`；再写入根 `.env`（`200M`）但只执行 `docker compose restart nginx`，容器内仍停留在 `150M`，直到执行 `docker compose up -d --no-deps nginx` 才正式生效为 `200M`。
2. **老版本升级后发现 `shared.env` 不再生效**：
   - Dify 1.20.0 已彻底废弃 `envs/core-services/shared.env`（Compose 中已不再加载）。迁移旧部署时，须将原 `shared.env` 中配置并入 `envs/core-services/api-worker.env`，并将公开 URL 变量（`CONSOLE_API_URL`、`CONSOLE_WEB_URL` 等）迁入 `envs/core-services/urls.env`。
3. **Code 节点执行 Python 报错或超时中断（已实机复现）**：
   - 官方在 `v1.20.0` `sandbox.defaults` 与 `docker/README.md` 中明确注明：`dify-sandbox:0.2.15` 在关闭网络时（`SANDBOX_ENABLE_NETWORK=false`）会在部分系统架构上因拦截 `epoll_pwait` 等系统调用导致异常。
   - **实机复现对比**：在 `SANDBOX_ENABLE_NETWORK=true` 基线下调用 `http://sandbox:8194/v1/sandbox/run` 正常返回 `{"code":0,"message":"success","data":{"error":"","stdout":"{'ok': 42}\n"}}`；将 `SANDBOX_ENABLE_NETWORK` 改为 `false` 后，携带 `enable_network: true` 的请求立即返回 `{"code":-400,"message":"network is disabled, please enable it in the configuration","data":null}`，而携带 `enable_network: false` 的基础 Python 代码也会在等待 `15s` 后被 `signal: killed`（`TimeoutError`）强制终止。请保持 `SANDBOX_ENABLE_NETWORK=true`，依赖 `ssrf_proxy_network` 与 `ssrf_proxy` 完成网络隔离。
4. **插件安装或调用返回 `401 Unauthorized`**：
   - 检查 `PLUGIN_DAEMON_KEY` 与 `PLUGIN_DIFY_INNER_API_KEY` 是否同时配置在根目录 `docker/.env`。如果只修改了 `plugin-daemon.env` 而未同步给 `api`、`worker` 与 `agent_backend`，服务间内部调用鉴权必然失败。
5. **通过外部 Nginx / Cloudflare 代理后全员共享同一个限流桶**：
   - 默认 Nginx 模板会将 `X-Forwarded-For` 重写为 `$remote_addr` 并由 `api` 开启 `RESPECT_XFORWARD_HEADERS_ENABLED`。若前置还有一层负载均衡或 Cloudflare，须在 `docker/nginx/conf.d/` 中配置受信任代理 IP 段的 `set_real_ip_from` 与 `real_ip_recursive on`，避免限流与审计日志全部记在网关 IP 上。
6. **慎开 `COMPOSE_WORKER_HEALTHCHECK_DISABLED=false`**：
   - 实测将该值改为 `false` 后，`worker` 与 `worker_beat` 执行内置的 `celery -A celery_healthcheck.celery inspect ping` 探针会在 30s 内超时失败（`ExitCode: 69` / `Health check exceeded timeout (30s): Error: No nodes replied within time constraint`）导致容器状态变为 `unhealthy`。建议保持默认 `true`，改以任务消费日志与队列堆积监控替代。
7. **镜像域名拉取与守护进程重启恢复注意点**：
   - 向量库镜像 `cr.weaviate.io/semitechnologies/weaviate:1.39.13` 托管于独立镜像站，部分仅代理 Docker Hub 的国内镜像加速器无法加速该域名，拉取阶段需确保可直连或通过构建/拉取期代理完成（拉取后及时撤销 Docker daemon 代理配置，避免后续重启脱离隧道后无法工作）；
   - 重启宿主机 Docker 守护进程（`systemctl restart docker`）前建议先执行 `docker compose stop`，否则直接强杀后个别容器可能因 containerd 残留任务报错 `AlreadyExists: task ... already exists`（若已出现，对该服务执行 `docker compose up -d --force-recreate --no-deps <service>` 重建容器即可无损恢复）。

---

> 下一篇我们将进入 [模型供应商配置与首个应用实战](./03-model-provider-and-first-app.md)，在真实 Dify 实例上打通 LLM / Embedding / Rerank 模型与首个 **聊天助手 (Chatbot)**。
