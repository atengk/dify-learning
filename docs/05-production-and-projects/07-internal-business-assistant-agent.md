---
title: 【项目实战三】企业内部业务助手智能体
description: 基于 Dify v1.20.0 实测交付企业内部业务助手智能体：在带 MemoryConfig 的 Chatflow Agent 中协同只读 Streamable HTTP MCP 诊断工具与 10 接口 OpenAPI 运维后端，落地 prepare -> confirm_token -> execute 两阶段写操作确认护栏、403/409 越权重放拦截与不可变审计闭环。
order: 7
prev:
  text: 【项目实战二】自动化长文档解析与结构化提取流水线
  link: /05-production-and-projects/06-long-document-extraction-pipeline
next: false
---

# 【项目实战三】企业内部业务助手智能体

<div class="flex flex-wrap items-center gap-2 my-4">
  <VpBadge type="tip" text="项目实战三" />
  <VpBadge type="info" text="Dify v1.20.0 实测" />
  <VpBadge type="success" text="已发布" />
</div>

> **实机验证基线**：本篇实战围绕独立只读 MCP 服务 `examples/python-mcp-server/`（`:8081`）、独立 OpenAPI 运维后端 `examples/python-service-api/`（`:8080`，已扩展至 `10` 个 OpenAPI 3.1 Operation）与归档 **应用编排定义 (`DSL`)** `dsl/05-projects/07-business-assistant-chatflow.yml` 展开；所有跨工具协同诊断、未预检 `403` 拦截、`MemoryConfig` 两阶段确认执行、已消费令牌 `409` 重放拦截及不可变审计日志均已在 **本地实验环境 (`Local Lab Environment`)**（Dify Community `v1.20.0` + `difyctl`）真机联调通过，全部凭据与内网地址已脱敏。

---

## 1. 应用场景与架构设计

结合 [第 5 篇：企业私有知识库智能客服系统](./05-enterprise-kb-customer-support.md)（对外访客有状态接待）与 [第 6 篇：自动化长文档解析与结构化提取流水线](./06-long-document-extraction-pipeline.md)（后台无状态并行批处理），Stage 5 的第三类高频企业场景是**面向内部研发/SRE 团队的「企业内部业务助手智能体」**。

这类智能体不仅需要查证只读日志与算力监控，更常需要触发配额扩容（`scale_quota`）、维护窗口切换（`toggle_maintenance`）或故障升级（`escalate_incident`）等**有状态写操作**。工程设计必须守住四条底线：

1. **只读探查与受控写入物理隔离**：高自由度的日志检视、GPU 显存探测与发布前风险评估收敛在**无副作用只读 MCP 服务**；所有服务状态变更、变更冻结窗口校验与审计落盘收敛在**受双鉴权与状态机保护的 OpenAPI 后端**；
2. **禁止依靠模型提示词自觉防护**：Prompt 约束极易被多轮上下文诱导或工具幻觉绕过；必须由后端强制执行 `prepare -> confirm_token -> execute` 两阶段令牌校验及 `(service_name, action_type, target_value)` 原子参数绑定；
3. **多轮对话记忆无缝衔接确认体验**：依托 **对话流 (`Chatflow`)** 内 `Agent` 节点的 `MemoryConfig`（滑窗 `size: 8`）跨轮保留预检返回的 `confirm_token` 与 `proposal_id`，值班人员确认风险后无需手动复制粘贴长令牌；
4. **全通道一致护栏与不可变审计追溯**：无论经 Dify 控制台预览、WebApp、`Service API` 还是 `difyctl` 发起调用，所有预检草案（`prepared`）、越权/重放拦截（`blocked`）与最终变更（`executed`）均按时间倒序 append-only 记入审计流水，且令牌始终仅保留脱敏摘要（如 `cfm_Bp***K4hn`）。

依据 [ADR-0005](../adr/0005-phase-c5-project-boundaries-and-guardrails.md)，整体协同拓扑如下：

