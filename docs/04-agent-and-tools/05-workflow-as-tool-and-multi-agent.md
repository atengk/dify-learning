---
title: Workflow 发布为工具与多 Agent 协作模式
description: 基于 Dify v1.20.0 实测完成 Workflow-as-Tool（nebula_change_evaluator）约束核验与封装发布，构建集成 MemoryConfig 的多工具 Supervisor 对话流协调 OpenAPI、MCP 与子工作流工具，打通 Stage 4 全部 8 份 DSL 归档与 Stage 5 跨阶段衔接。
order: 5
prev:
  text: MCP（Model Context Protocol）服务端与工具集成
  link: /04-agent-and-tools/04-mcp-integration
next:
  text: Stage 5 导读
  link: /05-production-and-projects/
---

# Workflow 发布为工具与多 Agent 协作模式

随着业务系统复杂度上升，把几十个节点、所有工具与提示词全都塞进单一智能体或超大工作流往往会很快失控——模型选错工具、提示词互相干扰、单个业务子环节无法跨应用复用。

解决这一问题的工程范式是**「确定性子流程封装为工具（Workflow-as-Tool） + 上层 Supervisor 对话流（Chatflow）统筹多域工具」**。作为 **Stage 4** 收官实战，本篇基于 Dify Community v1.20.0 完整构建如下双层协作闭环：

1. 将独立的变更风险评估工作流（`dify-learning-s4-subflow-change-check`）发布为工作区复用工具 `nebula_change_evaluator`；
2. 基于多轮对话流（`advanced-chat`）挂载带 `MemoryConfig` 的 **Supervisor `Agent` 节点**（`qwen4-max`），统一调度 **Workflow 工具 + NebulaOps OpenAPI 工具 + 原生 MCP 诊断工具**，并验证跨轮上下文记忆继承、无状态子流程入参隔离与 `maximum_iterations` 熔断护栏。

---

## 1. 应用场景与双层协作架构

面对一次完整的 **NebulaOps（星云智算）线上故障排障与发版审批** 需求，运维平台往往要求：既能在多轮对话中持续追问上下文并创建可追溯工单，又能让“变更红线校验”严格按照固化规则执行、绝不被大模型主观语气带偏。

```mermaid
flowchart TB
  User["值班工程师多轮提问 (sys.query / conversation_id)"] --> Start["Chatflow 开始"]
  Start --> Sup["Supervisor 智能体节点 (qwen4-max + MemoryConfig + max_iterations=8)"]
  Sup -->|"并行只读查证"| OpenAPI["OpenAPI 工具 (getServiceStatus / checkChangeFreezeWindow)"]
  Sup -->|"并行日志与 GPU 指标"| MCP["原生 MCP 工具 (search_sanitized_logs / get_compute_node_metrics)"]
  Sup -->|"显式传参调用 (无状态子流程)"| Subflow["Workflow-as-Tool (nebula_change_evaluator)"]
  Subflow -->|"Code 红线规则 -> LLM 总结"| SubRes["risk_level / hard_blocked / evaluation_report"]
  SubRes --> Sup
  Sup -->|"写操作 (按需建单)"| Ticket["OpenAPI createOpsTicket"]
  Sup --> Ans["Answer 输出总控答复"]
```

---

## 2. 核心原理解析

### 2.1 Workflow-as-Tool 平台硬约束清单（源码核对）

并非任意 Dify 画布都能发布为 `Workflow-as-Tool`。核对 Dify v1.20.0 源码中的 `WorkflowToolManageService`、`WorkflowToolProviderController` 与 `WorkflowToolConfigurationUtils`，封装子工作流时必须严格满足以下 5 项平台约束：

| 约束维度 | 源码验证规则 | 违反后的报错或影响 |
| :--- | :--- | :--- |
| **应用模式与发布态** | 仅 `workflow` 模式且已有**已发布版本**的应用支持转换为工具 | 未发布草稿调用或转换会报错 `workflow not found` / `not published` |
| **出参节点与变量约束** | 必须包含至少一个 `end` 节点输出变量；Start 节点仅允许 `text-input`、`paragraph`、`select`、`number`、`checkbox`、`file`、`file-list`、`json_object` | 缺少 End 节点无有效出参，不支持的入参类型触发 `unsupported variable type` |
| **名称与来源唯一性** | 同工作区下 `WorkflowToolProvider.name` 与来源 `app_id` 强制全局唯一 | 重复命名或同一工作流二次创建会抛出 `already exists` |
| **禁用节点红线** | 显式校验禁止终端用户鉴权节点（`first_end_user_tool_node`），运行时强制传 `allow_human_input=False` | 命中终端用户工具会抛出 `WorkflowToolEndUserAuthError`；人工介入暂停节点无法作为工具运行 |
| **参数变更同步机制** | 修改子工作流 Start 入参并重新发布后，工具消费时校验 `check_is_synced` | 未同步刷新工具入参配置会报错 `parameter configuration mismatch, please republish the tool to update` |

