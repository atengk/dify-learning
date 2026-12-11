---
title: 架构与五阶段课程规划蓝图
order: 2
next:
  text: Stage 1 导读
  link: /01-foundations/
---

# Dify Learning 架构与五阶段课程规划蓝图

> [!NOTE]
> 本文档沉淀了本项目通过多轮架构对齐后敲定的完整工程规划与课程设计蓝图，对应仓库级规范已同步固化至根目录 `AGENTS.md`、`CONTEXT.md` 及 `docs/adr/` 决策记录（`0001` ~ `0005`）。

---

## 1. 基线与核心约束总览

| 维度 | 敲定方案 |
| :--- | :--- |
| **目标平台基线** | **Dify Community v1.20.0**（Docker Compose 自部署为主线，辅以 Dify Cloud 差异对照） |
| **全站实测模型基线** | 基于 **通义 (`langgenius/tongyi/tongyi`)** 最小必需模型集：`qwen3.8-flash`（轻量 LLM）、`qwen4-max`（高阶推理 LLM，备选 `deepseek-v4.1-flash`）、`text-embedding-v4`（Embedding）、`gte-rerank-v2`（Rerank） |
| **工具链协同** | `difyctl` v1.20.0（本地 OAuth 登录态自动获取控制面操作）+ `chrome-devtools-mcp`（Web 控制台自选截图） |
| **知识库组织形态** | 按由简到难划分为 **5 大阶段专题目录** + 顶栏「学习路径 ▾」下拉导航 + 跨阶段 `prev`/`next` 串联；`docs/blog/` 专用于随笔与版本复盘 |
| **同构工程形态** | 三元同构：`docs/`（教程文档）+ `dsl/`（脱敏可导入 YAML）+ `examples/`（独立依赖隔离的 Python / TypeScript 实战工程） |
| **生产级聚焦** | 应用生产化（Langfuse 可观测、数据集评测、流控降级、脱敏）+ 平台生产运维（Docker Compose 加固、Qdrant / pgvector 调优、备份升级） |
| **内容质量铁律** | **先验证后入库**（严禁未实测/未核验内容写入文档）；单篇 20%~30% 理论 + 70%~80% 实战；Mermaid 流程图 + `./assets/` 相对路径截图 + 全载体脱敏 |

---

## 2. 仓库物理目录拓扑规划

```text
dify-learning/
├── docs/
│   ├── .vitepress/                       # 主题基建与配置（顶栏“学习路径 ▾”下拉、groupTitles 映射）
│   ├── adr/                              # 架构决策记录（0001 ~ 0004 已沉淀）
│   ├── agents/                           # Agent 协同与工单分流规范
│   ├── blog/                             # 学习随笔（踩坑复盘、1.20.0 特性速评、选型对比）
│   ├── components/                       # VitePress Zenith 交互短代码参考手册
│   ├── guide/                            # 全局学习路线总览与规划蓝图
│   ├── 01-foundations/                   # Stage 1：基础认知、部署与环境准备（含 ./assets/）
│   ├── 02-prompt-and-rag/                # Stage 2：Prompt 工程与 RAG / Knowledge Pipeline（重点加深）
│   ├── 03-workflow/                      # Stage 3：Workflow / Chatflow 编排与调试（重点加深）
│   ├── 04-agent-and-tools/               # Stage 4：Agent、插件生态与 MCP 集成（重点加深）
│   └── 05-production-and-projects/       # Stage 5：生产工程化、平台运维与端到端项目实战（重点加深）
├── dsl/                                  # 已脱敏可导入 Dify DSL 归档（按阶段/项目编号组织）
│   ├── 02-rag/
│   ├── 03-workflow/
│   ├── 04-agent/
│   └── 05-projects/
├── examples/                             # 依赖隔离的可运行集成子工程（不污染根目录 package.json）
│   ├── rag-corpus/                       # 脱敏合成企业 RAG 语料包、可控文档夹具与 Dataset API 建库/评测脚本
│   ├── python-service-api/               # Python (FastAPI) OpenAPI 工具后端、Service API BFF 代理与异步 Webhook 回调示例
│   ├── python-mcp-server/                # Python 自定义 MCP Server 实战示例
│   ├── ts-chatflow-web/                  # Vite + 原生 TypeScript 流式 SSE 对话与工作流集成示例
│   ├── dify-cicd-ops/                    # 生产 HA Compose 模板、灾备恢复、difyctl CI/CD 脚本与 Workspace Skill 资产
│   └── project-kb-support/               # Stage 5 业务级智能客服 BFF 网关、限流鉴权与人工坐席转接工作台
├── CONTEXT.md                            # 领域模型与统一词汇表
└── AGENTS.md                             # 项目级开发、验证与脱敏规则
```

