---
title: Dify 1.20.0 核心架构与能力全景
order: 1
prev:
  text: Stage 1 导读
  link: /01-foundations/
next:
  text: Docker Compose 私有化部署与配置详解
  link: /01-foundations/02-docker-compose-deployment
---

# Dify 1.20.0 核心架构与能力全景

> [!NOTE]
> 本文全部架构组件、应用类型及能力矩阵均基于 **Dify Community v1.20.0** 官方编排定义与真实运行实例实测核验（含 `difyctl v1.20.0` 控制面查询与 Web 控制台 1440×900 浅色视口实景核验）；Dify Cloud 对照部分仅涵盖基于官方公开文档核验的托管边界差异。

---

## 1. 应用场景与学习目标

在开始部署 Dify 或拖拽节点之前，先建立清晰的“应用形态选型 + 服务端组件分层”全局心智模型，能避免后续工程中把简单问题复杂化，或在需要状态记忆与异常容错时选错底层应用模式。

阅读完本篇后，你将掌握以下核心能力：

1. **准确选型五类应用形态**：厘清 **工作流 (Workflow)**、**对话流 (Chatflow)**、**聊天助手 (Chatbot)**、**智能体 (Agent)** 与 **文本生成 (Text Generator)** 的运行机制与适用边界；
2. **理解 Dify 1.20.0 服务端分层拓扑**：看懂前端控制台、API 网关、异步 Worker、插件守护进程（Plugin Daemon）、代码沙箱（Sandbox）与 SSRF 安全代理的协同方式；
3. **厘清自部署与云服务边界**：明确 Dify Community 私有化部署与 Dify Cloud 托管服务在数据主权、本地模型、工作区与 OAuth 凭证管理上的核心差异；
4. **上手控制面交叉核验**：学会在阅读控制台界面的同时，通过 `difyctl` 快速核查服务端版本、工作区角色、已安装插件与可编排节点能力。

---

## 2. Dify 1.20.0 系统分层架构全景

对照 `langgenius/dify` `v1.20.0` 官方 Docker Compose 编排拓扑，整个平台可划分为 **接入路由层**、**核心业务与异步执行层**、**插件与沙箱安全隔离层** 以及 **持久化与向量存储层** 四大层次：

```mermaid
flowchart TB
  User["终端用户 / 业务系统<br/>(Browser / Service API / WebSocket)"] --> Nginx["Nginx 反向代理<br/>(HTTP / HTTPS / Certbot)"]

  subgraph AppLayer["核心业务与异步执行层"]
    Nginx --> Web["web<br/>(dify-web:1.20.0 · Next.js 控制台)"]
    Nginx --> Api["api & api_websocket<br/>(dify-api:1.20.0 · MODE=api)"]
    Api --> Redis["redis<br/>(缓存与 Celery Broker)"]
    Redis --> Worker["worker & worker_beat<br/>(文档解析 / 异步任务 / 定时调度)"]
    Api --> AgentBackend["agent_backend (v1.20.0)<br/>(Agent Beta 运行时)"]
    Api -.-> KFS["knowledge_fs (可选 Profile)<br/>(工作区文件与知识文件系统)"]
  end

  subgraph IsolationLayer["插件、沙箱与网络隔离层"]
    Api --> PluginDaemon["plugin_daemon (v0.6.15)<br/>(模型供应商 / 工具 / 扩展运行时)"]
    Api --> Sandbox["sandbox (v0.2.15)<br/>(Code 节点代码隔离执行)"]
    AgentBackend --> LocalSandbox["local_sandbox (v1.20.0)<br/>(Agent shellctl 沙箱)"]
    PluginDaemon --> SSRF["ssrf_proxy (Squid)"]
    Sandbox --> SSRF
    LocalSandbox --> AgentSSRF["agent_ssrf_proxy (Squid)"]
  end

  subgraph DataLayer["持久化与向量存储层"]
    Api --> DB["db_postgres (默认 Postgres 15)<br/>/ db_mysql"]
    Worker --> DB
    PluginDaemon --> DB
    Worker --> VectorDB["向量存储 (COMPOSE_PROFILES)<br/>Weaviate / Qdrant / pgvector / Milvus ..."]
    Api --> VectorDB
  end
```

