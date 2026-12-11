# NebulaOps OpenAPI 工具后端与 Service API BFF 代理工程（`examples/python-service-api`）

> 本工程遵循仓库 [ADR-0003](../../docs/adr/0003-co-located-dsl-and-isolated-examples.md) 与 [ADR-0004](../../docs/adr/0004-stage4-agent-dual-track-and-native-mcp.md) 独立依赖隔离决策：在 **Stage 4** 提供自定义 OpenAPI 工具 REST 底座，并在 **Stage 5（Phase C4）** 按模块化路由边界扩展了协议层 **前端鉴权代理层 (`BFF Proxy`)**（`service_proxy`），为 `examples/ts-chatflow-web/` 安全托管 Dify `app-*` 密钥并零缓冲透传 SSE 事件流。

---

## 1. 业务端点与双鉴权矩阵

围绕虚构企业 **星云智算（NebulaOps）** 运维值班场景暴露 OpenAPI 3.1 业务端点（Stage 4 基础 `7` 个 + Stage 5 Phase C5 `05-07` 受控写操作与审计 `3` 个，共 `10` 个公开 OpenAPI Operation，远低于 Dify 单提供方 `100` 接口上限）及 1 个隐藏重置端点：

| 分组 | 方法与路径 | `operationId` | 鉴权方式 | 核心职责 |
| :--- | :--- | :--- | :--- | :--- |
| 系统探针 | `GET /healthz` | `getSystemHealth` | 免鉴权 | 检查服务存活与当前内存工单数 |
| 服务目录 | `GET /api/v1/services` | `listServices` | Header（Custom / Bearer） | 列举已知核心服务健康状态与主值班人 |
| 服务状态 | `GET /api/v1/services/{service_name}/status` | `getServiceStatus` | Header（Custom / Bearer） | 查询指定服务错误率、P95 延迟与值班通道 |
| 工单查询 | `GET /api/v1/tickets` | `listOpsTickets` | Header（Custom / Bearer） | 按服务/状态/级别检索工单，无匹配返回 `[]` |
| 工单创建 | `POST /api/v1/tickets` | `createOpsTicket` | Header（Custom / Bearer） | 创建新工单（自动分配 `INC-2026-xxxx`） |
| 变更窗口 | `GET /api/v1/change-windows/check` | `checkChangeFreezeWindow` | Header（Custom / Bearer） | 核查目标服务是否处于变更冻结窗口 |
| 审计探针 | `GET /api/v1/audit/query-auth-probe` | `verifyQueryParamAuth` | **Query Param**（`?api_key=`） | 专项验证 Dify `api_key_query` 查询参数鉴权 |
| 受控预检 | `POST /api/v1/actions/prepare` | `prepareServiceAction` | Header（Custom / Bearer） | 评估冻结策略并签发一次性 `confirm_token`（写 `prepared` 审计） |
| 受控执行 | `POST /api/v1/actions/execute` | `executeServiceAction` | Header（Custom / Bearer） | 校验并原子消费 `confirm_token` 执行写操作（异常写 `blocked` 返回 `403`/`409`） |
| 审计流水 | `GET /api/v1/audit/operations` | `listAuditLogs` | Header（Custom / Bearer） | 按服务/状态/动作倒序检索不可变审计事件（无匹配返回 `[]`） |
| 演示重置 | `POST /api/v1/admin/reset` | `include_in_schema=False` | Header（Custom / Bearer） | 重置内存工单与服务状态回初始种子数据 |

### 鉴权拦截规则与 Dify 对齐
- **未传凭据 / 空令牌**：统一返回 `HTTP 401 Unauthorized`；
- **令牌错误或非法 Authorization 方案**：使用常时间比较校验，失败统一返回 `HTTP 403 Forbidden`；
- **服务端未配置 `NEBULAOPS_API_KEY`**：受保护路由全部拒绝访问并返回 `HTTP 503`（零默认硬编码密钥）；
- **Header 双兼容模式**：同时识别自定义头 `X-Nebula-Key: <TOKEN>`（对应 Dify `Header + Custom`）与标准 `Authorization: Bearer <TOKEN>`（对应 Dify `Header + Bearer`）；
- **Query 参数隔离模式**：`/api/v1/audit/query-auth-probe` 仅校验 URL 查询参数（默认 `?api_key=<TOKEN>`），即便同时附带合法请求头也会因缺少 Query 参数而返回 `401`。

---

## 2. 环境准备与快速使用

### 2.1 安装独立依赖（使用 `uv`）

```bash
cd examples/python-service-api
uv sync
```

### 2.2 配置环境变量（严禁提交真实 `.env`）

```bash
cp .env.example .env
```