---

## 3. 五阶段渐进式课程大纲（由简到难）

```mermaid
flowchart LR
  S1["Stage 1<br/>基础认知与部署<br/>(4 篇·快速打通)"] --> S2["Stage 2<br/>Prompt 与 RAG 管线<br/>(5 篇·重点深化)"]
  S2 --> S3["Stage 3<br/>Workflow / Chatflow<br/>(6 篇·重点深化)"]
  S3 --> S4["Stage 4<br/>Agent 与工具生态<br/>(5 篇·重点深化)"]
  S4 --> S5["Stage 5<br/>生产运维与项目实战<br/>(7 篇·重头闭环)"]
```

### Stage 1：`01-foundations/` — 基础认知、部署与环境打通（精炼入门，4 篇）

| 序号 | 拟定章节 | 核心理论与实战重点 | 截图 / 实测验证点 |
| :--- | :--- | :--- | :--- |
| `01` | Dify 1.20.0 核心架构与能力全景 | 应用类型矩阵（Chatbot / Agent / Chatflow / Workflow）、组件分层（Web/API/Worker/Sandbox/向量库） | Mermaid 架构图 + 控制台工作区首页截图 |
| `02` | Docker Compose 私有化部署与配置详解 | 服务拓扑解析、分层 `.env` 配置、向量库 Profile 切换、沙箱网络隔离与健康检查 | 基于 Rocky Linux 9.7 宿主机 Dify v1.20.0 的 Compose 实机启动、Profile 切换与故障复现闭环验证 |
| `03` | 模型供应商配置与首个应用实战 | 接入 LLM / Embedding / Rerank 模型、创建首个基础对话应用并调试预览 | `difyctl get model` 核验 + 模型配置与对话调试截图 |
| `04` | `difyctl` CLI 与 AI Agent 协同环境准备 | 安装验证、OAuth Device Flow 授权原理、`use workspace` 与只读探查（`get` / `describe`），建立“控制台 + CLI + Agent”实验底座 | 实测 `difyctl version`、`describe workspace`、`get console_app` 输出 |

---

### Stage 2：`02-prompt-and-rag/` — 提示词工程与 RAG 知识库深度实战（重点深化，5 篇）

| 序号 | 拟定章节 | 核心理论与实战重点 | 截图 / 实测验证点 |
| :--- | :--- | :--- | :--- |
| `01` | 结构化 Prompt 工程与上下文变量设计 | 系统提示词结构化模板、变量注入、开场白、对话前提示与引用归属配置 | 提示词编排面板截图 + 实测对比输出 |
| `02` | 知识库索引模式与文档分段清洗实战 | 高质量索引 vs 经济索引、通用分段 vs 父子分段、清洗规则与文档格式预处理 | 知识库分段预览截图 + 召回块对照 |
| `03` | Dify 1.x Knowledge Pipeline 知识管线实战 | 可编排知识处理管道原理、自定义文档解析流、多数据源同步管线构建 | 实测 Knowledge Pipeline 画布截图与 `difyctl` 知识库查询 |
| `04` | 混合检索、Rerank 重排与元数据过滤 | 向量检索 + 全文检索权重调优、Top-K / Score 阈值调参、Metadata 精确过滤策略 | 控制台召回测试（Retrieval Testing）对比截图 |
| `05` | 多知识库路由与 RAG 效果评估调优 | 问题重写（Query Rewrite）、多知识库联合召回策略与常见低召回排错清单 | 实测命中率对比记录与脱敏案例归档 |