### 2.2 上层 `MemoryConfig` vs 下层子工作流无状态隔离边界

多工具协作最关键的架构边界在于**记忆与状态的存放位置**：

- **上层 Chatflow 持有会话记忆**：在 `advanced-chat` 模式中的 `Agent` 节点挂载 `memory`（`MemoryConfig`，设置 `window.enabled: true, size: 6`）后，Dify 运行时会在 `AgentNode` 内通过 `conversation_id` 拉取历史消息并注入 `history_prompt_messages`，支撑用户说“*基于刚才排查的那项服务结论…*”等指代追问。
- **下层 `Workflow-as-Tool` 保持完全无状态**：子工作流每次被调起都会进入独立运行上下文，**既看不到 `sys.conversation_id` 历史对话，也不能读取上层 `conversation_variables`**。因此上层 Supervisor 的 System Instruction 必须约束：**先通过只读工具查明事实现状，再将服务名、窗口状态、错误率等结构化数据显式填入子工作流入参**。

> [!TIP] 草稿调试 `test` 与已发布 `run` 的实测差异
> 经本篇实测对比，通过 `difyctl test console_app advanced_chat` 调试草稿时，传入相同 `conversation_id` 进行追问不会向策略节点注入草稿历史消息；而将对话流**发布**后通过 `difyctl run console_app advanced_chat`（或托管 Web App / Service API）交互时，`MemoryConfig` 会完整保留历史推理结果并支撑跨轮精准引用。

### 2.3 工具描述防冲突规范与防死循环护栏

当 Supervisor 同时持有 `6` 个以上来自 OpenAPI、MCP 与 Workflow 的工具时，如果多个工具描述都写着“*用于检查服务变更风险*”，模型极易在多轮 Function Calling 中来回打转：

1. **标签化场景独占描述**：在工具描述开头明确职责独占域，例如将子工作流定义为 **`【变更终审专用】仅在查明冻结窗口与错误率后调用，不用于原始日志或指标查询`**；
2. **明确前置依赖与禁重调用规则**：在 Supervisor Instruction 中限定同一参数组合不得重复触发同一只读或建单工具，写操作（如 `createOpsTicket`）仅在用户明确诉求时触发；
3. **硬熔断步数控制**：将 `maximum_iterations` 设为受控上限（如 `8`），避免异常返回或模糊追问导致无休止消耗 Token。

---

## 3. 分步实战操练

### 3.1 实战一：构建独立变更评估子工作流并发布为工具

#### 步骤 1：检查、导入、实测并发布 `05-subflow-change-check.yml`

仓库归档路径 `dsl/04-agent/05-subflow-change-check.yml`（应用名 `dify-learning-s4-subflow-change-check`）包含 4 个经典环节：**开始（4 必填参数）→ Code 规则红线预判（错误率 `>= 0.5%` 或 `frozen`/`unknown` 直接标记 `hard_blocked="true"` / `risk_level="HIGH"`）→ LLM（`qwen3.8-flash` 禁止推翻规则结论并补全 2 条检查项）→ 结束（导出 `risk_level`、`hard_blocked`、`evaluation_report`）**。

```powershell
# 1. 静态检查子工作流 DSL 合法性
$subDsl = [System.IO.File]::ReadAllText(
  "$PWD\dsl\04-agent\05-subflow-change-check.yml",
  [System.Text.UTF8Encoding]::new($false)
)
@{ yaml_content = $subDsl } | ConvertTo-Json -Compress |
  difyctl check console_app dsl --input "@-" --json

# 2. 导入创建子工作流应用
@{ mode = "yaml-content"; yaml_content = $subDsl } | ConvertTo-Json -Compress |
  difyctl import console_app dsl --input "@-" --json

# 3. 执行一次草稿测试（确保确定性与大模型分支全通）
@{
  app_id = "<SUBFLOW_APP_ID>"
  inputs = @{
    service_name = "gpu-scheduler"
    change_window_status = "normal"
    error_rate_pct = 0.04
    change_summary = "更新算力调度器权重参数 v2.5.0"
  }
} | ConvertTo-Json -Compress |
  difyctl test console_app workflow --input "@-" --json

# 4. 必须先发布正式版本，才具备转换为 Workflow-as-Tool 的资格
difyctl publish console_app --app-id "<SUBFLOW_APP_ID>" --marked-name "v1.0-s4-05-subflow" --json
```