按需在 `.env` 或当前终端环境导出：
- `NEBULAOPS_HOST`：监听地址（默认 `127.0.0.1`，供容器/局域网回调时可设为 `0.0.0.0`）
- `NEBULAOPS_PORT`：监听端口（默认 `8080`）
- `NEBULAOPS_PUBLIC_BASE_URL`：写入 OpenAPI `servers[0].url` 的访问基地址
- `NEBULAOPS_API_KEY`：Stage 4 OpenAPI 双鉴权共享测试令牌（不可留空）
- `DIFY_BASE_URL`：Stage 5 BFF 代理调用的 Dify Service API 基地址（如 `https://your-dify-domain.example.com/v1`）
- `DIFY_CHATFLOW_API_KEY` / `DIFY_WORKFLOW_API_KEY`：Dify 应用密钥占位符（仅服务端持有；留空时仅 `/bff/v1/*` 返回 `503`，不阻塞 Stage 4 启动）
- `NEBULAOPS_BFF_CLIENT_TOKEN`：可选前端调用 `/bff/v1/*` 时验证的客户端令牌（支持 `X-BFF-Token` 或 `Authorization: Bearer`）
- `DIFY_PROXY_TIMEOUT_SECONDS`：转发至上游 Dify 的流式读取超时（默认 `120` 秒）
- `NEBULAOPS_WEBHOOK_SECRET`：Stage 5 Phase C5 异步 Webhook 回调校验密钥（HMAC-SHA256 / 共享密钥；留空对 `/webhooks/v1/*` 返回 `503`）
- `NEBULAOPS_ACTION_TOKEN_TTL_SECONDS`：Stage 5 Phase C5（`05-07`）受控写操作 `confirm_token` 有效期（默认 `600` 秒）
- `DIFY_DOC_PIPELINE_API_KEY`：Stage 5 `run-doc-pipeline` 命令触发长文档流水线使用的 Dify 应用密钥占位符

### 2.3 Phase C4 / C5 内部扩展路由（均从 OpenAPI 工具 Schema 隐藏）

| 方法与路径 | 上游 / 用途 | 职责说明 |
| :--- | :--- | :--- |
| `GET /bff/v1/chatflow/parameters` | `GET /v1/parameters` | 拉取开场白、推荐问与输入参数 |
| `POST /bff/v1/chatflow/messages` | `POST /v1/chat-messages` | 支持 `streaming` 零缓冲 SSE 透传与 `blocking` 模式 |
| `POST /bff/v1/chatflow/tasks/{task_id}/stop` | `POST /v1/chat-messages/{task_id}/stop` | 中止进行中的流式生成任务 |
| `GET /bff/v1/chatflow/conversations` | `GET /v1/conversations` | 分页查询用户会话列表 |
| `DELETE /bff/v1/chatflow/conversations/{id}` | `DELETE /v1/conversations/{id}` | 删除指定历史会话 |
| `POST /bff/v1/chatflow/conversations/{id}/name` | `POST /v1/conversations/{id}/name` | 重命名或自动生成会话标题 |
| `GET /bff/v1/chatflow/history` | `GET /v1/messages` | 拉取会话上下文历史消息 |
| `POST /bff/v1/workflow/run` | `POST /v1/workflows/run` | 代理触发 Workflow（`streaming` / `blocking`） |
| `POST /bff/v1/workflow/tasks/{task_id}/stop` | `POST /v1/workflows/tasks/{task_id}/stop` | 中止运行中的 Workflow 任务 |
| `POST /webhooks/v1/dify-doc-callback` | Dify 工作流异步回调 | 校验 `X-Nebula-Signature`（HMAC-SHA256）/ `X-Nebula-Webhook-Secret`，按 `workflow_run_id` 幂等落盘，支持 `?simulate_error=503` |
| `GET /webhooks/v1/callbacks` | 回调查询与验收 | 查询已落盘长文档结构化提取结果，空集合返回 `[]` |

### 2.4 启动服务与导出 OpenAPI 3.1 Schema

```bash
# 1. 启动本地 OpenAPI 后端服务
uv run nebulaops-api serve

# 2. 按指定服务端地址导出符合 Dify 校验约束的 OpenAPI 3.1 Schema
uv run nebulaops-api export-openapi --server-url "http://127.0.0.1:8080"

# 3. 上传本地静态长文档夹具并一键触发 05-06 长文档解析工作流
uv run nebulaops-api run-doc-pipeline `
  --file fixtures/nebulaops-q4-ops-sla-review.md `
  --mode blocking --json
```

随仓已预生成标准文件 [nebulaops-openapi.json](./openapi/nebulaops-openapi.json)，导入 Dify 控制台自定义工具时可按实机可访问地址替换 `servers[0].url`。

---

## 3. 模块化目录与 Stage 5 扩展边界

```text
src/nebulaops_api/
├── config.py       # 环境变量、Service API 基地址与 CORS/超时配置解析
├── auth.py         # Stage 4 双鉴权与 Stage 5 BFF 客户端可选令牌校验
├── models.py       # OpenAPI 模型与 BFF 代理请求 Pydantic v2 模型
├── proxy_client.py # Dify Service API 异步客户端与零缓冲 SSE 透传封装
├── store.py        # 线程安全内存态状态与种子数据
├── app.py          # OpenAPI 3.1 应用工厂、CORS 中间件与测试传输注入缝
├── cli.py          # serve / export-openapi 命令行入口
└── routers/        # 按业务与阶段边界拆分的模块化路由注册中心（含 service_proxy）
```

> [!NOTE] 后续阶段扩展点
> `routers/__init__.py` 已按架构边界拆出集中路由注册函数：当前 Phase C4 已落地 `service_proxy` Router（`include_in_schema=False` 保持 Stage 4 导出 OpenAPI Schema 洁净），Phase C5 异步 Webhook 回调接收端将继续挂载在独立 `webhooks` 模块。

---

## 4. 自动化契约测试

工程内置基于 `FastAPI TestClient` 的零网络单元测试套件，覆盖 5 组业务接口、空安全集合、状态重置、`401/403` 双鉴权及 OpenAPI 3.1 Schema 约束：

```bash
uv run pytest
```
