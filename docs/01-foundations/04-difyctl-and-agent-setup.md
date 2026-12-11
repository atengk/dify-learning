---
title: difyctl CLI 与 AI Agent 协同环境准备
order: 4
prev:
  text: 模型供应商配置与首个应用实战
  link: /01-foundations/03-model-provider-and-first-app
next:
  text: Stage 2 导读
  link: /02-prompt-and-rag/
---

# difyctl CLI 与 AI Agent 协同环境准备

> [!NOTE]
> 本文全部 `difyctl` 命令结构、Flags、参数 Schema、`OAuth Device Flow` 机制及只读查询返回示例，均已在真实 **Dify Community v1.20.0** 实例与 `difyctl v1.20.0` 客户端上实测验证。本篇聚焦**安装核验、无头授权、只读巡检与 AI Agent 安全协同底座**；应用创建、节点单步调试与 **应用编排定义 (DSL)** 导入导出将在 Stage 3 深入展开。

---

## 1. 应用场景与学习目标

在进入 Stage 2 RAG 调优与 Stage 3 复杂工作流编排之前，我们需要先打通“Web 控制台可视化 + `difyctl` 命令行控制面 + AI Coding Agent 协同”的底层实验底座。仅靠人工在网页端逐个点开应用和模型列表不仅效率低，也让 AI 协作者难以感知你当前 Dify 工作区的真实资产。

完成本篇学习与实操后，你将掌握以下能力：

1. **校验 `difyctl` 安装与服务端版本匹配**：理解 `difyctl` “动态命令树由 Dify 服务端实时下发”的架构机制；
2. **完成 OAuth Device Flow 无头授权**：掌握适合人工终端、AI Agent 与无 Keyring 容器环境的安全登录流及 `use workspace` 绑定逻辑；
3. **熟练使用四层 `help` 检索与只读探查矩阵**：用 `--json` 高效查询工作区、应用详情、模型、插件、知识库与**工作区技能 (Workspace Skill)**；
4. **构建安全可控的 AI Agent 协同工作流**：明确 `read` / `write` / `destructive` 操作边界与环境变量鉴权分离原则。

---

## 2. OAuth Device Flow 授权与协同原理

与传统把 API Key 明文写死在脚本中的方式不同，**Dify 命令行编排 (`difyctl`)** 默认采用标准的 **OAuth Device Flow** 完成账号级控制面授权，并把命令发现与执行解耦：

```mermaid
sequenceDiagram
  autonumber
  actor User as 开发者
  participant Agent as AI Coding Agent / 终端
  participant CLI as difyctl CLI
  participant Server as Dify v1.20.0 服务端

  Agent->>CLI: 1. difyctl login --server <url> --no-browser --no-wait
  CLI->>Server: 请求 Device Code 与验证 URL
  Server-->>CLI: 返回 verification_uri 与 user_code
  CLI-->>Agent: 输出 JSON（保存挂起登录态并立即退出）
  Agent-->>User: 展示授权链接与一次性验证码
  User->>Server: 2. 在浏览器登录并批准设备授权
  Agent->>CLI: 3. difyctl login --resume
  CLI->>Server: 轮询交换 OAuth Access Token
  Server-->>CLI: 签发 Token 并拉取最新服务端 Operation Catalog
  CLI-->>Agent: 返回已登录账号 email 与默认 workspace_id
```

---

## 3. 核心原理解析

### 3.1 为什么 `difyctl` 没有写死全部业务命令？

在 `difyctl` v1.20.0 的架构设计中，CLI 本身只内置基础本地指令（`login`、`logout`、`version`、`use`、`get config` / `set config`、`help`），而所有面向 Dify 资源的操作（如 `get console_app`、`describe node_type`、`get knowledge_base`）都由**连接的目标 Dify 服务端发布一份 Operation Catalog** 动态生成。

这意味着：
- 当你升级或连接不同版本的 Dify 服务端时，可执行命令树与每个参数的 JSON Schema 都会自动保持与服务端一致；
- 每条命令都会显式标注 **`effect`**（`read` 只读、`write` 写入、`destructive` 破坏性不可逆覆盖/删除），是 AI Agent 判断“可直接查询”还是“必须先向人确认”的核心护栏依据。

### 3.2 工作区固定（Pin）与环境变量优先级

