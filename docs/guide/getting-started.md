---
title: 快速起步与学习路线
order: 1
---

# Dify Learning 快速起步

欢迎来到 **Dify Learning**！这是一个用于系统沉淀 **Dify** 原理学习、工作流实战、DSL 编排案例与工程化落地的现代化技术知识库。

本项目基于 **VitePress Zenith** 文档基建构建，开箱即用支持 Mermaid 架构图、Markmap 思维导图、LaTeX 公式、Shiki Twoslash 类型提示、沉浸专注阅读（`Alt+Z`）与离线全文检索（`Ctrl/⌘ + K`）。

---

## 1. Dify 学习路线全景

```mermaid
flowchart LR
  A["1. 基础与部署<br/>Docker Compose / 模型接入"] --> B["2. 提示词与 RAG<br/>分段清洗 / 混合检索 / Rerank"]
  B --> C["3. Workflow / Chatflow<br/>分支 / 迭代 / 代码 / HTTP 节点"]
  C --> D["4. Agent 与工具生态<br/>OpenAPI / MCP / 多步推理"]
  D --> E["5. 工程化与 LLMOps<br/>API 集成 / 可观测性 / DSL 管控"]
```

---

## 2. 核心学习模块规划

<VpCardGrid :cols="2">
  <VpCard
    title="环境部署与模型治理"
    desc="记录 Dify 本地与生产环境 Docker Compose 部署、模型供应商接入与环境变量调优。"
    icon="i-lucide-server"
    badge="阶段一"
    badgeType="info"
  />
  <VpCard
    title="RAG 知识库调优"
    desc="深入理解索引模式、父子分段、混合检索权重与 Rerank 重排对召回准确率的影响。"
    icon="i-lucide-database"
    badge="阶段二"
    badgeType="tip"
  />
  <VpCard
    title="Workflow 复杂流编排"
    desc="拆解真实业务工作流（文本提取、并发迭代、异常处理与 DSL 导出复用）。"
    icon="i-lucide-git-branch"
    badge="阶段三"
    badgeType="purple"
  />
  <VpCard
    title="Agent 与外部 API 集成"
    desc="打通业务后端 API、自定义工具与 MCP Server，构建可落地的企业级智能体应用。"
    icon="i-lucide-bot"
    badge="阶段四"
    badgeType="success"
  />
</VpCardGrid>

---

## 3. 本地知识库开发与预览

在项目根目录下执行以下命令即可在本地编辑与预览知识库文档。下方选项卡支持全站包管理器偏好联动：

### 安装项目依赖

<PackageManagerTabs />

### 启动本地热重载服务

<PackageManagerTabs command="run" script="dev" />

### 执行严格类型检查

<PackageManagerTabs command="run" script="typecheck" />

### 构建生产静态站点

<PackageManagerTabs command="run" script="build" />

---

## 4. 写作与组件参考

在本知识库的任意 Markdown 页面中，均已全局注册丰富的交互短代码组件（如 `<VpCard>`、`<VpTimeline>`、`<VpApiTable>`、`<VpImage>` 等，无需手动 `import`）。

- 详细阶段目录规划与课程大纲，请参阅：[架构与五阶段课程规划蓝图](./dify-learning-blueprint.md)
- 组件调用语法与在线效果演示，请参阅：[交互短代码组件库总览](../components/overview.md)
- 领域统一术语表请参阅仓库根目录 `CONTEXT.md`，架构决策记录请参阅 [ADR-0001](../adr/0001-init-dify-learning.md)、[ADR-0002](../adr/0002-progressive-stage-curriculum-and-cross-nav.md) 与 [ADR-0003](../adr/0003-co-located-dsl-and-isolated-examples.md)
