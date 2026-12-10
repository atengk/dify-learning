---
title: MCP（Model Context Protocol）服务端与工具集成
description: 基于 Dify v1.20.0 原生双向 MCP 实测：完成 Streamable HTTP 服务端注册、Bearer 鉴权、ssrf_proxy /32 放行与复原、直调 MCP 工具节点与 Agent 节点自主调度对比，以及 Dify 应用暴露为 /mcp/server/<server_code>/mcp 端点并由外部 CLI 脚本完整验收。
order: 4
prev:
  text: Dify 1.x 插件生态架构与凭证治理
  link: /04-agent-and-tools/03-plugin-architecture-and-credentials
next:
  text: Workflow 发布为工具与多 Agent 协作模式
  link: /04-agent-and-tools/05-workflow-as-tool-and-multi-agent
---

# MCP（Model Context Protocol）服务端与工具集成

在上一篇拆解了 `plugin_daemon` 的插件包依赖治理之后，工程团队在接入企业内部诊断平台、运维系统或研发底座时往往面临另一个问题：**如何免开发打包 `.difypkg` 插件，即可按标准化协议双向打通 Dify 与外部系统？**

**Dify Community v1.20.0** 已完整内置 **原生双向 MCP（Model Context Protocol）** 支持：一方面可直接作为 **MCP Client** 接入遵循 Streamable HTTP / SSE 协议的外部 MCP Server 并挂载到工作流与智能体节点；另一方面也能把任意已发布的对话/工作流应用一键暴露为标准 **App-as-MCP-Server** 端点（`/mcp/server/<server_code>/mcp`），供 IDE、外部 Agent 或自动化脚本发现并调用。

---

## 1. 应用场景与双向架构全景

本篇依托仓库独立 Python 工程 `examples/python-mcp-server/`（官方 `mcp` Python SDK + `uv` 隔离），围绕 **NebulaOps（星云智算）故障排查与变更把关** 场景构建完整双向实测闭环：

- **下行方向（Dify as MCP Client）**：在本地主机启动自研 NebulaOps Streamable HTTP MCP Server（暴露 `search_sanitized_logs`、`get_compute_node_metrics`、`evaluate_change_precheck`），配置 `ssrf_proxy` `/32` 放行与 `Authorization: Bearer` 注入后接入 Dify，在同一 Workflow 画布内对比“普通 MCP 工具节点确定性直调”与“`Agent` 节点自主挑选工具调用”。
- **上行方向（Dify App as MCP Server）**：另建标准化告警研判工作流并在「访问入口」原生开启 MCP 服务，通过 `nebulaops-mcp verify-dify` 外部命令行客户端验证 `MCP-Protocol-Version` 协商、`initialize`、`notifications/initialized`、`tools/list` 与 `tools/call` 全流程，并实测 `server_code` 轮换与状态启停的即时生效机制。

```mermaid
flowchart LR
  subgraph ClientFlow["方向一：Dify 作为 MCP Client 调用外部工具服务"]
    WF1["Workflow (dify-learning-s4-mcp-client)"] -->|"普通 MCP 工具节点 / Agent 节点"| Proxy["ssrf_proxy (:3128 /32 临时放行)"]
    Proxy -->|"POST / GET / DELETE /mcp (Bearer 头)"| LocalMCP["NebulaOps MCP Server (:8081/mcp)"]
  end

  subgraph ServerFlow["方向二：Dify 应用暴露为标准 MCP Server"]
    ExtCLI["外部客户端 (nebulaops-mcp verify-dify)"] -->|"POST /mcp/server/YOUR_SERVER_CODE/mcp"| DifyMCP["Dify MCPAppApi (MCP-Protocol-Version)"]
    DifyMCP -->|"AppGeneration (InputSchema -> 结构化结果)"| WF2["Workflow (dify-learning-s4-mcp-server-app)"]
  end
```

---

## 2. 核心原理解析

### 2.1 原生双向 MCP 与早期社区插件选型演进

