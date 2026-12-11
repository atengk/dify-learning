---
title: Stage 5 导读
order: 0
prev:
  text: Workflow 发布为工具与多 Agent 协作模式
  link: /04-agent-and-tools/05-workflow-as-tool-and-multi-agent
next:
  text: Service API 与流式 SSE 后端集成实战
  link: /05-production-and-projects/01-service-api-and-sse
---

# Stage 5 · 生产运维与项目实战

> [!NOTE]
> 本阶段严格遵循 **先验证后入库** 原则：所有 Service API 流式联调、Langfuse 可观测性核验、向量库/容器生产调优参数、`difyctl` 跨环境迁移命令及三大端到端**项目级实战**均需真机实跑验证后随 Phase C 发布。当前页面作为**阶段导读**呈现生产交付全貌，不预设未建章节链接。

---

## 1. 学习目标与前置条件

作为整个课程体系的收官闭环阶段，本阶段同时覆盖**应用生产化**（`应用服务接口 (Service API)`、`前端鉴权代理层 (BFF Proxy)`、SSE 流式集成、流控降级、可观测评测）与**平台生产运维**（Docker Compose 外部 PG/Redis 与 TLS 加固、Qdrant / pgvector 调优、备份升级、CI/CD 与**工作区技能 (Workspace Skill)** 治理），最终落地三大企业级项目实战：

- **学习目标**：实现前后端分离架构下的安全 SSE 流式代理与会话持久化；打通 Langfuse 全链路观测与回归评测集；掌握高可用基础设施参数调优、升级备份与 `difyctl` 多环境迁移/回滚；独立交付智能客服、长文档提取流水线与企业内部业务助手智能体三大综合系统。
- **前置门槛**：建议系统掌握前四个阶段（部署、`RAG`、`Workflow`、`Agent` 与工具集成），并具备 TypeScript / Python Web 服务开发与 Linux 运维基础。
- **课程参考**：整体课程设计约束详见 [架构与五阶段课程规划蓝图](../guide/dify-learning-blueprint.md)。

---

## 2. 规划章节矩阵

| 序号 | 拟定章节主题 | 核心理论与实战重点 | 实测验证目标 | 当前状态 |
| :--- | :--- | :--- | :--- | :--- |
| `01` | [Service API 与流式 SSE 后端集成实战](./01-service-api-and-sse.md) | `应用服务接口 (Service API)`（`/chat-messages` 与 `/workflows/run`）、SSE 帧解析、会话持久化与协议层 `前端鉴权代理层 (BFF Proxy)` | 实跑原生 TS SSE 前端与 Python BFF 代理端点 | <VpBadge type="success" text="已发布" /> |
| `02` | 应用可观测性、Langfuse 链路追踪与数据集评测 | Dify `trace-langfuse`（OTLP/HTTP v4）链路追踪与回归评测集（`Phase C4` 策略性暂置，待独立 Langfuse 环境就绪后补齐） | Langfuse / Dify 日志面板实测与指标核验 | <VpBadge type="info" text="Phase C4 暂置" /> |
| `03` | [平台生产运维：高可用加固与 Qdrant / pgvector 调优](./03-production-ha-and-vector-tuning.md) | Docker Compose 生产化改造（外部 PG 双库、Override 解耦外部 Redis、Nginx TLS/`proxy_buffering off`）、Sandbox 隔离与 Qdrant/pgvector 调优 | `local-vm` 临时基准调优（后复原 `weaviate`）与隔离 HA/TLS 验证 | <VpBadge type="success" text="已发布" /> |
| `04` | [Dify 版本升级、数据备份恢复与 `difyctl` CI/CD 迁移](./04-upgrade-backup-and-cicd.md) | `dify` / `dify_plugin` 双库冷热备份与隔离恢复、`1.x` 升级预检、跨环境 `difyctl` DSL 迁移与 Workspace Skill 治理 | 实测 `dify-cicd-ops` 隔离恢复、`difyctl` 迁移与 Skill 版本回滚 | <VpBadge type="success" text="已发布" /> |
| `05` | [【项目实战一】企业私有知识库智能客服系统](./05-enterprise-kb-customer-support.md) | Chatflow + 混合检索 + Rerank + 敏感词护栏 + 人工转接回调 + 鉴权 BFF 网关 | 完整 DSL + BFF 配套工程实跑 + 实景截图 | <VpBadge type="success" text="已发布" /> |
| `06` | [【项目实战二】自动化长文档解析与结构化提取流水线](./06-long-document-extraction-pipeline.md) | Workflow 并发迭代 + 分段摘要聚合 + Fail Branch 容错 + Webhook 异步回调业务系统 | 完整 DSL + Python 回调接收端实跑验证 | <VpBadge type="success" text="已发布" /> |
| `07` | 【项目实战三】企业内部业务助手智能体（OpenAPI + MCP） | Agent 调度企业内部只读/受控写操作 API 与 MCP 服务 + 操作确认护栏与审计日志 | 完整 DSL + MCP Server 实跑 + 全链路追踪截图 | <VpBadge type="warning" text="待实操验证" /> |

---

## 3. 拟交付配套制品规划

遵循 [ADR-0003 同构工程决策](../adr/0003-co-located-dsl-and-isolated-examples.md)，本阶段将在实测闭环后按需建立完整三位一体项目级资产：

- **实景截图资产**：存放于本阶段同级 `./assets/` 目录；
- **应用编排定义 (DSL)**：归档于仓库根目录 `dsl/05-projects/`；
- **依赖隔离示例工程**：在仓库根目录按需建立 `examples/ts-chatflow-web/`（Vite + 原生 TypeScript SSE 客户端）、`examples/dify-cicd-ops/`（生产 HA Compose 模板、灾备恢复、CI/CD 迁移脚本与 Workspace Skill 资产）与 `examples/project-kb-support/`（Phase C5 智能客服配套 BFF 服务），并扩展 `examples/python-service-api/`（`service_proxy` BFF 代理与 `webhooks` 异步回调路由）与联动既有 `examples/python-mcp-server/`。
