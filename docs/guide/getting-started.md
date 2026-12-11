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
  A["1. 基础认知与部署<br/>Docker Compose / 模型 / difyctl"] --> B["2. Prompt 与 RAG 管线<br/>分段清洗 / Knowledge Pipeline / Rerank"]
  B --> C["3. Workflow / Chatflow<br/>分支 / 并发迭代 / 代码与 HTTP"]
  C --> D["4. Agent 与工具生态<br/>OpenAPI / 插件 / MCP 集成"]
  D --> E["5. 生产运维与项目实战<br/>API 集成 / Langfuse / 高可用"]
```

---

## 2. 核心学习模块规划

<VpCardGrid :cols="2">
  <VpCard
    title="Stage 1 · 基础认知与部署"
    desc="覆盖 Dify 1.20.0 架构全景、Docker Compose 私有化部署、模型接入与 difyctl 实验底座搭建。"
    icon="i-lucide-server"
    badge="Stage 1"
    badgeType="info"
    link="../01-foundations/"
  />
  <VpCard
    title="Stage 2 · Prompt 与 RAG 管线"
    desc="深入提示词工程、索引与父子分段清洗、Knowledge Pipeline 管线、混合检索权重与 Rerank 调优。"
    icon="i-lucide-database"
    badge="Stage 2"
    badgeType="tip"
    link="../02-prompt-and-rag/"
  />
  <VpCard
    title="Stage 3 · Workflow 与 Chatflow 编排"
    desc="拆解变量生命周期、逻辑与异常分支、循环并发控制、代码/HTTP 联动及 difyctl 单节点调试。"
    icon="i-lucide-git-branch"
    badge="Stage 3"
    badgeType="purple"
    link="../03-workflow/"
  />
  <VpCard
    title="Stage 4 · Agent 与工具生态"
    desc="打通 Function Calling / ReAct 推理调优、OpenAPI 工具、1.x 插件凭证治理、MCP 服务与多 Agent 协作。"
    icon="i-lucide-bot"
    badge="Stage 4"
    badgeType="info"
    link="../04-agent-and-tools/"
  />
  <VpCard
    title="Stage 5 · 生产运维与项目实战"
    desc="覆盖 SSE 流式集成、高可用与向量库调优、灾备 CI/CD 迁移及三大企业级项目闭环（05-02 Langfuse 策略性暂置）。"
    icon="i-lucide-rocket"
    badge="Stage 5"
    badgeType="success"
    link="../05-production-and-projects/"
  />
  <VpCard
    title="架构与五阶段课程规划蓝图"
    desc="查阅完整 27 篇章节大纲、三元同构制品规划、先验证后入库作业规范与分期实施路线。"
    icon="i-lucide-book-open"
    badge="课程蓝图"
    badgeType="tip"
    link="./dify-learning-blueprint.md"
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