> [!TIP]
> 在 Dify 1.20.0 架构中，`plugin_daemon` 与 `sandbox` 均通过独立容器与内部网络运行。特别是 `sandbox` 与 `local_sandbox` 的出站流量统一受 `ssrf_proxy` / `agent_ssrf_proxy` 转发控制，避免用户编排的 Code 节点或 HTTP 请求直接探测内网敏感服务。

---

## 3. 核心原理解析

### 3.1 五类应用形态选型矩阵

在 Dify 控制台创建应用时，界面将应用明确划分为**主推编排型**（工作流、Chatflow）与**新手适用基础型**（聊天助手、Agent、文本生成应用）。下表汇总了五类应用在底层模式、状态管理与编排方式上的核心差异：

| 控制台显示名称 | 本站标准术语 | 底层 `mode` 标识 | 有状态记忆 | DAG 节点画布 | 适用核心场景 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **工作流** | **工作流 (Workflow)** | `workflow` | 否（单轮无状态） | 是（Start → End） | 数据清洗、长文档摘要提取、批处理自动化流水线 |
| **Chatflow** | **对话流 (Chatflow)** | `advanced-chat` | 是（内建会话变量与历史） | 是（Start → Answer） | 复杂多轮客服、带意图路由与多知识库召回的对话系统 |
| **聊天助手** | **聊天助手 (Chatbot)** | `chat` | 是（会话上下文历史） | 否（单提示词配置面板） | 快速验证 Prompt 效果、轻量文档问答机器人 |
| **Agent** | **智能体 (Agent)** | `agent-chat` | 是（推理轨迹与对话记忆） | 否（推理策略 + 工具集） | 需要自主拆解任务并动态调用工具的多步目标求解 |
| **文本生成应用** | **文本生成 (Text Generator)** | `completion` | 否（单次表单提交） | 否（表单变量 + Prompt） | 翻译、文案改写、邮件生成、单次结构化摘要 |

### 3.2 核心服务端组件职责拆解

- **Web 与 API 双核（`web` / `api` / `api_websocket`）**：`web` 提供可视化编排画布、Prompt 调试预览、知识库管理与独立 WebApp；`api` 与 `api_websocket` 共享 `langgenius/dify-api:1.20.0` 镜像（`MODE: api`），分别承载控制台 HTTP 接口、Service API、SSE 流式输出与实时 WebSocket 事件推送。
- **异步任务调度（`worker` / `worker_beat`）**：共享同一个 `dify-api:1.20.0` 镜像并分别以 `MODE: worker` 与 `MODE: beat` 启动，依托 Redis 队列消费**检索增强生成 (RAG)** 文档切片、向量化入库、异步批处理与定时触发任务。
- **Dify 1.x 插件守护进程（`plugin_daemon`）**：自 Dify 1.x 起将模型供应商（如 OpenAI、通义、Moonshot、OpenAI-API-compatible）与外部工具从主 API 进程剥离至独立的 `dify-plugin-daemon`，实现插件独立安装、热更新与凭据隔离。
- **双沙箱安全隔离（`sandbox` & `local_sandbox`）**：`sandbox` 专责执行 Workflow/Chatflow 中 Code 节点的 Python / JavaScript 代码；`local_sandbox` 则在 1.20.0 中配合 `agent_backend` 提供受 `SHELLCTL_AUTH_TOKEN` 鉴权保护的 Agent 隔离运行空间。
- **工作区文件与知识系统（`knowledge_fs`）**：1.20.0 新增可选 `knowledge-fs` Profile，配合 Celery 工作池支持更大规模的知识文件系统暂存与异步处理管线。

### 3.3 Dify Community v1.20.0 与 Dify Cloud 边界对照

基于 Dify 官方文档核验的部署与产品边界，两者核心差异集中在基础设施控制权、多工作区与生态托管能力：