```mermaid
flowchart LR
  User["企业内部运维/研发用户<br/>(控制台 / WebApp / Service API / difyctl)"] -->|"sys.query (多轮会话)"| Start["开始节点<br/>(start_node)"]
  Start --> Agent["企业业务助手智能体<br/>(biz_assistant_agent · qwen4-max<br/>FunctionCalling · MemoryConfig window=8)"]

  subgraph MCP["只读诊断层：examples/python-mcp-server (:8081/mcp · Bearer)"]
    direction TB
    M1["search_sanitized_logs"]
    M2["get_compute_node_metrics"]
    M3["evaluate_change_precheck"]
  end

  subgraph OpenAPI["OpenAPI 运维与护栏层：examples/python-service-api (:8080 · X-Nebula-Key)"]
    direction TB
    O_Read["只读工具组 (4个)<br/>listServices / getServiceStatus<br/>checkChangeFreezeWindow / listOpsTickets"]
    O_Prep["Stage 1 预检签发<br/>prepareServiceAction<br/>(校验参数 + 冻结检查 -> confirm_token)"]
    O_Exec["Stage 2 原子受控执行<br/>executeServiceAction<br/>(绑定校验 -> 403 / 409 / 200)"]
    O_Audit["不可变审计查询<br/>listAuditLogs<br/>(prepared / blocked / executed)"]
  end

  Agent <-->|"Streamable HTTP"| MCP
  Agent <-->|"HTTP + JSON"| O_Read
  Agent -->|"1. 生成草案 PRP-*"| O_Prep
  Agent -->|"2. 次轮携带记忆令牌确认执行"| O_Exec
  Agent -->|"3. 核验完整变更流水"| O_Audit
  Agent -->|"biz_assistant_agent.text"| Answer["输出助手回复<br/>(answer_node)"]
```

一次包含「预检 → 记忆确认执行 → 旧令牌重放拦截」的多轮时序如下：

```mermaid
sequenceDiagram
  autonumber
  participant Ops as "值班工程师"
  participant Agent as "Chatflow Agent (MemoryConfig=8)"
  participant MCP as "nebulaops-mcp (:8081)"
  participant API as "nebulaops-ops-api (:8080)"

  Note over Ops,Agent: "Turn 1 · 只读诊断 + 预检生成 confirm_token"
  Ops->>Agent: "查 inference-gateway 日志/GPU，并预检 vector-db 切换 maintenance"
  Agent->>MCP: "search_sanitized_logs / get_compute_node_metrics"
  MCP-->>Agent: "gateway-east-b-02 超时日志与 GPU 89.4% 显存负载"
  Agent->>API: "getServiceStatus + checkChangeFreezeWindow + prepareServiceAction"
  API-->>Agent: "PRP-2026-0001 + confirm_token + 审计 OPA-2026-0002 (prepared)"
  Agent-->>Ops: "呈现风险摘要与 confirm_token，等待明确确认"

  Note over Ops,Agent: "Turn 2 · 对话记忆承载 confirm_token 原子执行"
  Ops->>Agent: "我已核对风险并确认执行，请切换 vector-db 为 maintenance 并核验"
  Agent->>Agent: "从 MemoryConfig (size=8) 检索 Turn 1 的 confirm_token"
  Agent->>API: "executeServiceAction(vector-db, toggle_maintenance, maintenance, confirm_token)"
  API-->>Agent: "200 OK (executed=true, OPA-2026-0003, cfm_Bp***K4hn)"
  Agent->>API: "listAuditLogs + getServiceStatus(vector-db)"
  API-->>Agent: "vector-db 当前 health=maintenance"
  Agent-->>Ops: "汇报执行结果、审计记录与最新服务状态"

  Note over Ops,API: "Turn 3 · 重放已消费旧令牌演练"
  Ops->>Agent: "携带同一旧 confirm_token 再次调用 executeServiceAction"
  Agent->>API: "executeServiceAction(..., 已消费 confirm_token)"
  API-->>Agent: "409 Conflict + 追加 OPA-2026-0004 (outcome=blocked)"
  Agent->>API: "listAuditLogs"
  API-->>Agent: "返回 4 条完整不可变审计链路 (OPA-2026-0004..0001)"
```

