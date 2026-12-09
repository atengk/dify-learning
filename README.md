# Dify Learning

> Dify 深度学习知识库、工作流编排与 Agent 应用实战矩阵（基于 **VitePress Zenith** 架构构建）。

本项目用于系统沉淀 **Dify** 原理拆解、私有化部署、RAG 检索调优、Workflow / Chatflow 编排、Agent 工具集成以及配套示例工程与学习随笔。

---

## ✨ 核心特色

- **系统化知识体系**：覆盖 Dify 基础部署、RAG 知识库、Workflow / Chatflow、Agent 与 LLMOps 工程实践；
- **沉浸阅读与旗舰交互**：集成专注阅读（`Alt+Z`）、全局命令中心（`Ctrl/⌘ + K`）、中文分词离线检索、动态强调色盘（Indigo / Emerald / Rose / Amber）与白皮书级 PDF 打印；
- **丰富可视化表达**：原生支持 Mermaid 流程图、Markmap 思维导图、LaTeX 数学公式、Shiki Twoslash 类型悬浮诊断与免导入短代码组件；
- **完整工程底座**：内置 Conventional Commits 校验钩子、CI 质量门禁、GitHub Pages 自动部署、多架构 Nginx Alpine 容器镜像（~25MB）与自动 Release 流水线。

---

## 🚀 快速起步

### 1. 环境准备

- **Node.js**：`>= 20.0.0`
- **pnpm**：`>= 9.0.0`

### 2. 安装依赖与本地预览

```bash
# 安装项目依赖
pnpm install

# 启动 VitePress 本地开发服务器（支持热重载，默认端口 5173）
pnpm dev
```

本地服务启动后，在浏览器访问 `http://localhost:5173` 即可实时查阅与编辑知识库。

### 3. 类型检查与生产构建

```bash
# 执行严格 TypeScript 类型诊断
pnpm typecheck

# 构建全站静态产物（输出至 docs/.vitepress/dist）
pnpm build

# 本地启动静态产物预览服务器
pnpm preview
```

### 4. 规范化提交与安全发版

```bash
# 交互式规范化提交（自动同步启用 .githooks/commit-msg 校验）
pnpm commit

# 发版前置演练（不产生实际 Git 变更）
pnpm release -- --dry-run

# 执行语义化发版
pnpm release v1.0.0
```

### 5. 容器化部署 (Docker ~25MB)

```bash
# 构建本地生产镜像
docker build -t dify-learning:latest .

# 启动容器（映射至本地 8080 端口）
docker run -d --name dify-learning -p 8080:80 dify-learning:latest
```

---

## 📁 核心目录结构

```text
dify-learning/
├── .github/                  # CI 质量门禁、Pages 部署、GHCR Docker 与自动发版流水线
├── .githooks/                # 原生 Shell Conventional Commits 提交校验钩子
├── deploy/                   # 生产级 Nginx 配置（Clean URLs、Gzip、静态长效缓存）
├── docs/                     # Dify 学习知识库与博客源码目录
│   ├── .vitepress/           # 站点配置、扩展默认主题、组件库与自动侧边栏工具
│   ├── adr/                  # 架构决策记录 (ADR)
│   ├── agents/               # 领域模型与工单协同规范
│   ├── blog/                 # 学习随笔与实践专栏
│   ├── components/           # 内置交互短代码组件参考手册
│   ├── guide/                # Dify 学习指南与课程规划蓝图
│   ├── 01-foundations/       # Stage 1 · 基础认知与部署（阶段导读及实测教程）
│   ├── 02-prompt-and-rag/    # Stage 2 · Prompt 与 RAG 管线（阶段导读及实测教程）
│   ├── 03-workflow/          # Stage 3 · Workflow 与 Chatflow 编排（阶段导读及实测教程）
│   ├── 04-agent-and-tools/   # Stage 4 · Agent 与工具生态（阶段导读及实测教程）
│   ├── 05-production-and-projects/ # Stage 5 · 生产运维与项目实战（阶段导读及综合项目）
│   ├── public/               # 静态公共资源（Logo、主题示例图等）
│   └── index.md              # 站点落地首页
├── scripts/                  # 规范提交 (commit.sh) 与发版防呆脚本 (release.sh)
├── Dockerfile                # Node 编译 + Nginx Alpine 两阶段轻量镜像
├── CONTEXT.md                # 统一领域语言定义与术语表
├── AGENTS.md                 # 仓库级开发与 AI 协同规范
└── package.json
```

> 配套的脱敏应用编排定义（`dsl/`）与依赖隔离示例子工程（`examples/`）遵循 [ADR-0003](./docs/adr/0003-co-located-dsl-and-isolated-examples.md) 按需延迟创建原则，将随后续阶段真实环境实测交付同步演进落地。

---

## 🧩 内置组件与写作参考

本项目保留了 **VitePress Zenith** 全套免 `import` 交互短代码组件（卡片网格、时间轴、API 参数契约表、双模主题图片、视频/B站/YouTube 嵌入、在线沙箱等），完整用法与效果演示请参阅：

- [交互短代码组件库总览](./docs/components/overview.md)