| 对比维度 | Dify Community v1.20.0（自部署主线） | Dify Cloud（官方 SaaS 托管） |
| :--- | :--- | :--- |
| **基础设施与数据主权** | 全部容器、数据库与向量库运行于自有服务器，Prompt 与知识库文档不离开内网 | 由官方全托管数据库、向量库与底层扩容，免服务器与 SSL 运维 |
| **本地 / 私有模型接入** | 原生打通内网模型网关（如 Ollama、vLLM、私有 OpenAI-API-compatible） | 依赖公网可达端点，无法直接回连本地内网推理服务 |
| **应用与文档配额** | 无软件层人为数量限制，仅受宿主机 CPU、内存与磁盘容量约束 | 受订阅套餐档位限制（团队人数、应用数量、文档向量存储配额） |
| **工作区与登录认证** | 单工作区为主（多工作区、SAML/OIDC SSO 属付费企业版能力） | 按套餐支持多成员工作区及云端标准账号体系 |
| **第三方 OAuth 工具集成** | 需自行向第三方平台申请并配置 OAuth Client 凭据 | 常见热门插件提供开箱即用的官方预设（Default）OAuth 授权体验 |

---

## 4. 分步实战与实景核验

下面结合真实 Dify Community v1.20.0 控制台与 `difyctl` 控制面，带你从界面布局、五类应用创建入口到后台实测节点矩阵完成一次完整核验。

### 4.1 核验 Dify 1.20.0 工作区与控制台全局入口

1. 使用浏览器打开部署好的 Dify 控制台并完成登录，进入左侧主导航栏的 **「工作室」** 页面。
2. 观察 Dify 1.20.0 控制台的核心一级入口布局：
   - **左侧全局导航**：依次提供 **主页**、**工作室**（应用构建与管理）、**Agents**（BETA 智能体专版入口）、**知识库**（文档分段与 **知识管线 (Knowledge Pipeline)**）、**联系人**、**Skills**（**工作区技能 (Workspace Skill)**）、**集成**（模型供应商与数据源全局配置）以及 **Marketplace**（插件市场）。
   - **顶部筛选与创建区**：支持按应用类型、标签、创建者及关键词过滤工作区应用，右上角提供 `Snippets` 入口及 **「+ 创建」** 菜单（支持新建空白应用、从模板创建或直接导入 **应用编排定义 (DSL)**）。

![Dify v1.20.0 工作室工作区总览](./assets/studio-workspace-overview.png)

::: details 使用 difyctl 复现与校验服务端版本及工作区状态
在终端直接运行只读命令，可快速核对当前连接的服务端版本、发行版本标识及所属工作区角色（以下示例已基于真实 Dify Community v1.20.0 实例验证，工作区 ID 已做脱敏占位）：

```bash
difyctl version --json
difyctl describe workspace --json
```

实测核心返回结构：

```json
{
  "client": {
    "version": "1.20.0",
    "channel": "stable"
  },
  "server": {
    "version": "1.20.0",
    "edition": "COMMUNITY"
  }
}
```

```json
{
  "id": "<workspace_id>",
  "name": "admin's Workspace",
  "role": "owner",
  "status": "normal"
}
```
:::

### 4.2 识别五类应用创建入口与编排边界

1. 在 **「工作室」** 右上角点击 **「+ 创建」 → 「创建空白应用」**，打开应用类型选择弹窗。
2. 注意弹窗中的分层引导设计：
   - 首行优先展示 **工作流** 与 **Chatflow** 两类具备可视化画布的编排引擎，右侧同步展示画布与预览交互示意图；
   - 点击展开下方 **「新手适用」** 折叠区，即可看到面向轻量场景的 **聊天助手**、**Agent** 与 **文本生成应用** 三类基础形态。

![Dify v1.20.0 创建空白应用五类应用矩阵面板](./assets/app-type-matrix-modal.png)

> [!TIP]
> 在实际选型时，可遵循“**能用简单应用直接解决的问题，不提前上复杂画布**”原则：Stage 1 先使用 **聊天助手 (Chatbot)** 跑通模型与基础提示词；进入 Stage 3 再使用 **工作流 (Workflow)** 与 **对话流 (Chatflow)** 实现多分支、循环迭代与代码联动。

### 4.3 核验当前工作区已安装插件与节点能力矩阵

除应用列表外，Dify 1.20.0 的真实能力边界取决于工作区内已激活的模型/工具插件（由 `plugin_daemon` 托管）以及后端引擎支持的工作流节点类型（`node_type`）。使用 `difyctl` 可一键拉取当前引擎实际注册的全部能力清单。

::: details 使用 difyctl 核验工作区插件列表与 29 类可编排节点
1. 查询当前工作区已安装的模型与工具插件：