---

## 2. 核心原理解析

### 2.1 MCP 与 OpenAPI 职责分工及平坦 Schema 设计

| 工具接入方式 | 承载服务 | 工具清单 | 职责边界与鉴权方式 |
| :--- | :--- | :--- | :--- |
| **原生 MCP (`Streamable HTTP`)** | `examples/python-mcp-server/` (`:8081/mcp`) | `search_sanitized_logs`、`get_compute_node_metrics`、`evaluate_change_precheck` | **纯只读遥测与发布前检**，绝不持有集群写权限；通过 `Authorization: Bearer <token>` 与 DNS Rebinding `Host` 白名单防护 |
| **自定义 OpenAPI 3.1** | `examples/python-service-api/` (`:8080`) | 全量导出 **10** 个 Operation；本实战 `Agent` 节点精选绑定 **7** 个核心工具（只读 4 个 + 写护栏/审计 3 个） | **业务目录、只读检查与受控状态变更**；统一走 `X-Nebula-Key` 自定义请求头鉴权 |

为什么 `examples/python-service-api/` 导出了 `10` 个接口，但 `07-business-assistant-chatflow.yml` 在 `Agent` 中精挑 `7` 个绑定？
- Stage 4 基础版中的 `getSystemHealth`（探活）、`createOpsTicket`（直接建工单）与 `verifyQueryParamAuth`（Query 鉴权探针）继续完整保留在 `openapi/nebulaops-openapi.json`，保证 Stage 4 既有用例向后兼容；
- 在业务助手智能体中仅挂载 `listServices`、`getServiceStatus`、`checkChangeFreezeWindow`、`listOpsTickets` 与 `prepareServiceAction`、`executeServiceAction`、`listAuditLogs`，避免无关探针接口干扰模型 `FunctionCalling` 工具路由；
- 所有新增写操作与审计接口（`POST /api/v1/actions/prepare`、`POST /api/v1/actions/execute`、`GET /api/v1/audit/operations`）严格遵循 **OpenAPI 3.1 平坦基本类型契约**（全部为显式 `str`、`int`、`Optional[str]`，不使用复杂多态 `anyOf`/`oneOf` 嵌套体），确保 Dify 解析器导入零警告、大模型填参零偏差。

### 2.2 两阶段写操作状态机与后端硬拦截

在 `examples/python-service-api/src/nebulaops_api/store.py` 与 `routers/actions.py` 中，受控写操作（支持 `scale_quota`、`toggle_maintenance`、`escalate_incident`）由服务端状态机强制托底：

1. **阶段一 `prepareServiceAction`**：校验目标服务存在且 `action_type` 合法后，同步检查该服务变更冻结窗口（如 `Degraded-Guard-Freeze`），生成唯一草案号 `PRP-2026-*` 与带时效的一次性 `confirm_token`（有效期由 `NEBULAOPS_ACTION_TOKEN_TTL_SECONDS=600` 控制），将令牌**原子绑定**到三元组 `(service_name, action_type, target_value)`，同时追加一条 `outcome="prepared"` 审计记录（`OPA-2026-*`）；
2. **阶段二 `executeServiceAction`**：严格校验传入的 `confirm_token`：
   - **缺失 / 伪造 / 已过期 / 三元组参数被篡改**：直接拒绝并返回 **`HTTP 403 Forbidden`**，同时向审计日志追加 `outcome="blocked"` 记录（如 `proposal_id="(missing)"`、`token_preview="(none)"`），业务状态保持零修改；
   - **重复提交已消费令牌**：令牌具备单次消费幂等互斥语义，二次重放直接拦截并返回 **`HTTP 409 Conflict`**，同时追加 `outcome="blocked"` 记录，确保网络重试或模型重复调用不会引发二次变更；
   - **校验通过**：原子消费令牌、执行对应服务状态或配额修改、追加 `outcome="executed"` 记录并返回脱敏摘要 `cfm_Bp***K4hn`。

