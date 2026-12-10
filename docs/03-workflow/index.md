---
title: Stage 3 导读
order: 0
prev:
  text: 多知识库路由与 RAG 效果评估调优
  link: /02-prompt-and-rag/05-multi-kb-routing-and-rag-eval
next:
  text: Workflow 与 Chatflow 选型及变量生命周期
  link: /03-workflow/01-workflow-vs-chatflow-and-variables
---

# Stage 3 · Workflow 与 Chatflow 编排

> [!NOTE]
> 本阶段严格遵循 **先验证后入库** 原则：全部 6 篇核心教程与配套脱敏 **应用编排定义 (DSL)** 均已在真实 **Dify Community v1.20.0** 本地实验环境完成实机编排验证、流式追踪与截图留档，可直接按序跟学并利用 `difyctl` 一键复现。

---

## 1. 学习目标与前置条件

本阶段全面展开复杂有向无环图（DAG）应用编排实战，深入对比无状态**工作流 (Workflow)** 与有状态**对话流 (Chatflow)** 的架构差异及工程调优细节：

- **学习目标**：掌握系统变量、环境变量、会话变量、变量赋值（`assigner`）与节点输出的生命周期流转；熟练组合 LLM 结构化输出、问题分类、参数提取（`parameter-extractor`）、Jinja2 模板、IF/ELSE 分支、变量聚合器（`variable-aggregator`）与 Fail Branch / Default Value 异常容错；攻克 `list-operator` 预处理、Loop / Iteration 并发边界控制、Sandbox 代码沙箱与 HTTP Request（含 `ssrf_proxy` 策略）联动；利用 `difyctl` 执行单节点调试、草稿测试与 DSL 版本管理。
- **前置门槛**：建议完成 [Stage 1](../01-foundations/index.md) 模型接入与 [Stage 2](../02-prompt-and-rag/index.md) 提示词及检索节点基础实践。
- **课程参考**：整体课程设计约束详见 [架构与五阶段课程规划蓝图](../guide/dify-learning-blueprint.md)。

---

## 2. 规划章节矩阵

| 序号 | 拟定章节主题 | 核心理论与实战重点 | 实测验证目标 | 当前状态 |
| :--- | :--- | :--- | :--- | :--- |
| `01` | [Workflow 与 Chatflow 选型及变量生命周期](./01-workflow-vs-chatflow-and-variables.md) | 有状态 vs 无状态选型、Sys 系统变量、环境变量、会话变量、变量赋值（`assigner`）与节点输出引用规则 | 单 Chatflow 串联四类变量实测、`secret` 导出剔除验证与选型对照表 | <VpBadge type="success" text="已发布" /> |
| `02` | [核心逻辑节点实战：LLM、问题分类、参数提取与模板转换](./02-core-logic-nodes-and-structured-output.md) | 结构化输出（Structured Output）vs 参数提取器（Parameter Extractor）、意图路由（Question Classifier）、Jinja2 模板拼装 | 并行对照运行追踪截图 + 示例 DSL 导出 | <VpBadge type="success" text="已发布" /> |
| `03` | [条件分支（IF/ELSE）、变量聚合与异常分支容错](./03-if-else-aggregator-and-error-handling.md) | 多分支汇聚、变量聚合器（Variable Aggregator）、节点重试与 Fail Branch / Default Value 降级 | 确定性故障注入实测截图 + 容错分支拓扑图 | <VpBadge type="success" text="已发布" /> |
| `04` | [循环（Loop）、迭代（Iteration）与列表并发控制](./04-loop-and-iteration) | List Operator 预处理、Iteration 并发度与错误处理模式、Loop 循环变量（`assigner`）与退出条件设计 | 实测迭代/循环运行日志截图 + 归档至 `dsl/03-workflow/` | <VpBadge type="success" text="已发布" /> |
| `05` | [Code 代码节点与 HTTP Request 外部接口联动](./05-code-and-http-request) | Python / JS 沙箱限制、数据清洗脚本、环境密钥头鉴权与 `ssrf_proxy` 内网拦截/放行机制 | Sandbox 边界实测 + 公网 API 与 `ssrf_proxy` 放行复现闭环 | <VpBadge type="success" text="已发布" /> |
| `06` | [`difyctl` 单节点调试、草稿测试与 DSL 版本管理](./06-difyctl-debug-and-release) | `check dsl` 预检、`--draft-hash` 并发锁导入、`test console_app` / `test node --inputs`、`get run node` 排错与 `release` 发布 | 独立回归应用 `dify-learning-s3-cli-debug` 实测闭环 + 归档 DSL | <VpBadge type="success" text="已发布" /> |

---

## 3. 拟交付配套制品规划

遵循 [ADR-0003 同构工程决策](../adr/0003-co-located-dsl-and-isolated-examples.md)，本阶段制品将于对应教程验证完成后按需落盘：

- **实景截图资产**：存放于本阶段同级 `./assets/` 目录，记录画布变量配置、节点追踪与异常分支演练现场；
- **应用编排定义 (DSL)**：归档于仓库根目录 `dsl/03-workflow/`，提供 `01`~`06` 共 6 份可直接导入复现的脱敏 Workflow / Chatflow YAML。
