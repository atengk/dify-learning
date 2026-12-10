---
title: Stage 1 导读
order: 0
prev:
  text: 架构与五阶段课程规划蓝图
  link: /guide/dify-learning-blueprint
next:
  text: Dify 1.20.0 核心架构与能力全景
  link: /01-foundations/01-architecture-overview
---

# Stage 1 · 基础认知与部署

> [!NOTE]
> 本阶段严格遵循 **先验证后入库** 原则：Stage 1 共 4 篇起步教程已全部基于真实 **Dify Community v1.20.0** 实例与官方 `v1.20.0` 编排源码完成核验并随 Phase B 正式发布，可直接按序阅读或通过 `J`/`K` 键跨阶段连贯跳转至 Stage 2。

---

## 1. 学习目标与前置条件

本阶段定位为全站快速起步与实验底座建设阶段，旨在以精炼的 4 篇核心文档完成 Dify 平台架构认知、私有化部署与命令行控制面准备：

- **学习目标**：掌握 Dify 1.20.0 应用矩阵与服务端核心组件分层；完成 Docker Compose 私有化部署与环境检查；接入 LLM、Embedding 与 Rerank 模型并跑通首个对话应用；配置 `difyctl` CLI 与本地 OAuth 授权会话，建立“控制台 + CLI + AI Agent”联动实验底座。
- **前置门槛**：建议具备基础 Docker / Docker Compose 容器操作经验，并准备至少一组可用的大模型 API Key（或本地推理服务入口）。
- **课程参考**：整体课程设计约束详见 [架构与五阶段课程规划蓝图](../guide/dify-learning-blueprint.md)。

---

## 2. 规划章节矩阵

| 序号 | 拟定章节主题 | 核心理论与实战重点 | 实测验证目标 | 当前状态 |
| :--- | :--- | :--- | :--- | :--- |
| `01` | [Dify 1.20.0 核心架构与能力全景](./01-architecture-overview.md) | 应用类型矩阵（Chatbot / Agent / Chatflow / Workflow）、组件分层（Web / API / Worker / Sandbox / 向量库） | Mermaid 架构图 + 控制台工作区首页实景截图 | <VpBadge type="success" text="已发布" /> |
| `02` | [Docker Compose 私有化部署与配置详解](./02-docker-compose-deployment.md) | 服务拓扑解析、分层 `.env` 配置、向量库 Profile 切换、沙箱网络隔离与健康检查 | 已在 Rocky Linux 9.7 宿主机完成 Dify v1.20.0 实机启动、三层环境变量优先级、Sandbox 断网复现与 Qdrant/pgvector Profile 切换验证 | <VpBadge type="success" text="已发布" /> |
| `03` | [模型供应商配置与首个应用实战](./03-model-provider-and-first-app.md) | 接入 LLM / Embedding / Rerank 模型、创建首个基础对话应用并调试预览 | `difyctl get model` 核验 + 模型配置与调试截图 | <VpBadge type="success" text="已发布" /> |
| `04` | [`difyctl` CLI 与 AI Agent 协同环境准备](./04-difyctl-and-agent-setup.md) | 安装验证、OAuth Device Flow 授权机制、`use workspace` 与只读探查（`get` / `describe`） | 实测 `difyctl version`、`describe workspace`、`get console_app` 输出 | <VpBadge type="success" text="已发布" /> |

---

## 3. 拟交付配套制品规划

遵循 [ADR-0003 同构工程决策](../adr/0003-co-located-dsl-and-isolated-examples.md) 与“按需建目录、零空壳占位”原则，本阶段伴随实测交付的资产规划如下：

- **实景截图资产**：随 Phase B 实操截图并完成脱敏核查后，存放于本阶段同级 `./assets/` 目录；
- **应用编排定义与示例工程**：本阶段聚焦平台部署与命令行控制面准备，暂不涉及独立 `dsl/` 或 `examples/` 子工程交付物。