---

### Stage 3：`03-workflow/` — Workflow 与 Chatflow 复杂编排与调试（重点深化，6 篇）

| 序号 | 拟定章节 | 核心理论与实战重点 | 截图 / 实测验证点 |
| :--- | :--- | :--- | :--- |
| `01` | Workflow 与 Chatflow 选型及变量生命周期 | 有状态 vs 无状态选型、Sys 系统变量、环境变量、会话变量、变量赋值（`assigner`）与节点输出引用规则 | 单 Chatflow 串联四类变量实测、`secret` 导出剔除验证与选型对照表 |
| `02` | 核心逻辑节点实战：LLM、问题分类、参数提取与模板转换 | 结构化输出（Structured Output）vs 参数提取器（Parameter Extractor）、意图路由（Question Classifier）、Jinja2 模板拼装 | 并行对照运行追踪截图 + 导出示例 DSL |
| `03` | 条件分支（IF/ELSE）、变量聚合与异常分支容错 | 多分支汇聚、变量聚合器（Variable Aggregator）、节点重试与 Fail Branch / Default Value 降级 | 确定性故障注入实测截图 + 容错分支拓扑图 |
| `04` | 循环（Loop）、迭代（Iteration）与列表并发控制 | List Operator 预处理、Iteration 并发度与错误处理模式、Loop 循环变量（`assigner`）与退出条件设计 | 实测迭代/循环运行日志截图 + 对应 `dsl/03-workflow/` 归档 |
| `05` | Code 代码节点与 HTTP Request 外部接口联动 | Python/JS 沙箱限制、数据清洗脚本、环境密钥头鉴权与 `ssrf_proxy` 内网拦截/放行机制 | Sandbox 边界实测 + 公网 API 与 `ssrf_proxy` 放行复现闭环 |
| `06` | `difyctl` 单节点调试、草稿测试与 DSL 版本管理 | `check dsl` 预检、`--draft-hash` 并发锁导入、`test console_app` / `test node --inputs`、`get run node` 排错与 `release` 发布 | 独立回归应用 `dify-learning-s3-cli-debug` 实测闭环 + 归档 DSL |

---

### Stage 4：`04-agent-and-tools/` — Agent 智能体、插件生态与 MCP 集成（重点深化，5 篇）

| 序号 | 拟定章节 | 核心理论与实战重点 | 截图 / 实测验证点 |
| :--- | :--- | :--- | :--- |
| `01` | Agent 推理策略深度拆解（Function Calling vs ReAct） | `agent-chat` 能力覆盖机制、`langgenius/agent` 策略节点双轨对照、`max_iteration` 控制与 `Agents (BETA)` 边界界定 | `agent-chat` 与 Workflow `Agent` 节点两套推理轨迹实景截图 + 归档双模板 |
| `02` | 内置工具与自定义 OpenAPI（Swagger）工具实战 | 内置 `time` 工具 + OpenAPI 3.1 Schema 规范、`api_key_header`（Custom / Bearer）与 `api_key_query` 双鉴权及 `ssrf_proxy` 放行 | 联调 `examples/python-service-api/` 完成工具调试与 Agent 多步调用截图 |
| `03` | Dify 1.x 插件生态架构与凭证治理 | `plugin_daemon` 生命周期、Marketplace 安装、`difyctl` 与控制台双路径凭证校验、`check console_app dependency` 依赖补装 | 实测 `langgenius/json_process` 依赖修复闭环 + `tavily`/`tongyi` 凭据校验拦截 |
| `04` | MCP（Model Context Protocol）服务端与工具集成 | 原生双向 MCP：Streamable HTTP / SSE 外部服务端接入（Bearer 鉴权）与 Dify 应用原生暴露为 `/mcp/server/<server_code>/mcp` | 实跑 `examples/python-mcp-server/` 双向闭环（`workflow` Client + 外部验证脚本） |
| `05` | Workflow 发布为工具与多 Agent 协作模式 | 发布独立子工作流为 Workflow-as-Tool、Supervisor `Chatflow`（`MemoryConfig`）协调多工具、上下文边界隔离与防死循环控制 | 联调 `05-subflow-change-check` 与 `05-multi-agent-supervisor` 并导出追踪截图 |