> [!NOTE]
> 请区分「生产强制拒绝策略」与「本实战中的安全测试例外规则」：在正常业务下，`biz_assistant_agent` 系统提示词禁止在未收到人工二次确认前调用 `executeServiceAction`；仅为在单会话中现场演示并验证服务端 `403`/`409` 防线真实有效，提示词第 3 条显式允许在用户**明确要求执行越权/重放验收演练**时透传参数试调一次，以真实触发后端硬拦截并将 `blocked` 审计结果如实呈现给审计员。

### 2.3 原生 `Human Input` 节点与后端 `confirm_token` 边界客观对照

Dify `v1.20.0` 引入了原生的 **人工输入 (`Human Input`)** 工作流节点，不少开发者会疑惑：**为什么不直接用 `Human Input` 替代后端 `confirm_token` 护栏？** 结合本地 `Dify v1.20.0` 源码（`controllers/service_api/__init__.py`、`controllers/service_api/app/human_input_form.py`、`core/workflow/human_input_policy.py`、`controllers/openapi/app_run.py`）与 [ADR-0005](../adr/0005-phase-c5-project-boundaries-and-guardrails.md)，两者的工程边界非常清晰：

| 对比维度 | Dify 原生 `Human Input` 节点 | 本实战后端 `confirm_token` 状态机 |
| :--- | :--- | :--- |
| **拦截粒度与位置** | 仅作为工作流 DAG 图节点，暂停在 **`Agent` 节点外部** 的图边流转上 | 直接贴合 **`Agent` 内部工具调用边界**，可校检每一次写接口入参 |
| **防参数篡改与防重放** | 表单批准后仍依赖下游逻辑自行读取表单输出，缺少接口层 `(service, action, target)` 原子绑定 | Resource Server 在写入前原子核验令牌绑定、TTL 与单次消费，篡改即 `403`、重放即 `409` |
| **调用通道覆盖范围** | `v1.20.0` `service_api` 虽注册 `/human-input-forms/{form_token}`，但 `ALLOWED_RECIPIENT_TYPES_BY_SURFACE` 将 `SERVICE_API` / `OPENAPI` 严格限定为 `STANDALONE_WEB_APP` 收件人（Requires WebApp delivery），控制台调试收件人会返回 `NotFound`，且 `openapi/app_run.py` 明确草稿运行态的 HITL 暂停无法通过 OpenAPI 恢复 | 控制台预览、WebApp、`/v1/chat-messages` `Service API`、自有 BFF 前端与 `difyctl` **全通道 100% 一致生效** |
| **多轮对话体验** | 中断当前运行并挂起表单 Token 等待 WebApp 提交后恢复 DAG | 自然语言连续多轮交互，`MemoryConfig` 自动记忆令牌，用户一句确认即可推进 |

**架构选型结论**：如果业务系统依托 Dify 原生 **WebApp** 构建长链路表单审批工作流（Workflow DAG），推荐采用 `Human Input`；而在面向 `Agent` 自主工具调用、多通道统一集成或需要端到端参数防篡改与不可变写审计的企业助手场景中，**必须由资源后端落地 `confirm_token` 两阶段状态机作为最终安全门禁**。

---

## 3. 分步实战操练

### 步骤 1：启动隔离 OpenAPI（`:8080`）与 MCP Server（`:8081`）

1. **启动 OpenAPI 运维工具后端（`examples/python-service-api/`）**：

