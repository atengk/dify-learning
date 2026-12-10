---
title: Stage 3 导读
order: 0
prev:
  text: 混合检索、Rerank 重排与元数据过滤
  link: /02-prompt-and-rag/04-hybrid-search-rerank-and-metadata
next:
  text: Stage 4 导读
  link: /04-agent-and-tools/
---

# Stage 3 · Workflow 与 Chatflow 编排

> [!NOTE]
> 本阶段严格遵循 **先验证后入库** 原则：所有节点行为、并发迭代边界、Sandbox 代码执行限制与 `difyctl` 调试输出均需基于真实 **Dify Community v1.20.0** 服务实测后随 Phase C 逐篇发布。当前页面作为**阶段导读**呈现编排体系全貌，不预设未建章节链接。

---

## 1. 学习目标与前置条件

本阶段全面展开复杂有向无环图（DAG）应用编排实战，深入对比无状态**工作流 (Workflow)** 与有状态**对话流 (Chatflow)** 的架构差异及工程调优细节：

- **学习目标**：掌握系统变量、环境变量、会话变量与节点输出的生命周期流转；熟练组合 LLM 结构化输出、问题分类、Jinja2 模板、IF/ELSE 分支、变量聚合与 Fail Branch 异常容错；攻克 Loop / Iteration 并发边界控制、Sandbox 代码沙箱与 HTTP Request 联动；利用 `difyctl` 执行单节点调试、草稿测试与 DSL 版本管理。
- **前置门槛**：建议完成 [Stage 1](../01-foundations/index.md) 模型接入与 [Stage 2](../02-prompt-and-rag/index.md) 提示词及检索节点基础实践。
- **课程参考**：整体课程设计约束详见 [架构与五阶段课程规划蓝图](../guide/dify-learning-blueprint.md)。

---

## 2. 规划章节矩阵

| 序号 | 拟定章节主题 | 核心理论与实战重点 | 实测验证目标 | 当前状态 |
| :--- | :--- | :--- | :--- | :--- |
| `01` | Workflow 与 Chatflow 选型及变量生命周期 | 有状态 vs 无状态选型、Sys 系统变量、环境变量、会话变量与节点输出引用规则 | 画布变量面板截图 + 变量流转流程图 | <VpBadge type="warning" text="待实操验证" /> |
| `02` | 核心逻辑节点实战：LLM、问题分类与模板转换 | 结构化输出（Structured Output）、意图路由（Question Classifier）、Jinja2 模板拼装 | 实测工作流运行追踪截图 + 示例 DSL 导出 | <VpBadge type="warning" text="待实操验证" /> |
| `03` | 条件分支（IF/ELSE）、变量聚合与异常分支容错 | 多分支汇聚、变量聚合器（Variable Assigner/Aggregator）、节点重试与 Fail Branch 降级 | 异常注入实测截图 + 容错分支拓扑图 | <VpBadge type="warning" text="待实操验证" /> |
| `04` | 循环（Loop）与迭代（Iteration）并发控制 | 大列表批处理、并发度与超时边界、退出条件设计及批处理内存/限流坑点 | 实测迭代运行日志截图 + 归档至 `dsl/03-workflow/` | <VpBadge type="warning" text="待实操验证" /> |
| `05` | Code 代码节点与 HTTP Request 外部接口联动 | Python / JS 沙箱限制、数据清洗脚本、HTTP 鉴权请求头与外部 API 响应解析 | Sandbox 实测运行输出 + 外部接口联调验证 | <VpBadge type="warning" text="待实操验证" /> |
| `06` | `difyctl` 单节点调试、草稿测试与 DSL 版本管理 | 利用 `difyctl test node`、`run console_app` 与 `import`/`export` 实现 AI 辅助建流与回归调试 | 实测 CLI 调试命令输出与 DSL 校验闭环 | <VpBadge type="warning" text="待实操验证" /> |

---

## 3. 拟交付配套制品规划

遵循 [ADR-0003 同构工程决策](../adr/0003-co-located-dsl-and-isolated-examples.md)，本阶段制品将于对应教程验证完成后按需落盘：

- **实景截图资产**：存放于本阶段同级 `./assets/` 目录，记录画布变量配置、节点追踪与异常分支演练现场；
- **应用编排定义 (DSL)**：归档于仓库根目录 `dsl/03-workflow/`，提供可直接导入复现的脱敏 Workflow / Chatflow YAML。