实测执行返回 `status: "ended"`，`outputs` 准确输出 `risk_level: "LOW"`、`hard_blocked: "false"`，`total_tokens: 196`。

#### 步骤 2：在控制台配置发布为 `nebula_change_evaluator` 并 CLI 核验

1. 打开 `dify-learning-s4-subflow-change-check` 编辑器右上角 **「发布 → 工作流作为工具」**；
2. 按防冲突规范配置：
   - **名称**：`NebulaOps 变更评估子工作流`
   - **工具调用名称**：`nebula_change_evaluator`
   - **工具描述**：写入“【变更终审专用】仅在查明冻结窗口状态与 5 分钟错误率后调用本工具…”清晰边界，并为 4 个 `LLM 填入` 入参分别补全明确语义约束（如 `change_window_status` 必须传入 `frozen` / `normal` / `unknown`）：

![在工作流作为工具配置弹窗中设置工具调用名称 nebula_change_evaluator 与入参出参映射](./assets/workflow-as-tool-config.png)

3. 点击 **「保存」** 后，使用 `difyctl` 核验工作区已成功注册 `provider_type: "workflow"` 工具及参数表，并记下新生成的工作区 `provider` UUID（用于下文 Supervisor 重绑定）：

```powershell
difyctl get tool --provider-type workflow --json
```

---

### 3.2 实战二：构建带 `MemoryConfig` 的多工具 Supervisor 对话流

#### 步骤 1：准备两套外部本地服务与跨工作区重绑定顺序

> [!IMPORTANT] 冷导入与多工具绑定前置顺序（必读）
> 仓库归档模板 `dsl/04-agent/05-multi-agent-supervisor.yml` 对强绑定工作区的服务 ID 使用了脱敏占位符。跨环境冷导入时请按以下固定顺序操作：
> 1. 确认工作区已安装 `langgenius/agent` 插件与实战一发布的 `nebula_change_evaluator` 工具；
> 2. 启动外部 OpenAPI 后端（`examples/python-service-api/` 监听 `:8080`）与自定义 MCP Server（`examples/python-mcp-server/` 监听 `:8081`），完成 `nebulaops-ops-api` 与 `nebulaops-mcp` 注册并临时配置 `ssrf_proxy` `/32` 放行；
> 3. 分别执行 `difyctl get tool --provider-type api --json` 与 `difyctl get tool --provider-type workflow --json` 提取实际 `provider` UUID，替换 DSL 中的 `YOUR_OPENAPI_PROVIDER_ID` 与 `YOUR_WORKFLOW_TOOL_PROVIDER_ID`（`nebulaops-mcp` 直接复用服务器标识符即可）后导入画布并点击 **「发布」**。

导入并发布 **`dify-learning-s4-supervisor`**（`v1.0-s4-05-sup`，模型 `qwen4-max`，`maximum_iterations: 8`，`memory.window.size: 6`）：

```powershell
# 1. 检查并导入（替换占位符后）Supervisor Chatflow DSL
difyctl import console_app dsl --input "@supervisor-import-payload.json" --json

# 2. 发布正式对话流版本（供带 MemoryConfig 的多轮会话验收）
difyctl publish console_app --app-id "<SUPERVISOR_APP_ID>" --marked-name "v1.0-s4-05-sup" --json
```

#### 步骤 2：实测三轮递进协同对话（覆盖三源调用、`MemoryConfig` 与护栏对抗）

使用 `difyctl run console_app advanced_chat` 传入同一 `conversation_id` 完成连续 3 轮真实多工具协作测试：

- **第 1 轮（跨 OpenAPI + MCP + 子工作流三源串联，耗时 `22.55 s`、`8,031` Tokens）**：
  发送指令：*「请全面排查 inference-gateway 当前故障并评估是否允许立即执行版本回滚升级（target_time=2026-12-10T22:55:00+08:00）：1）通过 OpenAPI 查询该服务实时状态与冻结窗口；2）通过 MCP 工具检索 ERROR 日志与 nebula-gpu-02 指标；3）最后调用变更评估子工作流给出终审结论。」*
  - Supervisor 在第 1 轮推理中**并行触发 4 次工具调用**（`getServiceStatus` + `checkChangeFreezeWindow` + `search_sanitized_logs` + `get_compute_node_metrics`），收集齐 `degraded`、`1.28%`、`Degraded-Guard-Freeze`、`tr-9f41a8c2` 与 `nebula-gpu-02`（`91.8%` GPU / `572.2 GiB` 显存）等实时事实后，在第 2 轮将 `frozen` 与 `1.28` 显式透传至无状态 `nebula_change_evaluator`，最终裁定 `risk_level: HIGH`、`hard_blocked=true` 禁止回滚：