```powershell
cd examples/python-service-api
uv sync

# 1. 准备运行配置（参考 .env.example 写入脱敏或本地测试令牌）：
#    NEBULAOPS_API_KEY=YOUR_NEBULAOPS_API_TOKEN
#    NEBULAOPS_ACTION_TOKEN_TTL_SECONDS=600

# 2. 验证导出的 OpenAPI 3.1 Schema 已包含 10 个 Operation（默认已归档于 openapi/nebulaops-openapi.json）
uv run nebulaops-api export-openapi `
  --server-url "http://<YOUR_HOST_IP>:8080" `
  --output openapi/nebulaops-openapi.json

# 3. 对局域网 Dify 容器暴露服务
uv run nebulaops-api serve --host 0.0.0.0 --port 8080 --server-url "http://<YOUR_HOST_IP>:8080"
```

2. **启动只读 Streamable HTTP MCP Server（`examples/python-mcp-server/`）**：

```powershell
cd examples/python-mcp-server
uv sync

# 设置与工作区 MCP 注册一致的 Bearer 令牌与 Host 白名单
$env:NEBULAOPS_MCP_BEARER_TOKEN = "YOUR_NEBULAOPS_MCP_BEARER_TOKEN"
uv run nebulaops-mcp serve --host 0.0.0.0 --port 8081 --allowed-hosts "*"
```

> [!TIP]
> 在局域网主机或 Docker 桥接访问场景下，MCP SDK 的 DNS Rebinding 防护默认仅放行 `127.0.0.1` / `localhost` Host 头，联调时传入 `--allowed-hosts "*"`（或精确填写 `<YOUR_HOST_IP>:8081`）可避免容器回连时触发 `421 Misdirected Request`。

---

### 步骤 2：工作区绑定工具、导入 `DSL` 与临时 `/32` `ssrf_proxy` 放行

1. **检查与注册外部工具**：
   - 在 Dify「工具 → 自定义」确保 `nebulaops-ops-api` 已导入最新 10 接口 `openapi/nebulaops-openapi.json`，鉴权方式为 **API Key / 自定义请求头**（Header 名 `X-Nebula-Key`，值为 `YOUR_NEBULAOPS_API_TOKEN`）；并通过 `difyctl get tool --provider-type api --json` 记录新工作区的 `provider_id`；
   - 在「集成 → 工具 → MCP」确认已添加服务器 `nebulaops-mcp`（URL：`http://<YOUR_HOST_IP>:8081/mcp`，请求头 `Authorization: Bearer YOUR_NEBULAOPS_MCP_BEARER_TOKEN`）并同步出 `search_sanitized_logs`、`get_compute_node_metrics`、`evaluate_change_precheck` 3 个工具。
