---
title: Stage 4 导读
order: 0
prev:
  text: difyctl 单节点调试、草稿测试与 DSL 版本管理
  link: /03-workflow/06-difyctl-debug-and-release
next:
  text: Agent 推理策略深度拆解（Function Calling vs ReAct）
  link: /04-agent-and-tools/01-agent-reasoning-strategies
---

# Stage 4 · Agent 与工具生态

> [!NOTE]
> 本阶段严格遵循 **先验证后入库** 原则：所有**智能体 (Agent)** 推理轨迹、OpenAPI 自定义工具联调、插件依赖治理及 MCP Server 工具集成均需在真实 **Dify Community v1.20.0** 与本地代码运行环境中验证通过后随 Phase C 发布。当前页面作为**阶段导读**提供学习全貌，不预设未建章节链接。

---

## 1. 学习目标与前置条件

本阶段围绕自主推理与工具扩展能力展开，系统打通自定义 HTTP/OpenAPI 工具、Dify 1.x 插件生态、Model Context Protocol（MCP）协议及多 Agent 协同模式：

- **学习目标**：厘清经典 `agent-chat`、Workflow `Agent` 节点（`langgenius/agent`）与 `Agents (BETA)` 的架构边界并实测 Function Calling / ReAct 推理轨迹；组合内置 `time` 工具与自研 FastAPI OpenAPI 服务（Header/Query 双鉴权与 `ssrf_proxy` 放行）；掌握 `plugin_daemon` 生态、缺失依赖检测修复与凭证治理；打通原生双向 MCP（Streamable HTTP Server 接入 + Dify 应用暴露为 MCP Server）；封装独立子工作流为 Workflow-as-Tool 并落地 Chatflow Supervisor 多工具协作。
- **前置门槛**：建议完成 [Stage 3 导读](../03-workflow/index.md) 工作流编排实战，并具备基础 Python（FastAPI）与 REST API / JSON Schema 读写能力。
- **课程参考与决策**：整体课程设计约束详见 [架构与五阶段课程规划蓝图](../guide/dify-learning-blueprint.md)，Stage 4 架构取舍详见 [ADR-0004](../adr/0004-stage4-agent-dual-track-and-native-mcp.md)。

---

## 2. 规划章节矩阵

| 序号 | 拟定章节主题 | 核心理论与实战重点 | 实测验证目标 | 当前状态 |
| :--- | :--- | :--- | :--- | :--- |
| `01` | [Agent 推理策略深度拆解（Function Calling vs ReAct）](./01-agent-reasoning-strategies.md) | `agent-chat` 强制能力覆盖机制、`langgenius/agent` 策略节点双轨对照、`max_iteration` 控制与 `Agents (BETA)` 边界 | 推理步骤追踪（Thought / Action）实景截图与双模板导出 | <VpBadge type="success" text="已发布" /> |
| `02` | [内置工具与自定义 OpenAPI（Swagger）工具实战](./02-custom-openapi-tools.md) | 内置 `time` 工具 + OpenAPI 3.1 Schema 规范、`api_key_header`（Custom / Bearer）与 `api_key_query` 双鉴权及 `ssrf_proxy` 策略 | 联调独立 FastAPI 服务并截取工具测试与多步调用结果 | <VpBadge type="success" text="已发布" /> |
| `03` | [Dify 1.x 插件生态架构与凭证治理](./03-plugin-architecture-and-credentials.md) | `plugin_daemon` 架构、Marketplace 安装、控制台与 `difyctl` 双路径凭证校验、`check console_app dependency` 排查 | `langgenius/json_process` 依赖修复闭环与凭据校验拦截实测 | <VpBadge type="success" text="已发布" /> |
| `04` | [MCP（Model Context Protocol）服务端与工具集成](./04-mcp-integration.md) | 原生双向 MCP：Streamable HTTP / SSE 接入与 Dify 工作流暴露为 `/mcp/server/<server_code>/mcp` 端点 | 实跑 Python MCP Server、控制台工具调用截图与外部验收脚本 | <VpBadge type="success" text="已发布" /> |
| `05` | [Workflow 发布为工具与多 Agent 协作模式](./05-workflow-as-tool-and-multi-agent.md) | 独立变更评估子工作流发布为 Workflow-as-Tool、Supervisor Chatflow（`MemoryConfig`）协调与上下文边界隔离 | 端到端多工具协作 DSL 导出（子流程 + Supervisor）与追踪验证 | <VpBadge type="success" text="已发布" /> |

---

## 3. 拟交付配套制品规划

遵循 [ADR-0003 同构工程决策](../adr/0003-co-located-dsl-and-isolated-examples.md) 与依赖彻底隔离原则，本阶段制品将于实测闭环后按**依赖就近前置**节奏创建：

- **实景截图资产**：存放于本阶段同级 `./assets/` 目录；
- **应用编排定义 (DSL)**：归档于仓库根目录 `dsl/04-agent/`（共 8 份脱敏 YAML：`01-agent-chat-classic.yml`、`01-agent-node-strategy.yml`、`02-openapi-agent-chat.yml`、`03-plugin-dependency-demo.yml`、`04-mcp-client-workflow.yml`、`04-dify-mcp-server-workflow.yml`、`05-subflow-change-check.yml`、`05-multi-agent-supervisor.yml`）；
- **依赖隔离示例工程**：在仓库根目录按需建立 `examples/python-service-api/`（NebulaOps OpenAPI 工具后端，模块化预留 Stage 5 SSE 代理与 Webhook 扩展缝）与 `examples/python-mcp-server/`（自定义 Streamable HTTP MCP Server 及外部校验脚本），各自维护独立 `uv` 依赖清单与 `pytest` 单测而不污染文档构建环境。
