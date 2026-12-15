# 仓库协同与 Agent 开发规范 (Agent Guidelines)

本项目是【**Dify Learning**】，面向 **Dify Community v1.20.0**（兼顾 Dify Cloud 差异对照）的深度学习知识库、工作流编排与企业级应用实战矩阵。基于 VitePress 1.6+ 与 Vue 3.5（VitePress Zenith 底座）构建。

本文档定义了 AI Agent 与开发者在规划、编写文档、构建示例及维护本代码库时必须严格遵循的项目级核心规范与工程红线。

---

## 1. 核心架构与内容分类体系

### 1.1 默认主题扩展架构 (Extended Default Theme)
- **主题入口**：统一位于 `docs/.vitepress/theme/index.ts`，基于 VitePress 官方默认主题扩展，严禁裸写封闭主题；
- **布局插槽装配**：全局插槽与全站增强视图集中在 `docs/.vitepress/theme/Layout.vue`；
- **免导入交互短代码 (Auto-registered Shortcodes)**：所有交互组件统一以 `Vp` 为前缀（如 `<VpCard>`, `<VpVideo>`, `<VpApiTable>`），在 `index.ts` 中全局注册，允许在 Markdown 中免 `import` 直接书写；
- **原子化样式与图标**：样式优先采用 UnoCSS 原子类与 `i-lucide-*` 纯 CSS 图标体系，全站色彩引用 `--vp-c-brand-1` 等语义变量；
- **自动侧边栏扫描**：在 `docs/` 下按阶段专题目录组织（配合 Frontmatter `order` / `title`），由 `docs/.vitepress/utils/sidebar.ts` 自动生成侧边栏，无需手动硬编码路由。

### 1.2 循序渐进分类体系与职责边界
- **禁止平铺堆砌**：文档必须按由简到难的五大阶段专题目录分类存放，严禁将不同深度文档混杂在同一目录：
  1. `docs/01-foundations/`：初识 Dify、Docker Compose 部署与核心服务、模型配置、基础应用，以及末篇轻量 `difyctl` 与 AI Agent 协同环境准备；
  2. `docs/02-prompt-and-rag/`：提示词工程、索引分段清洗、Dify 1.x Knowledge Pipeline、混合检索与 Rerank、多知识库召回与 RAG 评测调优（重点深化）；
  3. `docs/03-workflow/`：Workflow vs Chatflow、变量体系、核心节点、分支与异常处理、Loop/Iteration 并发控制、Code/HTTP 联动、会话记忆、`difyctl` 节点/草稿测试与 DSL 导出导入（重点深化）；
  4. `docs/04-agent-and-tools/`：Agent 推理策略、自定义 OpenAPI 工具、Dify 1.x 插件生态架构与凭证治理、MCP 工具/服务端集成、Workflow 发布为工具与多 Agent 协作（重点深化）；
  5. `docs/05-production-and-projects/`：Service API 与 SSE 后端集成、Langfuse 可观测与自动化评测、Qdrant/pgvector 调优与高可用运维、`difyctl` 多环境 CI/CD 迁移与 Workspace Skill 治理，以及端到端项目级综合实战（重点深化）。
- **跨阶段阅读串联**：每个阶段尾篇与下一阶段首篇通过 Frontmatter 的 `next` / `prev` 显式互指，打通全键盘 `J`/`K` 翻页流。
- **随笔与专题解耦**：`docs/blog/` 仅用于记录阶段踩坑复盘、新版本速评与选型对比；体系化可复用教程一律归入上述阶段目录。

### 1.3 可插拔功能开关矩阵 (Pluggable Feature Switch Matrix)
全站进阶特性统一在 `docs/.vitepress/config.ts` 中的 `themeConfig.zenith` 进行强类型集中管控：
- **已启用的核心与增强特性**：`themePicker`（顶栏主题强调色盘选择器）、`blog`（学习随笔专栏）、`commandPalette`（`Ctrl/⌘ + K` 全局命令中心）、`imageLightbox`、`readingMetrics`、`readingProgressBar`、`linkPreview`、`keyboardShortcuts`、`codeFolding`、`zenMode`；
- **按需静默特性（默认 `false`）**：`i18n`、`versionSwitcher`、`helpful`、`zenModeToggle`、`contributors`、`banner`、`pwaStatus`；
- **单页 Frontmatter 绝对覆盖**：任意 Markdown 可通过 `helpful: true` 或 `readingMetrics: false` 进行局部覆盖。首页（`layout: home`）强制跳过正文增强组件。

---

## 2. 内容真实性、实战规范与工程红线