- **`difyctl use workspace <id>`**：将目标工作区 ID 绑定在当前设备本地配置中，后续命令会自动注入 `workspace_id` 参数；该绑定**仅作用于 `difyctl` 本身**，不会改变你在 Web 控制台当前切换的工作区。
- **`DIFY_WORKSPACE_ID`**：单次调用覆盖工作区绑定。
- **`DIFY_OUTPUT=json`**：在自动化脚本或 Agent 会话中强制所有 Help、错误与数据均以 JSON 结构输出（等价于每条命令附带 `--json`）。
- **无 Keyring 沙箱 / CI 场景**：默认令牌写入系统 Keyring；在无 DBus/Keyring 的容器或 CI 中，可登录时增加 `--no-keyring` 并配合持久化目录 `DIFY_CONFIG_DIR`，或者在纯非交互脚本中注入 `DIFY_SERVER` 与 `DIFY_TOKEN`。

---

## 4. 分步实战操练

### 4.1 安装 `difyctl` CLI、Agent Skill 与版本核验

1. **安装 `difyctl` CLI（按客户端系统二选一）**

   `difyctl` 以独立可执行二进制形式随 `langgenius/dify` GitHub Releases 发布。为与本教程 **Dify Community v1.20.0** 基线严格匹配，推荐通过 `DIFY_VERSION` 固定版本（不传则安装最新稳定版）：

   - **macOS / Linux（`sh`）**：默认安装至 `$HOME/.local/bin/difyctl`（可通过 `DIFYCTL_INSTALL_DIR` 或 `DIFYCTL_PREFIX` 自定义目录）：

   ```bash
   # 安装最新稳定版
   curl -fsSL https://raw.githubusercontent.com/langgenius/dify/main/cli/scripts/install-cli.sh | sh

   # 固定匹配 Dify v1.20.0 服务端版本（推荐）
   curl -fsSL https://raw.githubusercontent.com/langgenius/dify/main/cli/scripts/install-cli.sh | DIFY_VERSION=1.20.0 sh
   ```

   - **Windows（PowerShell）**：默认安装至 `%LOCALAPPDATA%\difyctl\bin\difyctl.exe`（若该目录尚不在 `PATH` 中，按安装脚本结尾输出的提示将其加入用户 `PATH` 并重开终端）：

   ```powershell
   # 安装最新稳定版
   irm https://raw.githubusercontent.com/langgenius/dify/main/cli/scripts/install.ps1 | iex

   # 固定匹配 Dify v1.20.0 服务端版本（推荐）
   $env:DIFY_VERSION = "1.20.0"
   irm https://raw.githubusercontent.com/langgenius/dify/main/cli/scripts/install.ps1 | iex
   ```

   > [!TIP]
   > 若处于 CI 或共享出口 IP 环境触发 GitHub API 未认证限流（60 次/小时），在执行安装脚本前设置环境变量 `GITHUB_TOKEN`（或 `GH_TOKEN`）即可将限额提升至 5,000 次/小时。

2. **安装 `difyctl` Agent Skill（供 AI Coding Agent 发现命令树）**

   `difyctl` v2 二进制内直接打包了官方 `difyctl` Skill（对应 `langgenius/dify` 仓库的 `skills/difyctl/`）。安装或升级 `difyctl` 后，将其写入你所用 Agent 的 Skills 根目录即可（支持离线执行，重复运行会自动刷新 `difyctl/` 子目录）：

   ```bash
   # 方式一（推荐）：使用内置命令离线写入通用或目标 Agent 技能根目录
   # 跨 Agent 通用规范目录（用户级全局 ~/.agents/skills 或当前项目级 ./.agents/skills）
   difyctl install skills ~/.agents/skills
   difyctl install skills ./.agents/skills

   # 各工具专属全局技能目录示例
   difyctl install skills ~/.claude/skills          # Claude Code
   difyctl install skills ~/.codex/skills           # Codex
   difyctl install skills ~/.gemini/config/skills   # Antigravity（PowerShell 可用 "$env:USERPROFILE\.gemini\config\skills"）

   # 方式二：也可通过 Vercel skills CLI 从 GitHub 官方仓库安装（务必指定 --skill difyctl）
   npx skills add langgenius/dify --skill difyctl -g
   ```

3. **版本与运行态核验**

   确认 `difyctl` 已在系统 `PATH` 中后，执行版本核验（未登录时仅输出 `client` 字段；完成 `4.2` 节登录后再次运行，将同时返回 `server` 版本与 `edition`）：

```bash
difyctl version --json
```

实测登录后的返回结构如下：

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

### 4.2 OAuth Device Flow 授权登录与工作区确认

1. **检查当前登录状态**（优先检查，避免重复覆盖现有令牌）：