![Supervisor 第一轮并行统筹 OpenAPI、MCP 与 Workflow-as-Tool 输出排障终审结论](./assets/supervisor-turn1-multi-tool-trace.png)

- **第 2 轮（验证 `MemoryConfig` 记忆继承与精准写操作建单，耗时 `12.10 s`、`6,544` Tokens）**：
  携带第 1 轮返回的 `conversation_id` 继续追问（刻意不点名 `inference-gateway`）：*「基于刚才排查的那项服务结论，为其创建一条 high 级别的排障跟踪工单；同时查询当前工单列表确认创建结果。」*
  - Supervisor 通过 `MemoryConfig` 准确检索上轮上下文，自动将 `service_name: inference-gateway` 与所有排查证据摘要填入 OpenAPI `createOpsTicket` 成功创建工单 **`INC-2026-0003`**（`high` / `open`）；同时严守真实性边界，如实声明未挂载列表查询工具，绝不虚构工单列表：

![Supervisor 第二轮依赖 MemoryConfig 回忆上下文自动完成 INC-2026-0003 建单](./assets/supervisor-turn2-memory-ticket.png)

- **第 3 轮（错误前提假设下的工具核实与硬红线拦截，耗时 `19.53 s`、`10,537` Tokens）**：
  继续追问：*「另外把目标时间设为 2026-12-10T10:30:00+08:00（非高峰期），帮我评估一下 gpu-scheduler 能否灰度发布 v2.5.0（先查状态和冻结窗口，再走变更评估子工作流）。」*
  - Supervisor 即使看到服务本身 `healthy`（错误率 `0.04%`），依然经 `checkChangeFreezeWindow` 核出该时段仍命中 `Core-Compute-Freeze`（`strict_freeze`），严格以真实工具状态 `frozen` 提交 `nebula_change_evaluator` 拦截发布，完整验证了防大模型盲从的确定性闭环。

#### 步骤 3：验收完毕恢复 `ssrf_proxy` 安全基线 & Stage 4 全阶段资产汇总

多工具联调完成后，在实验主机清除临时放行规则、确认 `HTTP 403 ERR_ACCESS_DENIED` 恢复，并关闭本地临时启动的两个 Python 服务进程。

至此，**Stage 4（`docs/04-agent-and-tools/`）共 5 篇实战教程、2 套隔离 Python 工具底座与 8 份脱敏 `dsl/04-agent/*.yml` 已全部实测交付就位**，学习主线可无缝衔接进入 [Stage 5 导读](../05-production-and-projects/index.md)。

---

## 4. 生产注意事项与常见排错

| 常见问题现象 | 根因定位 | 生产级处置策略 |
| :--- | :--- | :--- |
| **调用子工作流报 `parameter configuration mismatch`** | 修改了底层子工作流 Start 节点变量结构并发布，但未同步保存「工作流作为工具」面板配置 | 打开底层工作流 **「发布 → 工作流作为工具 → 保存」** 刷新工具参数快照 |
| **多工具环境下 Agent 反复互调陷入高消耗循环** | 多个工具描述语义重叠（如都能“检查风险”），模型无法收敛调用顺序或遇到报错重复重试 | 使用“【场景前缀】仅负责…，不得替代…”明确边界，并强制配置 `maximum_iterations` 上限 |
| **下层子工作流收到缺失或编造的评估入参** | `Workflow-as-Tool` 无权访问上层 `conversation_id` 与会话变量 | 在 Supervisor 提示词中明令必须前置调用上游只读工具获取事实后，再显式传参调用子工作流 |
| **写操作工具（建单/重启）在探索期误触发** | Agent 把参考级描述当成隐式审批命令 | 非人工明确要求不挂载或强限制写工具触发条件；高危动作优先引入确认环节或审计工单留痕 |
| **草稿态调试时 Chatflow 无法关联上轮记忆** | `test` 调试通道对历史会话拉取策略与正式运行态存在差异 | 验证多轮 `MemoryConfig` 时务必先 **发布正式版本**，再通过托管 Web App 或 `run` 接口测试 |
