# NebulaOps OpenAPI 工具后端工程（`examples/python-service-api`）

> 本工程遵循仓库 [ADR-0003](../../docs/adr/0003-co-located-dsl-and-isolated-examples.md) 与 [ADR-0004](../../docs/adr/0004-stage4-agent-dual-track-and-native-mcp.md) 独立依赖隔离决策，专用于 **Dify Learning Stage 4**（第 2 篇自定义 OpenAPI 工具实战、第 5 篇多工具 Supervisor 协作）提供可确定性复现的外部 REST 服务底座。

---

## 1. 业务端点与双鉴权矩阵

围绕虚构企业 **星云智算（NebulaOps）** 运维值班场景暴露 5 组业务端点（共 7 个公开 OpenAPI Operation，远低于 Dify 单提供方 100 接口上限）及 1 个隐藏重置端点：

| 分组 | 方法与路径 | `operationId` | 鉴权方式 | 核心职责 |
| :--- | :--- | :--- | :--- | :--- |
| 系统探针 | `GET /healthz` | `getSystemHealth` | 免鉴权 | 检查服务存活与当前内存工单数 |
| 服务目录 | `GET /api/v1/services` | `listServices` | Header（Custom / Bearer） | 列举已知核心服务健康状态与主值班人 |
| 服务状态 | `GET /api/v1/services/{service_name}/status` | `getServiceStatus` | Header（Custom / Bearer） | 查询指定服务错误率、P95 延迟与值班通道 |
| 工单查询 | `GET /api/v1/tickets` | `listOpsTickets` | Header（Custom / Bearer） | 按服务/状态/级别检索工单，无匹配返回 `[]` |
| 工单创建 | `POST /api/v1/tickets` | `createOpsTicket` | Header（Custom / Bearer） | 创建新工单（自动分配 `INC-2026-xxxx`） |
| 变更窗口 | `GET /api/v1/change-windows/check` | `checkChangeFreezeWindow` | Header（Custom / Bearer） | 核查目标服务是否处于变更冻结窗口 |
| 审计探针 | `GET /api/v1/audit/query-auth-probe` | `verifyQueryParamAuth` | **Query Param**（`?api_key=`） | 专项验证 Dify `api_key_query` 查询参数鉴权 |
| 演示重置 | `POST /api/v1/admin/reset` | `include_in_schema=False` | Header（Custom / Bearer） | 重置内存工单回初始种子状态 |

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
- `NEBULAOPS_API_KEY`：双鉴权共享测试令牌（不可留空）

### 2.3 启动服务与导出 OpenAPI 3.1 Schema

```bash
# 1. 启动本地 OpenAPI 后端服务
uv run nebulaops-api serve

# 2. 按指定服务端地址导出符合 Dify 校验约束的 OpenAPI 3.1 Schema
uv run nebulaops-api export-openapi --server-url "http://127.0.0.1:8080"
```

随仓已预生成标准文件 [nebulaops-openapi.json](./openapi/nebulaops-openapi.json)，导入 Dify 控制台自定义工具时可按实机可访问地址替换 `servers[0].url`。

---

## 3. 模块化目录与 Stage 5 扩展边界

```text
src/nebulaops_api/
├── config.py     # 环境变量与服务基地址配置解析
├── auth.py       # Custom Header / Bearer / Query 参数鉴权依赖
├── models.py     # Dify Schema 兼容的 Pydantic v2 请求响应模型
├── store.py      # 线程安全内存态状态与种子数据
├── app.py        # OpenAPI 3.1 应用工厂与非空 servers 注入
├── cli.py        # serve / export-openapi 命令行入口
└── routers/      # 按业务与阶段边界拆分的模块化路由注册中心
```

> [!NOTE] 后续阶段扩展点
> `routers/__init__.py` 已按架构边界拆出集中路由注册函数：后续 Stage 5（Phase C4 Service API SSE 流式代理与 Phase C5 异步 Webhook 回调接收端）将在独立 `service_proxy` / `webhooks` 路由模块挂载，而不混入当前 OpenAPI 工具分组。

---

## 4. 自动化契约测试

工程内置基于 `FastAPI TestClient` 的零网络单元测试套件，覆盖 5 组业务接口、空安全集合、状态重置、`401/403` 双鉴权及 OpenAPI 3.1 Schema 约束：

```bash
uv run pytest
```
