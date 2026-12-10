---
status: accepted
---

# 0004. Stage 4 智能体双轨实战与原生双向 MCP 边界决策

在 **Dify Community v1.20.0** 中，智能体能力与 MCP 集成同时存在新旧多套机制。为了确保 Stage 4（`04-agent-and-tools`）既能真实复现多策略推理轨迹，又不强依赖尚处于演进期的 Beta 运行时或过时社区插件，我们决定采用**「经典 `agent-chat` + Workflow `Agent` 节点（`langgenius/agent`）双轨实战，`Agents (BETA)` 仅作选型对照」**的智能体主线，并全面基于 **Dify v1.20.0 原生双向 MCP** 与 **插件消费侧治理** 构建教程和示例工程。

## 考虑备选

- **全量基于经典独立应用 `agent-chat`**：经 Dify v1.20.0 `AgentChatAppRunner` 源码核验，当所选模型具备 `tool-call` 或 `multi-tool-call` 特性时（当前实测通义基线模型 `qwen3.8-flash`、`qwen4-max`、`deepseek-v4.1-flash` 均具备），引擎会在运行时强制将策略切换为 `function-calling`，导致单靠 `agent-chat` 无法在该模型基线上真实演示 `ReAct`（Thought/Action/Observation）推理轨迹。
- **全量切换至 v1.20.0 `Agents (BETA)`（`AppMode.AGENT` / `agent_backend` / `local_sandbox`）**：该形态引入独立沙箱与新会话协议，尚处于 Beta 阶段，且会显著增加 Stage 4 对 `local_sandbox`、`agent_ssrf_proxy` 与新节点 Schema 的环境耦合度。
- **双轨互补 + 原生双向 MCP + 插件消费侧治理（采纳）**：
  - `04-01` 用 `agent-chat` 演示经典单应用与模型能力自动升级机制，同时引入 Workflow `Agent` 节点（`version: "1"`）与 Marketplace 官方 `langgenius/agent` 策略插件显式对比 `FunctionCalling` 与 `ReAct` 轨迹；
  - `04-03` 聚焦 `plugin_daemon` 架构、Marketplace 安装、依赖检查修复（`difyctl check console_app dependency`）与凭证治理，不再并入 `.difypkg` 插件源码开发；
  - `04-04` 全面使用 Dify v1.20.0 原生内置的 MCP Client（Streamable HTTP / SSE）与原生 App-as-MCP-Server（`/mcp/server/<server_code>/mcp`），不再以早期社区插件（如 `junjiem/mcp_sse`、`hjlarry/mcp-server`）作为主线；
  - `04-05` 采用独立可导入的 Stage 4 子工作流封装为 `Workflow-as-Tool`，再由上层 `advanced-chat`（Chatflow）内嵌 `Agent` 节点担任 Supervisor 协调调度。

## 产生的后果

- **模型策略演示可复现**：借助 `langgenius/agent` 插件在 Workflow `Agent` 节点中显式选择 `ReAct` 与 `FunctionCalling`，彻底绕开 `agent-chat` 的隐式能力覆盖，在通义模型基线上即可稳定观测并截图两类推理轨迹；
- **降低 Beta 与第三方插件耦合**：教程主线不依赖 `Agents (BETA)` 沙箱变动，也不依赖早期社区 MCP 桥接插件，减少版本升级漂移风险；
- **冷导入依赖清晰可控**：凡涉及 `langgenius/agent`、`langgenius/json_process` 插件或本地自定义 OpenAPI / MCP / Workflow-as-Tool 引用的 DSL（归档于 `dsl/04-agent/`），均需在正文显式标明依赖补装与工作区工具重绑定前置步骤；
- **域词汇与规范同步收敛**：`CONTEXT.md` 已同步区分 `经典智能体应用 (agent-chat)`、`智能体节点 (Agent Node)` 与 `智能体专版 (Agents BETA)`，且 `AGENTS.md` 中 Stage 4 的插件范围同步收敛为“生态架构与凭证治理”。