```bash
difyctl login --resume --json
```

若尚未登录（返回 `not_logged_in`），按非阻塞标准流程发起设备授权（注意：**AI Agent 场景务必同时传入 `--no-browser --no-wait`**，避免命令挂起阻塞终端）：

```bash
# 第一步：获取授权链接与设备验证码（立即退出）
difyctl login --server https://your-dify-domain.example.com --no-browser --no-wait --json

# 第二步：在浏览器访问返回的 verification_uri 并输入 user_code 完成确认

# 第三步：确认完成后恢复并保存登录会话
difyctl login --resume --json
```

> [!TIP]
> 若本地自建开发测试实例使用 `http://` 或自签证书，可在启动登录时按需附加 `--insecure` 参数（仅限本地内网开发调试环境使用）。

2. **查看与绑定工作区**：

```bash
# 列出当前账号所属工作区
difyctl get workspace --json

# 查看当前已固定的默认工作区详情
difyctl describe workspace --json

# 若账号拥有多个工作区，显式固定目标工作区
difyctl use workspace <workspace_id> --json
```

实测 `describe workspace --json` 返回：

```json
{
  "id": "<workspace_id>",
  "name": "admin's Workspace",
  "role": "owner",
  "status": "normal"
}
```

### 4.3 掌握四层动态命令发现树（`help` 体系）

由于服务端接口会随版本演进，不要死记参数名，建议养成先用四层 `help` 探路的习惯：

| 层级 | 命令写法 | 适用场景与返回内容 |
| :--- | :--- | :--- |
| **1. 顶层地图** | `difyctl help --json` | 列出 `get`、`describe`、`create`、`test`、`import`、`export` 等全部命名空间与操作总数 |
| **2. 命名空间全览** | `difyctl help get --json` | 展开 `get` 下所有只读查询指令（实测 v1.20.0 共 18 项，如 `get console_app`、`get model`、`get knowledge_base`） |
| **3. 关键词模糊检索** | `difyctl help upload file --json` | 按自然语言关键词搜索匹配程度最高的前 20 个操作（支持模糊宽泛匹配） |
| **4. 单命令契约详情** | `difyctl help get.console_app --json` | 查看唯一操作的参数 `input` Schema、`effect` 风险级别、`examples` 与自动填充的 `pins` |

### 4.4 只读巡检核心命令实战（对照控制台实景）

1. **按名称过滤查询应用，并与控制台界面交叉互验**：

```bash
difyctl get console_app --name dify-learning --json
```

实测仅精确返回上一篇创建的演示 **聊天助手 (Chatbot)**（`id` 与 `workspace_id` 已脱敏）：

```json
{
  "page": 1,
  "limit": 20,
  "total": 1,
  "has_more": false,
  "data": [
    {
      "id": "<app_id>",
      "name": "dify-learning-s1-chatbot",
      "description": "Dify Learning Stage 1 入门演示聊天助手（Chatbot），演示系统提示词、变量注入与模型调参。",
      "mode": "chat",
      "workspace_id": "<workspace_id>",
      "workspace_name": "admin's Workspace"
    }
  ]
}
```

在 Web 控制台 **「工作室」** 搜索栏输入相同关键词 `dify-learning`，即可直观核对界面展示结果与 CLI 查询结果完全一致：

![Dify 工作室按 dify-learning 过滤结果与 difyctl 查询对照](./assets/studio-filtered-by-prefix.png)

2. **高频只读探查命令速查表**（均经 Dify v1.20.0 实测支持，全部为 `effect: read` 安全命令）：

```bash
# 1. 读取单个应用的开场白、参数与运行时 input_schema
difyctl describe console_app --app-id <app_id> --json

# 2. 列出工作区已激活的模型（支持 --provider 与 --limit 过滤）
difyctl get model --limit 20 --json

# 3. 列出可用于 Workflow 知识检索节点的知识库及默认 node_data
difyctl get knowledge_base --json

# 4. 列出工作区已安装插件与模型/工具提供方映射
difyctl get plugin --json

# 5. 列出工作区技能（Workspace Skill）草稿与版本信息
difyctl get skill --json

# 6. 查看特定工作流节点的 Schema 定义与默认配置（如 llm 节点）
difyctl describe node_type --node-type llm --json
```

::: details 查看 `difyctl get knowledge_base` 与 `difyctl get config` 脱敏实测示例
`difyctl get knowledge_base --json` 返回对象中直接内置了 `node_data`（后续在 Stage 3 拼装 RAG 工作流时可直接复用 `dataset_ids` 与检索配置结构）：

