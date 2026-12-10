---
title: Stage 4 导读
order: 0
prev:
  text: 核心逻辑节点实战：LLM、问题分类、参数提取与模板转换
  link: /03-workflow/02-core-logic-nodes-and-structured-output
next:
  text: Stage 5 导读
  link: /05-production-and-projects/
---

# Stage 4 · Agent 与工具生态

> [!NOTE]
> 本阶段严格遵循 **先验证后入库** 原则：所有**智能体 (Agent)** 推理轨迹、OpenAPI 自定义工具联调、插件依赖治理及 MCP Server 工具集成均需在真实 **Dify Community v1.20.0** 与本地代码运行环境中验证通过后随 Phase C 发布。当前页面作为**阶段导读**提供学习全貌，不预设未建章节链接。

---

## 1. 学习目标与前置条件

本阶段围绕自主推理与工具扩展能力展开，系统打通自定义 HTTP/OpenAPI 工具、Dify 1.x 插件生态、Model Context Protocol（MCP）协议及多 Agent 协同模式：

- **学习目标**：深入拆解 Function Calling 与 ReAct 推理循环的稳定调优边界；规范编写 OpenAPI Schema 并对接自研 FastAPI 服务；熟练排查 Marketplace 插件凭证与依赖校验；完成 Python 自定义 MCP Server 与 Dify 1.20.0 控制台联调；掌握将复杂 Workflow 发布为可复用 Tool 的多智能体协作架构。
- **前置门槛**：建议完成 [Stage 3 导读](../03-workflow/index.md) 工作流编排实战，并具备基础 Python（FastAPI）与 REST API / JSON Schema 读写能力。
- **课程参考**：整体课程设计约束详见 [架构与五阶段课程规划蓝图](../guide/dify-learning-blueprint.md)。

---

## 2. 规划章节矩阵

| 序号 | 拟定章节主题 | 核心理论与实战重点 | 实测验证目标 | 当前状态 |
| :--- | :--- | :--- | :--- | :--- |
| `01` | Agent 推理策略深度拆解（Function Calling vs ReAct） | 思考-行动-观察循环机制、最大迭代次数控制、模型工具调用稳定性调优 | Agent 推理步骤追踪（Thought / Action）实景截图 | <VpBadge type="warning" text="待实操验证" /> |
| `02` | 内置工具与自定义 OpenAPI（Swagger）工具实战 | OpenAPI Schema 规范写法、API Key / Header 鉴权配置、将业务后端接口封装为 Agent 工具 | 联调独立 FastAPI 服务并截取工具测试结果 | <VpBadge type="warning" text="待实操验证" /> |
| `03` | Dify 1.x 插件生态架构与凭证治理 | Marketplace 插件安装、凭证校验机制（`difyctl` 与控制台双路径）、插件依赖缺失排查 | `difyctl get plugin` / `check console_app dependency` 实测 | <VpBadge type="warning" text="待实操验证" /> |
| `04` | MCP（Model Context Protocol）服务端与工具集成 | MCP 协议在 Dify 1.20.0 中的接入机制、连接外部 MCP Server 及自研 Python MCP 工具落地 | 实跑 Python MCP Server 并在控制台完成工具调用截图 | <VpBadge type="warning" text="待实操验证" /> |
| `05` | Workflow 发布为工具与多 Agent 协作模式 | 将复杂 Workflow 封装为复用 Tool、Supervisor / 子任务分发模式与上下文边界控制 | 端到端多工具协作 DSL 导出与追踪验证 | <VpBadge type="warning" text="待实操验证" /> |

---

## 3. 拟交付配套制品规划

遵循 [ADR-0003 同构工程决策](../adr/0003-co-located-dsl-and-isolated-examples.md) 与依赖彻底隔离原则，本阶段制品将于实测闭环后按需创建：

- **实景截图资产**：存放于本阶段同级 `./assets/` 目录；
- **应用编排定义 (DSL)**：归档于仓库根目录 `dsl/04-agent/`；
- **依赖隔离示例工程**：在仓库根目录按需建立 `examples/python-service-api/`（OpenAPI 工具后端）与 `examples/python-mcp-server/`（自定义 MCP Server），各自维护独立依赖清单而不污染文档构建环境。