### 2.1 先验证后入库红线 (Verified-Before-Documented Invariant)
- **严禁写入未经真实验证的内容**：所有写入文档的 `difyctl` 命令参数、DSL 字段、节点行为、API 请求/响应体、部署环境变量、调优参数及代码示例，**必须经过实际验证**（通过 `difyctl` 对接真实 Dify v1.20.0 服务实测、`chrome-devtools-mcp` 界面实景核验、实际代码/容器运行验证或官方源码 Schema 核对）后方可写入文档；
- **严禁靠记忆补全或臆测**：若某项特性或接口受环境条件限制暂未实测，必须先补齐验证闭环或暂停写入，绝不允许将未验证的推测步骤包装为已实操教程。

### 2.2 单篇实战骨架与图文截图规范
- **理论与实战配比**：理论与实践兼顾但更注重实战，每篇核心实战文档推荐采用统一结构：**应用场景与目标 → Mermaid 流程图/架构图 → 核心原理解析（约 20%~30%）→ 分步实战操练（约 70%~80%，附截图、配置、DSL 或集成代码）→ 生产注意事项与常见排错**。
- **Dify 控制台截图与相对路径约定**：
  - 涉及 Dify 控制台操作引导与实景核验时，按下文「工具分工与鉴权约定」仅在需要界面截图时使用 `chrome-devtools-mcp`；
  - 截图文件统一保存在当前 Markdown 文档同级的 `./assets/` 相对目录下，并使用标准 Markdown 相对路径语法 `![图注说明](./assets/xxx.png)` 引用，以兼容 Vite 资源哈希打包、GitHub Pages 子路径及 Medium-zoom 灯箱放大（注意：`<VpImage>` 的动态 `:src` 不经过 Vite 相对路径静态资源转换，局部相对路径截图统一使用标准 Markdown 语法）。
- **零绝对路径红线 (Zero Absolute Path)**：
  严禁将 `file:///` 或包含宿主机盘符（如 `C:/`、`D:/`）的绝对路径写入任何 Markdown 交付物正文；文档间互链 100% 采用标准相对路径（如 `./`、`../`），源码引用采用工程相对路径。

### 2.3 项目级同构工程与隔离规范
- **三元同构**：`docs/`（教程文档）+ `dsl/`（按阶段或项目归档的已脱敏可导入 `.yml`）+ `examples/`（独立可运行的 Python / TypeScript 工程示例）。
- **依赖彻底隔离**：`examples/` 下各实战子工程维护各自独立的依赖声明（如 `pyproject.toml` 或子目录 `package.json`），严禁将业务示例依赖混入根目录 VitePress `package.json`。

### 2.4 机密脱敏与安全红线
- **禁止暴露模型 API Key 与全部关键凭据**：严禁在任何仓库文档、`dsl/*.yml`、`examples/` 工程、脚本、日志或对话回复中暴露用户已配置的模型供应商 API Key（如通义 DashScope / OpenAI / Anthropic 等）、服务间内部密钥（`SECRET_KEY`、`PLUGIN_DAEMON_KEY`、`PLUGIN_DIFY_INNER_API_KEY`、`SANDBOX_API_KEY`、`DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN`）、数据库/Redis 连接串、访问 Token、JWT、个人邮箱/账号密码或真实内网地址。
- **涉密必脱敏不变量**：在通过 `difyctl`、控制台、数据库、容器环境变量或日志探查环节一旦接触或读取到上述任意凭据与敏感信息，**一律强制脱敏处理**——在回复中自动掩码（如 `sk-***`），在文档与代码产物中统一替换为语义占位符（如 `app-YOUR_DIFY_API_KEY`、`YOUR_MODEL_API_KEY`、`YOUR_SECRET_TOKEN`、`https://your-dify-domain.example.com`）或环境变量表达式，严禁原样回填或直接输出；控制台截图前后必须核查并遮罩敏感字段。
- **工具分工与鉴权约定**：应用创建、配置变更、自动化探查、DSL 导出导入与节点测试优先使用 `difyctl`（依托本地 OAuth Device Flow 登录态自动完成）；`chrome-devtools-mcp` 仅用于页面可视化核验与实景截图，登录控制台时直接读取环境变量 `DIFY_CONSOLE_URL`、`DIFY_CONSOLE_EMAIL`、`DIFY_CONSOLE_PASSWORD`。严禁将真实内网地址、登录账号、密码或密钥写入任何仓库文件、脚本、日志或对话回复。

### 2.5 代码质量与运行期防御
- **集合空安全契约 (Null Safety)**：
  列表/集合无匹配数据时，统一返回空数组 `[]`，严禁返回 `null`；单个对象查询允许返回 `null`，但调用方必须前置卫语句拦截。
- **并发与单例无状态**：
  状态管理与 Composable 保持单例无状态或单向数据流，严禁使用非受管全局对象污染客户端运行期；涉及 DOM 与浏览器 API 访问必须前置 `typeof window !== 'undefined'` SSR 安全防御。