```json
{
  "total": 1,
  "data": [
    {
      "id": "<dataset_id>",
      "name": "示例知识库 (product-faq)",
      "indexing_technique": "high_quality",
      "document_count": 5,
      "usable": true,
      "node_data": {
        "dataset_ids": ["<dataset_id>"],
        "retrieval_mode": "multiple",
        "multiple_retrieval_config": {
          "top_k": 4,
          "reranking_enable": false
        }
      }
    }
  ]
}
```

查看本地 CLI 配置与 HTTP 超时设置：

```bash
difyctl get config --json
```

```json
{
  "http": {
    "timeout": 30000
  },
  "path": "<difyctl_config_dir>/config.yml"
}
```
:::

### 4.5 接入 AI Coding Agent：打造安全高效的协同底座

将 `difyctl` 接入 AI Coding Agent（例如加载官方 `difyctl` Skill 或在项目根目录配置 `AGENTS.md`）时，建议确立如下三条工程协同基线：

1. **控制面与浏览器职责彻底解耦**：
   - 应用、模型、知识库与技能的探查、创建与校验统一优先走 **`difyctl --json`**（毫秒级响应、结构化数据不浪费上下文）；
   - 浏览器自动化工具（如 `chrome-devtools-mcp`）**仅用于**页面视觉核验与控制台实景截图；若需自动登录截图，由 Agent 直接从系统环境变量 `DIFY_CONSOLE_URL`、`DIFY_CONSOLE_EMAIL`、`DIFY_CONSOLE_PASSWORD` 读取，严禁把任何真实凭据写入仓库文档或脚本。
2. **基于 `effect` 字段建立操作审批护栏**：
   - `effect: read`（如 `version`、`get *`、`describe *`、`check *`、`export *`）：允许 Agent 自主执行以收集真实系统上下文；
   - `effect: write` 与 `effect: destructive`（如 `import console_app dsl`、`delete *`、`publish *`）：在非明确授权的自由探索场景中，应要求 Agent 先向开发者说明影响范围并确认后再执行。
3. **阶段职责边界留白**：
   - 本篇建立“登录认证 + 只读巡检 + 安全分工”的通用实验底座；如何用 `difyctl` 编写/校验复杂工作流 **应用编排定义 (DSL)**、单节点调试（`test node`）及跨环境发布回滚，将在 **Stage 3 第 6 篇** 与 **Stage 5 第 4 篇** 专门展开实战。

---

## 5. 常见环境与权限排错

1. **执行 `difyctl` 返回错误码 `4`（`not_logged_in`）**：
   - 原因：未曾登录、令牌过期，或在同一机器中临时指定了空的 `DIFY_CONFIG_DIR`。
   - 排查：先运行 `difyctl login --resume --json` 确认状态及报错提示中检查的配置目录；如在容器/沙箱重启后丢失凭据，请配合持久化路径使用 `--no-keyring` 重新执行 Device Flow 登录。
2. **报错 `unknown_op`（退出码 `6`）**：
   - 原因：记混了资源名（例如将 `get console_app` 误写为 `get app`，或将 `get knowledge_base` 误写为 `get dataset`）。
   - 排查：立刻运行 `difyctl help <关键词> --json` 检索目标服务端真实下发的操作 ID，以 Catalog 返回为准。
3. **明明已在 Web 控制台切换了工作区，为什么 `difyctl` 查到的还是旧工作区？**
   - `difyctl` 的工作区固定（`use workspace`）独立存储在本地配置中，与 Web 浏览器的会话状态相互隔离；需要同时通过 `difyctl use workspace <id>` 或临时设置 `DIFY_WORKSPACE_ID` 切换 CLI 目标工作区。
4. **退出码速查（用于脚本与 Agent 自动异常分类）**：
   - `0`：调用成功（若为流式任务，仍需检查返回体 `status` 是否为 `ended`）；
   - `1`：服务端拒绝（如权限不足或校验报错，详情见 `error.server.code`）；
   - `2`：本地参数或 Flag 校验失败；
   - `4`：未登录或认证失效（`401` / `403`）；
   - `6`：本地操作目录不可用或命令不存在（`unknown_op`）；
   - `7`：触发限流（Rate Limited）。

---

> 至此，**Stage 1 · 基础认知与部署** 已全部完成！下一站请进入 [Stage 2 导读](../02-prompt-and-rag/index.md)，开启提示词工程与 **检索增强生成 (RAG)** 管线深度调优之旅。