在 Dify 0.x 与早期 1.0 过渡期，开发者通常需要从 Marketplace 安装社区桥接插件（如 `junjiem/mcp_sse`、`hjlarry/mcp-server`）来间接使用或暴露 MCP。结合 Dify v1.20.0 实测与工程架构演进决策，新项目**全面优先采用原生双向能力**：

| 对比维度 | Dify v1.20.0 原生双向 MCP（主推） | 早期社区桥接插件（过渡方案） |
| :--- | :--- | :--- |
| **接入依赖与冷启动** | 内置在 Dify 核心（`integrations/tools/mcp`），免额外安装插件 `.venv` | 需依赖 `plugin_daemon` 拉取第三方包，受签名及网络影响 |
| **节点与协议形态** | 支持 `provider_type: mcp`，同时兼容普通工具节点与 `langgenius/agent` 节点 | 通常需通过插件 Action 工具参数透传 JSON 配置 |
| **应用暴露能力** | 「访问入口 → MCP 服务」原生提供 `/mcp/server/<server_code>/mcp`，支持 `server_code` 轮换 | 多为轮询/桥接外部服务或依赖独立 API Key 映射 |
| **协议覆盖** | Streamable HTTP（`/mcp`）与 SSE（`/sse`）自适应协商，支持自定义请求头与 OAuth | 早期插件多数仅适配旧版 SSE，缺少 `2025-06-18` 结构化返回 |

### 2.2 Streamable HTTP 路由规则与协议版本协商

核对 Dify v1.20.0 源码中的 `MCPClient` 与 `MCPAppApi` 实现，可以厘清客户端识别传输协议与服务端处理握手的精准细节：

1. **Dify MCP Client 传输路由机制**：
   - Dify 会解析 `server_url` 的路径末段（`path.rstrip("/").split("/")[-1]`）：
     - 若路径以 **`/mcp`** 结尾，直接采用 **Streamable HTTP** 传输（通过 `POST /mcp` 初始化获取可选 `mcp-session-id`，并行维护 `GET /mcp` SSE 长连接，发送 `notifications/initialized` 收 `HTTP 202`，最终通过 `DELETE /mcp` 优雅回收会话）；
     - 若路径以 **`/sse`** 结尾，直接采用旧版 SSE 传输；
     - 其他路径默认先试探 SSE，失败后再回退到 Streamable HTTP。
2. **Dify App-as-MCP-Server 版本协商与不透明错误处理**：
   - 服务端公开端点格式固定为 `POST /mcp/server/<server_code>/mcp`，当前支持的协议版本集合为 `{"2024-11-05", "2025-03-26", "2025-06-18"}`，默认假设版本为 `2025-03-26`；
   - 当客户端协商至 **`2025-06-18`** 时，Dify 在 `tools/list` 返回 `title` 与 `outputSchema`，并在 `tools/call` 同时填充 `content` 与 **`structuredContent`**；
   - 若后续请求头携带了不受支持的 `MCP-Protocol-Version`，Dify 返回 JSON-RPC 错误 `Unsupported MCP-Protocol-Version`；若 `server_code` 无效、已轮换或 MCP 开关已关闭，Dify 统一返回不透明的 **`HTTP 404`（`{"error":{"code":-32600,"message":"Server Not Found"}}`）**。

### 2.3 工作流直调 MCP 节点 vs `Agent` 节点（及返回结构差异）