- **多媒体与流媒体规范**：
  - 插图优先采用相对路径或 `public/` 静态目录，禁止将大体积高清视频（>10MB）直接提交至 Git 仓库源码树；
  - 视频与流媒体必须维持 16:9 响应式比例（`aspect-ratio: 16 / 9`），并自带微光骨架屏与 PWA 离线断网优雅降级兜底。

### 2.6 默认模型与能力基线（实测已放行）
全站各阶段实战演练、脚本与 DSL 默认统一基于 **通义 (`langgenius/tongyi/tongyi`)** 最小已实测可用模型基线构建，禁止在未重新验证前将未授权模型设为默认主线：
- **LLM（轻量与通用主线）**：`qwen3.8-flash`（对话、提示词注入、问题重写、常规工作流节点与 Tool Calling）；
- **LLM（高阶与复杂推理）**：`qwen4-max`（复杂逻辑编排、高精度结构化输出与多 Agent 协作；推理链备选：`deepseek-v4.1-flash`）；
- **Text Embedding（向量化主线）**：`text-embedding-v4`（全阶段高质量知识库索引、分段与检索向量化）；
- **Rerank（重排主线）**：`gte-rerank-v2`（混合检索精排与多知识库重排；注意：`qwen3-rerank`、`qwen3-vl-rerank`、`qwen3-vl-plus`、`qwen3.8-max` 及 `openai*` / `openai_api_compatible` 嵌入模型在当前实验环境未获调用授权，不得作为硬性依赖写入主线实操）。

### 2.7 实验环境架构与资源基线
全站实战、脚本与运维演练统一基于可控的 **本地实验环境 (Local Lab Environment)** 开展（术语定义见 `CONTEXT.md`）：
- **单一可控全阶段环境**：使用本地虚拟机（如 SSH 别名 `local-vm`）部署的独立 **Dify Community v1.20.0** 实例承载 Stage 1~5 全部后续实验（含 Docker Compose 部署、Profile 切换、`sandbox`/`ssrf_proxy`/`INTERNAL_FILES_URL` 容器改造、Workflow/Agent/MCP 双向回调、Langfuse 可观测及升级备份演练）；
- **控制面与鉴权对齐**：本机 `difyctl` 默认登录态与系统级 `DIFY_CONSOLE_*` 环境变量统一指向该本地实验环境，不将真实内网 IP、邮箱、密码或 API Key 写入任何仓库文件；Stage 1~2 已基于既定通义基线与 `examples/rag-corpus` 完成并发布的文档继续有效，需要时可通过 `rag-corpus seed` 一键重建隔离语料库。

### 2.8 官方源码本地参考路径
- **本地 Dify 源码克隆目录**：`D:\My\dev\dify`（`langgenius/dify` 官方仓库本地克隆，当前检出位于 `v1.20.0` 同期提交 `a893217e5f`）。后续需要核验 Dify API 路由、Schema、`docker-compose.yaml`、`.defaults` 模板、`ssrf_proxy` Squid 规则或节点源码实现时，**优先直接检索本地 `D:\My\dev\dify`**，减少重复外部网络拉取（若涉及版本发布基线细微差异，以 `local-vm` 运行的 `v1.20.0` 正式 Tag 实例为准）。

---

## 3. 领域模型与协同工作流

### 3.1 领域统一语言 (Domain Glossary)
- 根目录 `CONTEXT.md` 是全站唯一的领域模型真理来源。新增或变更核心业务概念时，必须同步在此登记，保持架构词汇一致；
- 详见 [docs/agents/domain.md](./docs/agents/domain.md)。

### 3.2 架构决策记录 (ADR)
- 针对不可逆、影响深远或权衡显著的架构调整，在 `docs/adr/` 目录下按编号创建标准化决策记录（如 `0001-init-dify-learning.md`、`0002-progressive-stage-curriculum-and-cross-nav.md`）；
- 每次架构变更只增加不篡改历史。

### 3.3 工单追踪系统 (GitHub Issues)
- 基于 GitHub Issues 与 `gh` CLI 统一纳管需求、规格与任务工单；
- 严格遵循五大标准分流标签（`needs-triage`、`needs-info`、`ready-for-agent`、`ready-for-human`、`wontfix`）；
- 详见 [docs/agents/issue-tracker.md](./docs/agents/issue-tracker.md) 与 [docs/agents/triage-labels.md](./docs/agents/triage-labels.md)。

---

## 4. 常用开发与校验命令

```bash
# 启动本地开发服务（热重载，默认端口 5173）
pnpm dev

# 执行 TypeScript 严格类型检查
pnpm typecheck

# 构建生产级静态文档产物（输出至 docs/.vitepress/dist）
pnpm build

# 本地启动静态产物预览服务器
pnpm preview
```