---

### Stage 5：`05-production-and-projects/` — 生产工程化、平台运维与项目级实战（重头闭环，7 篇）

| 序号 | 拟定章节 | 核心理论与实战重点 | 截图 / 实测验证点 |
| :--- | :--- | :--- | :--- |
| `01` | Service API 与流式 SSE 后端集成实战 | `应用服务接口 (Service API)`（`/chat-messages` 与 `/workflows/run`）契约、SSE 帧解析、会话持久化与 `前端鉴权代理层 (BFF Proxy)` | 实跑 `examples/ts-chatflow-web/` 与 `examples/python-service-api/`（`service_proxy`） |
| `02` | 应用可观测性、Langfuse 链路追踪与数据集评测（Phase C4 暂置） | Dify `trace-langfuse`（OTLP/HTTP v4）链路追踪与回归评测（因社区版 Evaluation 返回 404 且单机未配 Langfuse，Phase C4 暂置） | 后续具备独立 Langfuse 环境后补齐实测闭环 |
| `03` | 平台生产运维：高可用加固与 Qdrant / pgvector 调优 | `v1.20.0` 外部 PG/Redis（`docker-compose.override.yaml`）、Nginx TLS（`proxy_buffering off`）、Qdrant（`payload_m=16`）与 pgvector（`HNSW` / `PG_BIGM`）调优 | 在 `local-vm` 完成 Qdrant/pgvector 临时基准实测并恢复 `weaviate`，隔离核验 HA 与 TLS |
| `04` | Dify 版本升级、数据备份恢复与 `difyctl` CI/CD 迁移 | `dify` / `dify_plugin` 双库冷热备份与隔离恢复、`dify-env-sync.py` 升级 Checklist、跨环境 `difyctl` DSL 迁移与 Workspace Skill 治理 | 实测 `examples/dify-cicd-ops/` 备份隔离恢复、`difyctl` 迁移与 `nebulaops-incident-triage` Skill 版本回滚 |
| `05` | 【项目实战一】企业私有知识库智能客服系统 | Chatflow + 混合检索 + Rerank + 敏感词护栏 + 人工转接回调 + 鉴权 BFF 网关 | 完整 `dsl/05-projects/` + `examples/project-kb-support/` + 实景截图 |
| `06` | 【项目实战二】自动化长文档解析与结构化提取流水线 | Workflow 并发迭代 + 分段摘要聚合 + Fail Branch 容错 + Webhook 异步回调业务系统 | 完整 DSL + Python 回调接收端实跑验证 |
| `07` | 【项目实战三】企业内部业务助手智能体（OpenAPI + MCP） | Agent 调度企业内部只读/受控写操作 API 与 MCP 服务 + 操作确认护栏与审计日志 | 完整 DSL + MCP Server 实跑 + 全链路追踪截图 |

---

## 4. 质量门禁与执行工作流（实施期标准作业程序）

```mermaid
flowchart TD
  A["1. 确定目标章节"] --> B["2. 实操验证<br/>(difyctl / Docker / examples 实跑)"]
  B --> C{"3. 结果是否真实可复现?"}
  C -- 否 --> B
  C -- 是 --> D["4. chrome-devtools-mcp 控制台自选截图<br/>保存至 ./assets/ 并脱敏检查"]
  D --> E["5. 按 20~30% 理论 + 70~80% 实战撰写 Markdown<br/>同步归档 dsl/ 与 examples/"]
  E --> F["6. 运行 pnpm typecheck 与 pnpm build 验证零报错"]
```