- **工具引用机制**：工作流导出 DSL 中 MCP 提供方支持按**工作区 UUID** 或可读的 **`server_identifier`**（如 `nebulaops-mcp`）解析，且 `langgenius/agent` 插件（`> 0.0.1` 版本，本实验基线为 `0.0.52`）已放行 `type: mcp` 工具传入。
- **结构化输出键位差异（高频踩坑）**：当 MCP 工具以 Streamable HTTP 返回字典对象及 `structuredContent` 时，Dify 普通 `tool` 节点会把结果映射至 **`outputs.json`（`array[object]`）** 及同名顶层键，而 `outputs.text` 可能为空串；因此 End 节点引用直调 MCP 节点结构化数据时应绑定 <code v-pre>{{#1764000001002.json#}}</code>（或对应顶层字段）。

---

## 3. 分步实战操练

### 3.1 实战一（Dify as MCP Client）：自研 MCP 接入与双轨调度

#### 步骤 1：在隔离环境中启动 NebulaOps Streamable HTTP MCP Server

进入仓库独立子工程目录 `examples/python-mcp-server/`，按模板初始化环境并在宿主机网卡地址启动服务（供局域网 `local-vm` 中的 Dify 容器回调，使用完毕后立即关闭并收紧网段白名单）：

```powershell
cd examples/python-mcp-server
uv sync

# 1. 复制配置模板并在当前进程注入测试静态 Bearer 令牌（严禁留空或写入仓库文件）
Copy-Item .env.example .env
$env:NEBULAOPS_MCP_BEARER_TOKEN = "YOUR_NEBULAOPS_MCP_BEARER_TOKEN"

# 2. 启动 Streamable HTTP MCP Server（按实际实验宿主机局域网 IP 监听，端口 8081，路径 /mcp）
# 注意：跨主机内网访问时需通过 --allowed-hosts 配置真实 Host 或 "*"，避免官方 MCP SDK 拦截 Host 头返回 421
uv run nebulaops-mcp serve --host <YOUR_HOST_IP> --port 8081 --allowed-hosts "*"
```

#### 步骤 2：配置 `ssrf_proxy` `/32` 精准放行并验证鉴权拦截

与 Stage 4 第 2 篇 OpenAPI 工具一致，Dify 容器默认禁止访问私网地址。按最小权限原则登录实验主机仅放行宿主机单个 IP（`<YOUR_HOST_IP>/32`）：

```bash
# 1. 未放行前，从 api 容器经 ssrf_proxy 探测返回 HTTP 403 ERR_ACCESS_DENIED
docker exec docker-api-1 curl -sS -m 5 -i -x http://ssrf_proxy:3128 http://<YOUR_HOST_IP>:8081/healthz | head -n 6

# 2. 写入最小化 /32 白名单并热重建 ssrf_proxy
cd /opt/dify/docker
printf 'SSRF_PROXY_ALLOW_PRIVATE_IPS=<YOUR_HOST_IP>/32\n' > envs/infrastructure/ssrf-proxy.env
docker compose up -d ssrf_proxy

# 3. 核验存活探针 200 OK，且未带 Bearer 头的 /mcp 请求被返回 401 Unauthorized
docker exec docker-api-1 curl -sS -m 5 -i -x http://ssrf_proxy:3128 http://<YOUR_HOST_IP>:8081/healthz
docker exec docker-api-1 curl -sS -m 5 -i -x http://ssrf_proxy:3128 -X POST http://<YOUR_HOST_IP>:8081/mcp -H "Content-Type: application/json" -d '{}'
```

> [!TIP]
> 在本实验环境实测可见：`POST /mcp` 未携带凭据时会准确返回 `HTTP 401 Unauthorized`（`WWW-Authenticate: Bearer` 与 JSON 错误码 `missing_bearer_token`）。

#### 步骤 3：在控制台原生注册 MCP 提供方、验证 `401` 与请求头注入

1. 打开 Dify 控制台 **「集成 → 工具 → MCP → 添加 MCP 服务 (HTTP)」**：
   - **服务端点 URL**：`http://<YOUR_HOST_IP>:8081/mcp`
   - **名称**：`NebulaOps 诊断 MCP`
   - **服务器标识符**：`nebulaops-mcp`（工作区唯一标识，建议与 DSL 引用保持一致）
2. **认证错误与正确配置对照**：
   - **未配置请求头直接保存**：由于服务端拦截返回 `401` + `WWW-Authenticate: Bearer`，Dify 客户端在默认开启 **“使用动态客户端注册”** 时会自动试探 `/.well-known/oauth-protected-resource` 与 `/.well-known/openid-configuration`，随即提示 `Failed to discover OAuth metadata from server`，卡片停留在 **需要授权**；
   - **配置自定义静态 Bearer 请求头**：点击卡片右上角 **「更多 → 修改」**，切到 **「请求头」** 页签点击 **「添加请求头」**，填入键名 `Authorization` 与值 `Bearer YOUR_NEBULAOPS_MCP_BEARER_TOKEN` 后保存（再次编辑时，Dify 会出于安全考虑将历史头值统一掩码处理）。
3. 授权通过后，抽屉状态变为 **已授权** 并列出全部 3 个工具，点击 **「更新」** 即可实时同步最新 Tool Schema：

![Dify 控制台原生 MCP 服务已授权并发现 NebulaOps 3 个诊断工具](./assets/mcp-provider-registered.png)

接着使用 `difyctl` 从命令行复核工作区已注册的 MCP 工具元数据与现成 `node_data`（重点留意导出结构中的 `provider_id: "nebulaops-mcp"` 与 `tool_node_version: "2"`）：

```powershell
difyctl get tool --provider-type mcp --json
```

#### 步骤 4：运行直调 MCP vs `Agent` 节点双轨 Workflow 并对比轨迹

使用仓库归档模板 `dsl/04-agent/04-mcp-client-workflow.yml`（应用名 `dify-learning-s4-mcp-client`，包含 **开始 → 并行（MCP 直调变更前检 vs Agent 自主调度 MCP 工具）→ 结束**），执行静态合法性检查并导入运行：

```powershell
# 1. 静态校验 DSL（输出 valid: true, issues: []）
$dsl = [System.IO.File]::ReadAllText(
  "$PWD\dsl\04-agent\04-mcp-client-workflow.yml",
  [System.Text.UTF8Encoding]::new($false)
)
@{ yaml_content = $dsl } | ConvertTo-Json -Compress |
  difyctl check console_app dsl --input "@-" --json

# 2. 导入并创建工作流应用（后续可使用返回的 app_id 运行草稿测试并发布）
@{ mode = "yaml-content"; yaml_content = $dsl } | ConvertTo-Json -Compress |
  difyctl import console_app dsl --input "@-" --json
```

> [!IMPORTANT] 跨工作区冷导入重绑定前置步骤
> 若将 `dsl/04-agent/04-mcp-client-workflow.yml` 导入全新的 Dify 工作区或跨环境迁移，请先完成两项前置准备：
> 1. 确认目标工作区已安装 `langgenius/agent` 插件（若缺少，按第 3 篇 `difyctl check console_app dependency` + `install plugin` 补齐）；
> 2. 确保目标工作区已先注册服务器标识符（`server_identifier`）为 **`nebulaops-mcp`** 的 MCP 服务并授权成功（或在导入画布后点击工具节点与 Agent 节点工具箱手动重选一次对应的 MCP 工具）。

准备好输入参数文件 `mcp-client-run.json` 执行真实跑通：

```json
{
  "app_id": "<APP_ID>",
  "inputs": {
    "service_name": "inference-gateway",
    "triage_goal": "请按步骤排查：1）检索 inference-gateway 的 ERROR 级别脱敏日志；2）查询计算节点 nebula-gpu-02 的 GPU 负载与显存指标；3）评估 inference-gateway 是否允许执行 rolling-restart 变更，并用简洁中文汇总排障建议。"
  }
}
```

```powershell
difyctl test console_app workflow --input "@mcp-client-run.json" --json
```

实测两条并行支路展现出鲜明工程差异：

- **支路 A（普通 MCP 工具节点 `MCP 直调变更前检`）**：直接绑定 <code v-pre>{{#1764000001001.service_name#}}</code> 调用 `evaluate_change_precheck`，耗时 **`925.250 ms`**、**`0` LLM Token 消耗**，确定性输出 `direct_mcp_json`（`decision: "BLOCKED"`、`DEGRADED-GUARD-2026-W50`）；
- **支路 B（`Agent` 节点 `FunctionCalling` on `qwen3.8-flash`）**：面对模糊自然语言排障目标，经过 `3` 个 Round（`3.333 s` → `2.648 s` → `6.012 s`，节点总耗时 `15.917 s`，消耗 **`4,257` Tokens**）自主在首轮并行发起 `search_sanitized_logs` 与 `get_compute_node_metrics`，第二轮衔接 `evaluate_change_precheck`，最终定位到 `nebula-gpu-02`（H800 GPU 利用率 `91.8%`、显存 `572.2 / 640 GiB`）与 `Upstream streaming pool timeout` 的因果关联。

在控制台追踪面板中可直观看到全流程与 `ROUND 1 ~ ROUND 3` 决策轨迹：

![MCP Client 工作流双轨对比画布与 Agent 三轮工具调度追踪](./assets/mcp-client-workflow-run.png)

---

### 3.2 实战二（Dify App as MCP Server）：发布端点与外部客户端验收

#### 步骤 1：导入发布待暴露工作流并开启「MCP 服务」

使用仓库脱敏模板 `dsl/04-agent/04-dify-mcp-server-workflow.yml`（应用名 `dify-learning-s4-mcp-server-app`，结构为 **开始** `service_name` / `severity` / `alert_summary` → **告警研判 (LLM `qwen3.8-flash`)** → **结束**）。该工作流零外部局域网工具依赖，任何环境冷导入后均可直接测试运行：

1. 检查并导入 DSL 后，先执行一次草稿测试（实测 `status: "ended"`, `total_tokens: 205`），再执行 `difyctl publish console_app --app-id "<APP_ID>" --marked-name "v1.0-s4-04-server" --json` 发布正式版本；
2. 进入该应用的左侧导航 **「访问入口 → 内置 → MCP 服务」**，打开开关并填写对外描述以及 3 个入参（`service_name`、`severity`、`alert_summary`）的语义说明后保存，状态切换为 **服务中** 并生成端点地址 `https://your-dify-domain.example.com/mcp/server/YOUR_SERVER_CODE/mcp`：

![Dify 应用访问入口中开启 MCP 服务开关与服务端点配置页面](./assets/dify-mcp-server-access-point.png)

#### 步骤 2：使用 `nebulaops-mcp verify-dify` 外部脚本全链路验收

无需修改 Dify 服务端源码，在 `examples/python-mcp-server/` 下直接向刚刚开启的 Dify MCP 端点发起全链路验收：

`dify-mcp-call-args.json`：

```json
{
  "service_name": "inference-gateway",
  "severity": "P1",
  "alert_summary": "上游流式连接池 15s 超时，节点 nebula-gpu-02 显存达 89.4%"
}
```

```powershell
cd examples/python-mcp-server
uv run nebulaops-mcp verify-dify `
  --url "https://your-dify-domain.example.com/mcp/server/YOUR_SERVER_CODE/mcp" `
  --arguments "@dify-mcp-call-args.json" `
  --json
```

实测客户端依次完成 `initialize`、`notifications/initialized`、`tools/list` 与 `tools/call` 并返回结构化验收报告：

- `negotiated_protocol_version`: `"2025-06-18"`、`server_info`: `{"name": "Dify", "version": "1.20.0"}`；
- `notification_status_code`: **`202`**；
- `tools[0]`: 暴露 `dify-learning-s4-mcp-server-app`，`input_schema` 准确还原了我们在 Start 节点与 MCP 弹窗定义的字段及 `severity` 枚举 `["P1", "P2", "P3"]`，并附带 `output_schema: {"type": "object"}`；
- `tool_call_result`: 同时回传 `text_items` 与 **`structured_content`**（包含 `advice`、`service_name`、`severity` 完整研判结论）。

#### 步骤 3：实测 `server_code` 密钥轮换与服务开关启停

Dify 的 App-as-MCP-Server URL 中的 `server_code` 即访问凭据。在生产发生泄露或周期轮换时：

1. 点击「MCP 服务」卡片中的 **「重新生成」** 并确认弹窗（`当前 URL 将立即失效`），生成新的 `NEW_SERVER_CODE`；
2. 分别使用旧地址与新地址执行 `verify-dify --skip-call` 对比：

```powershell
# 旧 server_code 立即被拒绝，返回 HTTP 404 Server Not Found (exit code 1)
uv run nebulaops-mcp verify-dify `
  --url "https://your-dify-domain.example.com/mcp/server/OLD_SERVER_CODE/mcp" `
  --skip-call

# 新 server_code 立即正常握手与枚举工具 (exit code 0)
uv run nebulaops-mcp verify-dify `
  --url "https://your-dify-domain.example.com/mcp/server/NEW_SERVER_CODE/mcp" `
  --skip-call --json
```

同样地，当页面上将 **「MCP 服务」** 开关切换为停用时，即便是有效 `NEW_SERVER_CODE` 也会立刻返回 `HTTP 404`（`{"error":{"code":-32600,"message":"Server Not Found"},"id":1,"jsonrpc":"2.0"}`）。

---

### 3.3 验收收尾：复原 `ssrf_proxy` 默认安全策略

全部联调与截图验证完成后，切记立即清理实验主机的临时 `/32` 放行规则并停止本地调试进程：

```bash
cd /opt/dify/docker
rm -f envs/infrastructure/ssrf-proxy.env
docker compose up -d ssrf_proxy

# 确认已恢复默认私网拦截（HTTP 403 ERR_ACCESS_DENIED）
docker exec docker-api-1 curl -sS -m 5 -i -x http://ssrf_proxy:3128 http://<YOUR_HOST_IP>:8081/healthz | head -n 6
```

---

## 4. 生产注意事项与常见排错

| 常见问题现象 | 根因定位 | 生产级处置策略 |
| :--- | :--- | :--- |
| **内网/容器回调自建 MCP 报 `421 Invalid Host header`** | 官方 `mcp` Python SDK 默认启用 `TransportSecuritySettings` DNS Rebinding 防护，仅放行 `127.0.0.1` 与 `localhost` | 通过 `NEBULAOPS_MCP_ALLOWED_HOSTS` 显式列出合法域名/端口白名单（仅离线本地调试可传 `*`） |
| **注册 HTTP MCP 时报 `Failed to discover OAuth metadata`** | 目标服务端返回 `401` 且请求头未填写 Static Bearer Token，触发 Dify 按 OAuth 规范嗅探 `/.well-known/*` 元数据失败 | 在「请求头」页签添加 `Authorization: Bearer <token>` 后重新保存授权并点击「更新」刷新工具列表 |
| **直调 MCP 工具节点下游引用 `outputs.text` 为空** | MCP 工具通过 `structuredContent` 返回 JSON 结构化结果时，Dify 将对象写入 `outputs.json`（`array[object]`） | 下游 End/LLM 节点改为绑定工具节点的 `json` 变量（<code v-pre>{{#node_id.json#}}</code>）或同名导出字段 |
| **`server_code` 泄露风险与权限管控** | Dify 原生 App-as-MCP-Server 端点默认以随机 16 位 `server_code` 作为访问凭证，未额外绑定每用户 Header | 仅通过 TLS 反向代理/网关暴露给受信任调用方；疑似泄露立即在「访问入口 → 重新生成」轮换并作废旧 URL |
| **测试完毕忘记清理 `ssrf_proxy` 白名单** | 残留的私网允许规则会持续允许工作流/MCP 探测宿主机局域网端口 | 将 `rm -f envs/infrastructure/ssrf-proxy.env && docker compose up -d ssrf_proxy` 作为联调收尾标准检查项 |
