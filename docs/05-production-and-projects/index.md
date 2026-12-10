---
title: Stage 5 导读
order: 0
prev:
  text: Agent 推理策略深度拆解（Function Calling vs ReAct）
  link: /04-agent-and-tools/01-agent-reasoning-strategies
next: false
---

# Stage 5 · 生产运维与项目实战

> [!NOTE]
> 本阶段严格遵循 **先验证后入库** 原则：所有 Service API 流式联调、Langfuse 可观测性核验、向量库/容器生产调优参数、`difyctl` 跨环境迁移命令及三大端到端**项目级实战**均需真机实跑验证后随 Phase C 发布。当前页面作为**阶段导读**呈现生产交付全貌，不预设未建章节链接。

---

## 1. 学习目标与前置条件

作为整个课程体系的收官闭环阶段，本阶段同时覆盖**应用生产化**（API 鉴权代理、SSE 流式集成、Langfuse 评测追踪、流控降级）与**平台生产运维**（Docker Compose 加固、Qdrant / pgvector 调优、备份升级、CI/CD 与**工作区技能**治理），最终落地三大企业级项目实战：

- **学习目标**：实现前后端分离架构下的安全 SSE 流式代理与会话持久化；打通 Langfuse 全链路观测与回归评测集；掌握高可用基础设施参数调优、升级备份与 `difyctl` 多环境迁移/回滚；独立交付智能客服、长文档提取流水线与企业内部业务助手智能体三大综合系统。
- **前置门槛**：建议系统掌握前四个阶段（部署、`RAG`、`Workflow`、`Agent` 与工具集成），并具备 TypeScript / Python Web 服务开发与 Linux 运维基础。
- **课程参考**：整体课程设计约束详见 [架构与五阶段课程规划蓝图](../guide/dify-learning-blueprint.md)。

---

## 2. 规划章节矩阵

| 序号 | 拟定章节主题 | 核心理论与实战重点 | 实测验证目标 | 当前状态 |
| :--- | :--- | :--- | :--- | :--- |
| `01` | Service API 与流式 SSE 后端集成实战 | `/chat-messages` 与 `/workflows/run` 契约、SSE 流式事件解析、会话持久化与鉴权代理层设计 | 实跑 TypeScript SSE 前端与 Python 代理后端示例 | <VpBadge type="warning" text="待实操验证" /> |
| `02` | 应用可观测性、Langfuse 链路追踪与数据集评测 | Dify 内置标注日志、对接 Langfuse 观测 Token 成本与延时、构建回归评测集 | Langfuse / Dify 日志面板实测与指标核验 | <VpBadge type="warning" text="待实操验证" /> |
| `03` | 平台生产运维：高可用加固与 Qdrant / pgvector 调优 | Docker Compose 生产化改造（外部 PG / Redis / Nginx TLS）、Sandbox 隔离、Qdrant 与 pgvector 调优 | 核验真实配置参数与压测/健康检查流程 | <VpBadge type="warning" text="待实操验证" /> |
| `04` | Dify 版本升级、数据备份恢复与 `difyctl` CI/CD 迁移 | 数据库与存储卷冷/热备份策略、1.x 平滑升级 Checklist、跨环境 `difyctl` DSL 迁移与 Workspace Skill 治理 | 实测 `difyctl` 导入/导出与 `skill` 版本回滚命令 | <VpBadge type="warning" text="待实操验证" /> |
| `05` | 【项目实战一】企业私有知识库智能客服系统 | Chatflow + 混合检索 + Rerank + 敏感词护栏 + 人工转接回调 + 鉴权 BFF 网关 | 完整 DSL + BFF 配套工程实跑 + 实景截图 | <VpBadge type="warning" text="待实操验证" /> |
| `06` | 【项目实战二】自动化长文档解析与结构化提取流水线 | Workflow 并发迭代 + 分段摘要聚合 + Fail Branch 容错 + Webhook 异步回调业务系统 | 完整 DSL + Python 回调接收端实跑验证 | <VpBadge type="warning" text="待实操验证" /> |
| `07` | 【项目实战三】企业内部业务助手智能体（OpenAPI + MCP） | Agent 调度企业内部只读/受控写操作 API 与 MCP 服务 + 操作确认护栏与审计日志 | 完整 DSL + MCP Server 实跑 + 全链路追踪截图 | <VpBadge type="warning" text="待实操验证" /> |

---

## 3. 拟交付配套制品规划

遵循 [ADR-0003 同构工程决策](../adr/0003-co-located-dsl-and-isolated-examples.md)，本阶段将在实测闭环后按需建立完整三位一体项目级资产：

- **实景截图资产**：存放于本阶段同级 `./assets/` 目录；
- **应用编排定义 (DSL)**：归档于仓库根目录 `dsl/05-projects/`；
- **依赖隔离示例工程**：在仓库根目录按需建立 `examples/ts-chatflow-web/`（SSE Web 集成）、`examples/project-kb-support/`（智能客服配套 BFF 服务），并与 `examples/python-service-api/`、`examples/python-mcp-server/` 联动验证。