```bash
difyctl get plugin --json
```

实测返回可见插件来源于 Marketplace，且通过 `category` 与 `provides` 清晰区分模型供应商插件（`model_provider`）与工具插件（`tool_provider`）：

```json
{
  "data": [
    {
      "plugin_id": "langgenius/openai_api_compatible",
      "version": "0.0.87",
      "category": "model",
      "label": "OpenAI-API-compatible",
      "source": "marketplace"
    },
    {
      "plugin_id": "langgenius/tongyi",
      "version": "0.2.31",
      "category": "model",
      "label": "通义",
      "source": "marketplace"
    },
    {
      "plugin_id": "langgenius/json_process",
      "version": "0.0.14",
      "category": "tool",
      "label": "JSON 处理",
      "source": "marketplace"
    }
  ]
}
```

2. 查询当前 Dify v1.20.0 服务端支持的全部编排节点类型：

```bash
difyctl get node_type --json
```

实测共返回 **29 种节点类型**，涵盖核心对话与逻辑节点（`start`、`end`、`answer`、`llm`、`if-else`、`question-classifier`、`parameter-extractor`、`template-transform`、`variable-aggregator`、`assigner`）、检索与知识管线节点（`knowledge-retrieval`、`knowledge-retrieval-v2`、`knowledge-index`、`datasource`、`document-extractor`）、批处理与扩展节点（`iteration`、`loop`、`list-operator`、`code`、`http-request`、`tool`、`agent`、`human-input`）以及触发器节点（`trigger-plugin`、`trigger-schedule`、`trigger-webhook`）。
:::

---

## 5. 选型决策建议与常见架构误区

### 5.1 五分钟应用选型决策树

```mermaid
flowchart TD
  Start["确定核心业务目标"] --> Q1{"是否需要多轮对话记忆?"}
  Q1 -- "否（单轮任务）" --> Q2{"是否涉及多步分支、API 或批处理?"}
  Q2 -- "否" --> TG["选择：文本生成 (Text Generator)"]
  Q2 -- "是" --> WF["选择：工作流 (Workflow)"]

  Q1 -- "是（多轮交互）" --> Q3{"是否需要固定审批流/条件路由或严格约束回复链路?"}
  Q3 -- "是" --> CF["选择：对话流 (Chatflow)"]
  Q3 -- "否" --> Q4{"是否需要模型自主规划并动态挑选多个工具?"}
  Q4 -- "是" --> AG["选择：智能体 (Agent)"]
  Q4 -- "否" --> CB["选择：聊天助手 (Chatbot)"]
```

### 5.2 新手常见架构误区与排错要点

1. **误把单次接口任务做成对话流 (Chatflow)**：如果后端系统仅需调用一次 Dify 接口把长文本总结成 JSON，应选用无状态的 **工作流 (Workflow)**（通过 `/workflows/run` 调用），避免额外维护 `conversation_id` 与无谓消耗多轮记忆上下文窗口。
2. **忽略 `plugin_daemon` 独立运行状态**：Dify 1.x 与早期的 0.x 架构最大区别在于模型与工具全面插件化。若控制台「集成」页面提示模型供应商不可用或加载超时，优先排查 `plugin_daemon` 容器日志及数据库连通性，而非仅检查 `api` 容器。
3. **Code 节点或 HTTP 节点请求内网地址被拦截**：默认架构中 `sandbox` 与工具外呼流量经过 `ssrf_proxy` 受控代理；当需要调试私有接口时，应先排查 SSRF 代理白名单配置与 `COMPOSE_PROFILES` 网络策略。
4. **未区分 `chat` 与 `advanced-chat` 导致自动化建流踩坑**：在 Dify 控制台创建的轻量 **聊天助手 (Chatbot)** 底层为 `chat` 模式；而通过 `difyctl create console_app` 新建的对话型应用为 `advanced-chat`（即 **对话流 (Chatflow)**）。在后续篇目中，我们会分别演示控制台与命令行双路径的最佳实践。

---

> 下一篇我们将进入 [Docker Compose 私有化部署与配置详解](./02-docker-compose-deployment.md)，深入拆解官方 `v1.20.0` 编排文件、`docker/envs/` 分层配置与核心环境变量。