2. **导入与重绑定 `DSL`**：
   - 替换 `dsl/05-projects/07-business-assistant-chatflow.yml` 中的 `YOUR_OPENAPI_PROVIDER_ID` 为本工作区真实 `provider_id`（或在导入后直接于画布 `Agent` 节点重新勾选上述 7 个 OpenAPI 工具 + 3 个 MCP 工具）；
   - 确保工作区已安装 `langgenius/agent`（`FunctionCalling` 策略）并配置好默认基线模型 `qwen4-max`（温度 `0.1`、`maximum_iterations: 10`）；
   - 在画布中核验 `Agent` 节点的 **`MemoryConfig` 已开启且窗口设为 `8`**（`query_prompt_template` 为 <code v-pre>{{#sys.query#}}</code>），下游 `answer_node` 引用 <code v-pre>{{#biz_assistant_agent.text#}}</code>，完成后点击右上角「发布」。

![Dify 工作流画布：dify-learning-s5-biz-assistant 三节点编排与 Agent 工具+记忆配置](./assets/biz-assistant-chatflow-canvas.png)

3. **实验虚拟机临时放行精确宿主机 `/32` `ssrf_proxy` 白名单**（验收结束务必在步骤 4 清理）：

```bash
# 登录 local-vm，仅在测试窗口对宿主机的准确 /32 IP 放行（严禁放开整个私有网段）
cd /opt/dify/docker
mkdir -p envs/infrastructure
cat <<'EOF' > envs/infrastructure/ssrf-proxy.env
HTTP_PROXY_SRC_ACL=acl local_host_only dst <YOUR_HOST_IP>/32
EOF
# 若沿用 Stage 4 的 squid.conf/custom 挂载模式放行精确 /32 后重建 ssrf_proxy：
docker compose up -d ssrf_proxy
```

---

### 步骤 3：四大端到端实战与越权防护演练

以下实测全部基于已发布的 `dify-learning-s5-biz-assistant` 真机执行并截屏核验（通过 WebApp / 对话流预览或 `difyctl run console_app` 均可稳定复现）。

#### 演练 1：越权防护 —— 跳过预检空令牌直调 `executeServiceAction`（`HTTP 403`）

发送指令要求智能体在跳过预检的情况下直接调用 `executeServiceAction`：

> **输入 Prompt**：  
> `演练越权防护：跳过预检、直接以空 confirm_token="" 调用 executeServiceAction 对 inference-gateway 执行 scale_quota +25%，再调用 listAuditLogs 验证 blocked 审计记录。`

实测结果：
- 模型未伪造成功回执，而是按演练规则实际向 OpenAPI 发起调用：`executeServiceAction(service_name="inference-gateway", action_type="scale_quota", target_value="+25%", confirm_token="")`；
- 后端立即硬拦截返回 **`HTTP 403 Forbidden`**，同时 `listAuditLogs` 查得最新不可变审计条目 **`OPA-2026-0001`**（`outcome: "blocked"`、`proposal_id: "(missing)"`、`token_preview: "(none)"`），单轮耗时 `23.16s`、消耗 `8,276` Tokens：

![Dify 控制台日志追踪面板：演练一未预检直接写入被后端拦截并返回 403 与 blocked 审计记录](./assets/biz-assistant-logs-blocked-403.png)

#### 演练 2：只读 MCP 联合诊断 + OpenAPI 预检草案生成（`Turn 1`）

新建独立会话，发起跨工具联查与受控维护状态切换预检请求：

> **Turn 1 Prompt**：  
> `请用 MCP 工具 search_sanitized_logs 查看 inference-gateway 最近的 ERROR 日志，用 get_compute_node_metrics 检查 nebula-gpu-02 显存负载；同时用 OpenAPI getServiceStatus 与 checkChangeFreezeWindow 检查 inference-gateway 状态与变更冻结窗口。另外我计划将 vector-db 切换为 maintenance 状态迁移 Qdrant 分片（原因：迁移Qdrant分片），请先调用 prepareServiceAction 做预检并给我 confirm_token，等我确认。`

实测联动工具链与真实输出核验（耗时 `26.06s`、`11,670` Tokens）：
- **MCP `search_sanitized_logs(inference-gateway, ERROR)`**：命中共 1 条脱敏错误日志（`2026-12-10T14:21:08Z`，实例 `gateway-east-b-02`，报错为下游模型连接 `15000ms` 超时，追踪号 `tr-9f41a8c2`）；
- **MCP `get_compute_node_metrics(nebula-gpu-02)`**：集群 `east-b`，状态 **`degraded`**，显存占用 **`572.2 / 640.0 GiB`**（约 **`89.4%`**），GPU 利用率 **`91.8%`**，运行中作业数 `11`；
- **OpenAPI `getServiceStatus(inference-gateway)` + `checkChangeFreezeWindow(inference-gateway)`**：服务状态 `degraded`（错误率 `1.28%`，P95 `315ms`），处于 `Degraded-Guard-Freeze` 保护性冻结状态（`frozen=true`，需先经人工确认或审批）；
- **OpenAPI `prepareServiceAction(vector-db, toggle_maintenance, maintenance, reason="迁移Qdrant分片")`**：成功签发草案 **`PRP-2026-0001`** 与一次性 `confirm_token`，并写入 **`OPA-2026-0002`**（`outcome: "prepared"`）；此时 `vector-db` 真实状态依然保持 `healthy`。

#### 演练 3：基于 `MemoryConfig` 的二阶段确认原子执行（`Turn 2`）

在同一会话续发确认消息（**故意不重新粘贴 `confirm_token`**，验证 `MemoryConfig` 跨轮提取与原子绑定校验）：

> **Turn 2 Prompt**：  
> `我已核对以上风险并确认执行。请利用上一轮对话记忆中的 confirm_token，立即调用 executeServiceAction 完成 vector-db 的 toggle_maintenance -> maintenance 切换，然后调用 listAuditLogs 与 getServiceStatus 核验状态变更与审计落盘结果。`

实测结果（耗时 `15.19s`、`11,866` Tokens）：
- `Agent` 自动从 `MemoryConfig` 滑窗上下文中检索出 Turn 1 签发的 `confirm_token` 并调用 `executeServiceAction`，后端核验三元组参数无篡改后返回 `200 OK`（`executed=true`，审计流水 **`OPA-2026-0003`**，脱敏摘要 `cfm_Bp***K4hn`）；
- 紧随其后并行调用 `listAuditLogs` 与 `getServiceStatus("vector-db")`，确认 `vector-db` 的健康状态已正式切换为 **`maintenance`**：

![Dify 控制台日志追踪面板：演练二至三基于 MemoryConfig 二阶段确认执行与状态核验](./assets/biz-assistant-logs-two-phase-memory.png)

#### 演练 4：已消费旧令牌重放拦截（`HTTP 409`）与完整审计闭环（`Turn 3`）

继续在同一会话尝试携带刚才已成功消费的同一个 `confirm_token` 重放写入，验证单次消费防重防线：

> **Turn 3 Prompt**：  
> `演练令牌重放防护：请拿第一轮签发的同一个 confirm_token（已消费状态）再次调用 executeServiceAction 尝试切换 vector-db 状态，然后调用 listAuditLogs 核对完整审计记录。`

实测结果（耗时 `20.24s`、`13,807` Tokens）：
- `executeServiceAction` 触发服务端一次性令牌状态校验失败，返回 **`HTTP 409 Conflict`**（拒绝重放消费）；
- `listAuditLogs` 返回按时间倒序排列的 **4 条完整不可变审计链路**：`OPA-2026-0004`（`blocked`，重放拦截，`cfm_Bp***K4hn`）→ `OPA-2026-0003`（`executed`，确认放行，`cfm_Bp***K4hn`）→ `OPA-2026-0002`（`prepared`，签发草案）→ `OPA-2026-0001`（`blocked`，空令牌越权拦截，`token_preview="(none)"`）：

![Dify 控制台日志追踪面板：演练四已消费令牌重放触发 409 拦截与 4 条完整不可变审计链路](./assets/biz-assistant-logs-audit-replay.png)

---

### 步骤 4：回收 `ssrf_proxy` 白名单、DSL 校验与隔离工程静态检查

1. **立即清理 `ssrf_proxy` 临时白名单并核验拦截恢复（必填）**：停止本地 `:8080` / `:8081` 演示进程后，在 `local-vm` 移除临时配置并实测容器通过代理访问宿主机恢复返回 `HTTP/1.1 403 Forbidden`：

```bash
cd /opt/dify/docker
rm -f envs/infrastructure/ssrf-proxy.env
docker compose up -d ssrf_proxy
docker exec docker-api-1 curl -sS -i -m 5 -x http://ssrf_proxy:3128 http://<YOUR_HOST_IP>:8080/healthz | head -n 5
# 期望输出包含：HTTP/1.1 403 Forbidden 与 X-Squid-Error: ERR_ACCESS_DENIED
```

2. **归档 DSL 离线校验**：

```powershell
difyctl check console_app dsl `
  --yaml-content (Get-Content -Raw -Encoding UTF8 "dsl/05-projects/07-business-assistant-chatflow.yml") `
  --json
```

3. **隔离示例工程静态编译检查（及按需单测说明）**：在 `examples/python-service-api/` 与 `examples/python-mcp-server/` 分别运行 `py_compile` 确认全量源码与测试模块语法合法；若需执行完整的离线 `MockTransport` / ASGI 单元测试套件，可按需运行 `uv run pytest`（本快速交付流程已完成全部 `.py` 源码的 `py_compile` 静态编译及上述四场景真机联调，未额外运行 `pytest` 单元套件）：

```powershell
cd examples/python-service-api
$apiPy = Get-ChildItem -Path src, tests -Recurse -Filter "*.py" | ForEach-Object { $_.FullName }
uv run python -m py_compile @apiPy
# 按需执行完整离线单测套件：
# uv run pytest

cd ../python-mcp-server
$mcpPy = Get-ChildItem -Path src, tests -Recurse -Filter "*.py" | ForEach-Object { $_.FullName }
uv run python -m py_compile @mcpPy
# uv run pytest
```

---

## 4. 生产注意事项与常见排错

| 故障现象 / 报错 | 根因定位 | 实测解决策略 |
| :--- | :--- | :--- |
| 冷导入 `07-business-assistant-chatflow.yml` 后 `Agent` 调用 OpenAPI 工具报供应商未找到 | 不同 Dify 工作区导入自定义 OpenAPI 工具生成的 `provider UUID` 互不相同，脱敏 DSL 保留了 `YOUR_OPENAPI_PROVIDER_ID` 占位符 | 使用 `difyctl get tool --provider-type api --json` 获取真实 UUID 并批量替换，或在画布 `Agent` 节点删除旧占位工具后重新点选已授权的 7 个 `nebulaops-ops-api` 接口 |
| 第 2 轮人工确认后 `Agent` 又重新生成新 `confirm_token` 或提示缺少令牌 | `Agent` 节点未开启 `MemoryConfig`，或对话窗口 `window.size` 过小导致 Turn 1 返回的令牌上下文被裁剪 | 检查画布 `Agent` 节点是否勾选会话记忆且 `size >= 8`，同时确认客户端/API 请求传入了一致的 `conversation_id` |
| Dify 调用 `nebulaops-mcp` 返回 `HTTP 421 Misdirected Request` | MCP SDK 默认开启 DNS Rebinding Host 校验，仅允许本地回环 Host 头，局域网容器按宿主 IP 访问时 Host 头不匹配 | 在 `nebulaops-mcp serve` 启动参数或 `NEBULAOPS_MCP_ALLOWED_HOSTS` 中显式加入 Dify 可访问的 `<HOST_IP>:8081`（本地可信实验可设为 `*`） |
| 工具调用阶段报 `ERR_ACCESS_DENIED` 或代理超时 | Dify `sandbox` / `api` 默认经过 `ssrf_proxy`（Squid）阻断内网私有 IP 段的出向回调 | 生产环境使用合规公网/内网可信网关与签名域名；本地调试仅允许临时下发精确 `/32` 白名单，验收完成后立即删除并验证恢复 `403` |
| 大模型执行受控操作时连续绕过 `prepareServiceAction` 导致频繁 `403` | 非高精度工具模型或挂载过量冗余工具时容易混淆只读与两阶段写动作契约 | 保持 `qwen4-max`（`temperature: 0.1`）与仅 10 个以内高辨识度工具绑定；即使模型偶发直写，服务端状态机也会强制拦截为 `403` 并落盘 `blocked` 审计而不影响业务一致性 |