---

## 5. 分期实施路线

1. **Phase A（起步骨架与导航落地 · 已完成）**：创建 `docs/01-*` ~ `docs/05-*` 目录骨架与阶段导读页、更新 `docs/.vitepress/config.ts` 顶栏「学习路径 ▾」下拉与 `groupTitles` 映射、刷新 [快速起步与学习路线](./getting-started.md) 学习路线总览与站内入口。
2. **Phase B（Stage 1 首轮实操与截图 · 已完成）**：已对接 Dify Community v1.20.0 实例及官方 `v1.20.0` 源码，通过 `difyctl` 与 `chrome-devtools-mcp` 完成 Stage 1 共 4 篇起步文档的实测核验、脱敏截图归档、撰写与构建验收。
3. **Phase C（Stage 2 ~ Stage 5 分段滚动交付 · 拆分为 `Phase C1 ~ C5`）**：
   为确保每次通过 `/to-spec -> /to-tickets` 拆分后，单个垂直切片恰好适配单次上下文窗口并产出约 220~350 行高密实战正文（含 1~2 张 Mermaid 图、2~4 张 1440×900 浅色脱敏截图及可运行工程/DSL），Phase C 按以下五个子阶段滚动交付：

   - **统一切片与制品约束**：
     - **常规篇「1 篇 = 1 切片」**：Stage 2、Stage 3、`04-01`/`03`/`05`、`05-02`/`03`/`04` 每篇独立成切片；
     - **前置工程与重型项目「底座 + 实战双切片」**：涉及新建 `examples/` 子工程或 Stage 5 三大综合项目时，先由前置切片交付可运行工程与 DSL 联调验证，再由下游切片专注端到端截图、实战正文撰写与阶段收口；
     - **`dsl/` 归档契约**：统一采用 `dsl/<阶段目录>/<序号>-<短语义名>.yml`（如 `dsl/02-rag/03-knowledge-pipeline.yml`、`dsl/05-projects/05-kb-support-chatflow.yml`），入库前须经 `difyctl check console_app dsl`（或实测导入）与 UUID/密钥脱敏核查；
     - **`examples/` 技术栈与内网联调**：Python 子工程（`rag-corpus`、`python-service-api`、`python-mcp-server`、`project-kb-support`）统一采用 `uv` 管理（服务端采用 FastAPI + Pydantic v2 + 官方 `mcp` Python SDK，语料与接口脚本采用 `httpx` + `pytest`）；`ts-chatflow-web` 采用轻量 Vite + 原生 TypeScript（零 UI 框架）聚焦 `fetch` + `ReadableStream` SSE 解析（配 `tsc --noEmit`、`vite build` 与解析器单测）；`dify-cicd-ops` 收纳生产 HA Compose 模板、灾备与 CI/CD 运维脚本及 Workspace Skill 目录。实操期间直接在本地实验环境同一局域网（宿主机 ↔ `local-vm`）启动服务供 Dify 实机双向回调，文档与 DSL 统一脱敏为语义占位地址；
     - **`python-service-api/` 增量演进**：`Phase C3` 先建 OpenAPI 工具后端 → `Phase C4` 增补 Service API SSE 代理 → `Phase C5` 增补异步 Webhook 回调路由。

   - **`Phase C1`（Stage 2 · Prompt 与 RAG 管线，6 切片 · 已完成）**：
     拆分为 1 个前置语料底座切片 + `01`~`05` 五篇实战切片，全程采用 `dify-learning-s2-*` 隔离命名与通义模型基线（`qwen3.8-flash` / `text-embedding-v4` / `gte-rerank-v2`）：
     1）前置交付 `examples/rag-corpus/`（虚构企业“星云智算 / NebulaOps”多格式语料：`.md`/`.csv` 与脚本可控生成的含噪 `.docx`/`.pdf`、`eval_queries.json` 黄金评测集，以及对接标准公开 `/v1/datasets` 与 `/retrieve` 的幂等建库与 Hit@K 评测脚本），并在工作区按需安装 `langgenius/*` 官方提取、分块与数据源插件；
     2）实战主线聚焦传统 **知识库 (Dataset)** 与 **知识管线 (Knowledge Pipeline)**（仅对 1.20.0 `knowledge_fs` / `knowledge-retrieval-v2` 做轻量边界对照），其中 `02-03` 优先实测 `local_file` + `Jina Reader` 出站连通并以内网分支流兜底，`02-05` 结合 Chatbot 多知识库召回与最小 Chatflow 路由演示输出 Hit@K 量化对照（不越界引入 Stage 5 Langfuse）；
     3）向 `dsl/02-rag/` 归档 `01-prompt-lab-chatbot.yml`、`03-knowledge-pipeline.yml`、`05-multi-kb-router-chatflow.yml` 三份核心脱敏 YAML。
   - **`Phase C2`（Stage 3 · Workflow 与 Chatflow 编排，6 切片 · 已完成）**：
     沿用 NebulaOps 业务域并保持 `examples/` 零新增工程，串行交付 `01`~`06` 六篇（严格拆分 `assigner` 变量赋值与 `variable-aggregator` 变量聚合器；纳入 `parameter-extractor` 与 `list-operator` 实战，将 `human-input` 与 `trigger-*` 划出实操主线仅作定位与 CLI 边界说明）；全量归档 `01`~`06` 共 6 份脱敏 YAML 至 `dsl/03-workflow/`（工作区统一采用 `dify-learning-s3-*` 隔离命名），并在 `03-05` 实测 `dify-sandbox` 边界及 `local-vm` `ssrf_proxy` 内网拦截与白名单恢复闭环。
   - **`Phase C3`（Stage 4 · Agent 与工具生态，7 切片 · 已完成）**：
     延续 NebulaOps 业务域并统一采用 `dify-learning-s4-*` 隔离命名，按**「依赖就近前置」**顺序串行交付 7 个切片：`04-01` → `examples/python-service-api/` → `04-02` → `04-03` → `examples/python-mcp-server/` → `04-04` → `04-05`：
     1）依据 [ADR-0004](../adr/0004-stage4-agent-dual-track-and-native-mcp.md)，Agent 主线采用「经典 `agent-chat` + Workflow `Agent` 节点（`langgenius/agent`）」双轨实战（`Agents (BETA)` 仅作选型对照），`04-03` 聚焦插件消费侧依赖修复（`langgenius/json_process`）与凭证治理（`tavily` / `tongyi`），`04-04` 全面实操 Dify v1.20.0 原生双向 MCP（Client 接入与 App-as-MCP-Server 暴露）；
     2）`examples/python-service-api/`（FastAPI `:8081`，`uv` + `pytest` 零网络单测）先交付 NebulaOps `/healthz`、服务状态、工单读写、变更窗口与 Query 鉴权探针 5 组 REST 接口（兼容 `X-Nebula-Key`/`Bearer` Header 与 `?api_key=` Query 双鉴权，模块化 Router 预留 C4/C5 扩展缝）；`examples/python-mcp-server/`（官方 `mcp` SDK `FastMCP` Streamable HTTP `/mcp` `:8082` + Bearer 头校验）交付 3 个诊断工具与外部 Dify MCP Server 验收脚本；宿主机联调期间在 `local-vm` 配置 `ssrf_proxy` 精确 `/32` 白名单并于验收后复原；
     3）向 `dsl/04-agent/` 归档 8 份脱敏 YAML（`01-agent-chat-classic.yml`、`01-agent-node-strategy.yml`、`02-openapi-agent-chat.yml`、`03-plugin-dependency-demo.yml`、`04-mcp-client-workflow.yml`、`04-dify-mcp-server-workflow.yml`、`05-subflow-change-check.yml`、`05-multi-agent-supervisor.yml`），并在各章明确冷导入重绑定前置步骤。
   - **`Phase C4`（Stage 5 上半程 · 生产工程化与运维篇 `01`/`03`/`04`，5 切片 · 已完成）**：
     基于 `local-vm` 既有 `qdrant:v1.8.3`/`pgvector:pg16` 镜像与 Dify `v1.20.0` 源码核验，正式纳入 **`05-01`、`05-03`、`05-04`** 三篇交付，按蓝图降级规则**策略性暂置 `05-02`**（`v1.20.0` 已重构为 `trace-langfuse` OTLP/HTTP v4、社区版内置 Evaluation 返回 `404` 且 `local-vm` 剩余内存有限，保持 `05-01` ↔ `05-03` 跨篇翻页直连，绝不阻塞 `Phase C5`），按以下 5 个垂直切片顺序推进：
     1）**Slice 1（协议层 BFF 与 TS SSE 底座）**：在 `examples/python-service-api/` 挂载 `service_proxy` Router（托管 `DIFY_*_API_KEY`、缺省对代理路由 `503` 快速失败且不破坏 Stage 4 启动/单测，支持可选 `NEBULAOPS_BFF_CLIENT_TOKEN` 与 CORS），新建零框架 `examples/ts-chatflow-web/`（Vite `/bff` 开发代理 + 原生 TS `fetch`/`ReadableStream` 解析器单测），复用 `dify-learning-s2-multi-kb-router` 与 `dify-learning-s3-cli-debug` 完成联调（不提前耦合 `05-05` 客服护栏与工单转接）；
     2）**Slice 2（`05-01` 教程）**：基于 Slice 1 实测结果与脱敏截图交付 `05-production-and-projects/01-service-api-and-sse.md`；
     3）**Slice 3（`05-03` 运维与向量调优）**：在 `local-vm` 依次切至 Qdrant 与 pgvector 对临时基准库采集索引元数据与查询延迟后彻底清理并恢复 `weaviate,postgresql,collaboration`，完成外部 PG（卸载 `postgresql` Profile）/ 外部 Redis（`docker-compose.override.yaml` 解除强依赖）/ Nginx TLS 与 `proxy_buffering off` 无损验证，落地 `examples/dify-cicd-ops/compose/` 与 `05-production-and-projects/03-production-ha-and-vector-tuning.md`；
     4）**Slice 4（`dify-cicd-ops` 脚本与实机灾备/CI/CD 底座）**：完善 `examples/dify-cicd-ops/`（`backup/`、`cicd/`、`skills/nebulaops-incident-triage/`），实测 `dify` / `dify_plugin` 备份并恢复至临时隔离 `postgres:15-alpine` 容器校验完整性、核验 `dify-env-sync.py` 升级预检，跑通 `difyctl` DSL 迁移与 Workspace Skill `v1 -> v2 -> 回滚` 及 `--draft-hash` 冲突测试；
     5）**Slice 5（`05-04` 教程与 `Phase C4` 收口）**：交付 `05-production-and-projects/04-upgrade-backup-and-cicd.md`，刷新 `05-production-and-projects/index.md` 状态徽标与跨篇 `prev`/`next` 链（跳过暂置 `05-02`），通过 `pnpm typecheck && pnpm build` 验收。
   - **`Phase C5`（Stage 5 下半程 · 三大企业级项目实战 `05`~`07`，6 切片 · 已完成）**：
     依据 [ADR-0005](../adr/0005-phase-c5-project-boundaries-and-guardrails.md) 锁定工程边界与全通道护栏策略，继续维持 `05-02`（Langfuse）策略性暂置，全阶段联调沿用 `local-vm` `ssrf_proxy` `/32` 精准白名单并于每项验收后安全复原，按以下 **6 个垂直切片**串行交付与终验闭环：
     1）**Slice 1（`05-05` 客服底座与 Chatflow 联调）**：新建 `examples/project-kb-support/`（`uv` + FastAPI `:8082` + 嵌入式双栏静态工作台，提供访客鉴权、滑动窗口限流 `429`、SSE 流式转发、`POST /api/handoff/tickets` 转接回调、坐席队列与人工接管互斥状态机——工单 `open`/`claimed` 期间暂停 AI 转发，结单 `resolved` 后恢复 AI）；在工作区创建并实测 `dify-learning-s5-kb-support`（复用 `rag-corpus` 隔离知识库 + 原生 `keywords` 双向 `Content Moderation` + `Question Classifier` 路由 + 会话变量 `handoff_ticket_id` 防重转接 + `Fail Branch` 兜底），归档脱敏 YAML 至 `dsl/05-projects/05-kb-support-chatflow.yml`；
     2）**Slice 2（`05-05` 客服教程与截图）**：基于 Slice 1 实跑记录与脱敏截图（控制台 Chatflow 画布/敏感词配置、`project-kb-support` 双栏转接与坐席接管视图）交付 `docs/05-production-and-projects/05-enterprise-kb-customer-support.md`；
     3）**Slice 3（`05-06` 长文档流水线与 `webhooks` 底座）**：在 `examples/python-service-api/` 增量挂载 `webhooks` Router（`include_in_schema=False`，提供 `POST /webhooks/v1/dify-doc-callback`、`X-Nebula-Webhook-Secret` / `X-Nebula-Signature` 验签、`workflow_run_id` 幂等去重、`?simulate_error=503` 降级演练与 `GET /webhooks/v1/callbacks`），并在 `examples/python-service-api/fixtures/` 随仓提供静态脱敏长文档夹具（`.md` + 预生成 `.pdf`）与一键触发脚本 `run-doc-pipeline`；构建并实测 `dify-learning-s5-doc-pipeline`（`Start` → `Document Extractor` → `Code` 分片 → `Iteration` 并行 `qwen3.8-flash` 结构化提取 + 单片容错 → `qwen4-max` 全局报告 → `HTTP Request` Webhook 回调与 `Fail Branch` 降级），归档 `dsl/05-projects/06-long-doc-extraction-workflow.yml`；
     4）**Slice 4（`05-06` 长文档教程与截图）**：基于 Slice 3 实跑日志与失败重试/降级截图交付 `docs/05-production-and-projects/06-long-document-extraction-pipeline.md`；
     5）**Slice 5（`05-07` 受控写操作/审计与业务助手联调）**：在 `examples/python-service-api/` 增量扩展 3 个 OpenAPI 3.1 Operation（`prepareServiceAction`、`executeServiceAction`、`listAuditLogs`，刷新 `nebulaops-openapi.json` 并保持 Stage 4 既有接口/单测兼容），复用 `examples/python-mcp-server/` 3 个只读诊断工具；构建并实测 `dify-learning-s5-biz-assistant`（Chatflow `Agent` 节点 + `MemoryConfig` + `qwen4-max` + 两阶段 `confirm_token` 后端强校验拦截/放行 + 不可变审计流水），归档 `dsl/05-projects/07-business-assistant-chatflow.yml`；
     6）**Slice 6（`05-07` 业务助手教程与全站收口）**：交付 `docs/05-production-and-projects/07-internal-business-assistant-agent.md`（含与原生 `Human Input` 节点的适用边界对比），接续 `05-04` ↔ `05-05` ↔ `05-06` ↔ `05-07` 跨篇 `prev`/`next` 翻页链，刷新 `docs/05-production-and-projects/index.md` 与 [快速起步与学习路线](./getting-started.md) 状态，完成 `local-vm` `ssrf_proxy` 安全复原、全仓脱敏检查及 `pnpm typecheck && pnpm build` 终验闭环。
