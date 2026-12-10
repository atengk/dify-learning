# NebulaOps MCP Server 与 Dify MCP 验收工程（`examples/python-mcp-server`）

> 本工程遵循仓库 [ADR-0003](../../docs/adr/0003-co-located-dsl-and-isolated-examples.md) 与 [ADR-0004](../../docs/adr/0004-stage4-agent-dual-track-and-native-mcp.md) 独立依赖隔离决策，基于官方 `mcp` Python SDK（`>=1.9.0,<2.0.0`）与 `uv` 管理依赖，为 **Dify Learning Stage 4 第 4 篇原生双向 MCP 集成** 提供可独立运行的自定义 MCP Server 及 Dify App-as-MCP-Server 外部验收工具。

---

## 1. 核心能力与工具清单

### 1.1 Streamable HTTP MCP Server（默认端口 `8081`，路径 `/mcp`）

服务端在统一端点 `/mcp` 上暴露 Streamable HTTP 传输协议，同时提供免鉴权存活探针 `GET /healthz`。所有 `/mcp` 请求均受纯 ASGI `BearerAuthMiddleware` 保护：

- **未配置 `NEBULAOPS_MCP_BEARER_TOKEN`**：受保护路由强制 fail-closed 返回 `HTTP 503`；
- **缺失或空白 `Authorization` 头**：返回 `HTTP 401` 与 `WWW-Authenticate: Bearer`；
- **非 Bearer 方案或令牌不匹配**：使用常时间比较校验，统一返回 `HTTP 403`。

内置 3 个面向星云智算（NebulaOps）故障排查场景的标准化诊断工具：

| MCP 工具名 | 核心参数 | 业务职责与空安全保证 |
| :--- | :--- | :--- |
| `search_sanitized_logs` | `service_name`, `level` (`ALL`/`INFO`/`WARN`/`ERROR`), `keyword`, `limit` | 检索已脱敏运行日志（含 `[REDACTED]`、`[MASKED_IP]`、`[MASKED_UID]`），无匹配统一返回空列表 `logs: []` |
| `get_compute_node_metrics` | `node_id`, `cluster` | 查询计算节点与 GPU（A100/H800）CPU、内存、GPU 利用率与显存快照；无匹配返回 `nodes: []` |
| `evaluate_change_precheck` | `service_name`, `change_type`, `target_version` | 结合服务健康指标与变更冻结窗口输出前置校验决策（`APPROVED` / `BLOCKED` / `MANUAL_REVIEW` / `UNKNOWN_SERVICE`） |

### 1.2 外部 Dify App-as-MCP-Server 命令行验收客户端（`verify-dify`）

针对 Dify 原生发布的应用 MCP 端点（`/mcp/server/<server_code>/mcp`）按协议顺序完成全链路验证：

1. 发送 `initialize` 进行 `protocolVersion` 协商（默认请求 `2025-06-18`）；
2. 附带 `MCP-Protocol-Version`（以及可选 `mcp-session-id`）发送 `notifications/initialized`（校验 `HTTP 202`）；
3. 执行 `tools/list` 枚举应用导出工具及其 `inputSchema` / `outputSchema`；
4. 按 `--tool-name`（或自动选中唯一工具）与 `--arguments` 执行 `tools/call`，兼容解析 `application/json` 与 `text/event-stream` 响应并提取 `structuredContent`。

---

## 2. 环境准备与快速使用

### 2.1 安装隔离依赖

```bash
cd examples/python-mcp-server
uv sync
```

### 2.2 配置环境变量（严禁提交真实 `.env`）

```bash
cp .env.example .env
```

按需设置环境变量：

- `NEBULAOPS_MCP_HOST`：监听地址（默认 `127.0.0.1`，供容器/局域网 Dify 访问时可设为 `0.0.0.0`）；
- `NEBULAOPS_MCP_PORT`：监听端口（默认 `8081`）；
- `NEBULAOPS_MCP_PATH`：MCP 挂载路径（默认 `/mcp`）；
- `NEBULAOPS_MCP_BEARER_TOKEN`：静态 Bearer 鉴权令牌（严禁留空）；
- `NEBULAOPS_MCP_ALLOWED_HOSTS`：Host 白名单（默认 `127.0.0.1:*,localhost:*`，局域网联调可按需配置实际访问 Host 或 `*`）。

### 2.3 启动 MCP 服务端与验收 Dify 端点

```bash
# 1. 启动自定义 Streamable HTTP MCP Server
uv run nebulaops-mcp serve

# 2. 对外发布的 Dify App-as-MCP-Server 执行只读握手与工具发现（跳过调用）
uv run nebulaops-mcp verify-dify `
  --url "https://your-dify-domain.example.com/mcp/server/YOUR_SERVER_CODE/mcp" `
  --skip-call

# 3. 完整执行 Dify 工具端到端调用并输出结构化 JSON 报告
uv run nebulaops-mcp verify-dify `
  --url "https://your-dify-domain.example.com/mcp/server/YOUR_SERVER_CODE/mcp" `
  --arguments '{"query": "检查 gpu-scheduler 变更前置状态"}' `
  --json
```

---

## 3. 目录结构与零网络单元测试

```text
src/nebulaops_mcp/
├── config.py       # 环境变量、Host 白名单策略与端口规范化校验
├── auth.py         # 纯 ASGI 静态 Authorization: Bearer 门禁（fail-closed 503）
├── data.py         # NebulaOps 脱敏日志、GPU 算力快照与变更前置检查规则
├── tools.py        # FastMCP 3 工具注册与 /healthz 探针路由
├── server.py       # Starlette Streamable HTTP + BearerAuthMiddleware 装配工厂
├── dify_client.py  # 外部 Dify App-as-MCP-Server 协商调用客户端（JSON + SSE）
└── cli.py          # nebulaops-mcp serve / verify-dify 命令行入口
```

运行零网络自动化单元测试（覆盖 Bearer 鉴权拦截、ASGI `/mcp` 真实 Streamable HTTP 客户端握手调用、3 个工具契约与 `DifyMcpEndpointVerifier` 离线 Mock 传输测试）：

```bash
uv run pytest
```
