---
title: 模型供应商配置与首个应用实战
order: 3
prev:
  text: Docker Compose 私有化部署与配置详解
  link: /01-foundations/02-docker-compose-deployment
next:
  text: difyctl CLI 与 AI Agent 协同环境准备
  link: /01-foundations/04-difyctl-and-agent-setup
---

# 模型供应商配置与首个应用实战

> [!NOTE]
> 本文全部控制台面板字段、模型类型清单、系统默认模型槽位及首个 **聊天助手 (Chatbot)** 调试结果，均已在真实 **Dify Community v1.20.0** 实例上通过控制台与 `difyctl` 双路径实测核验；文内所有网关地址、凭据密钥与应用标识均已做脱敏占位处理。

---

## 1. 应用场景与学习目标

部署好 Dify 平台后，所有推理能力、**检索增强生成 (RAG)** 向量化与文档重排都依赖底层模型配置。在 Dify 1.x 插件化体系下，模型供应商不再内置于主仓库，而是以独立插件形式运行在 `plugin_daemon` 中。

阅读并跟着完成本篇实操后，你将掌握以下关键能力：

1. **配置双路径模型供应商**：使用 **OpenAI-API-compatible** 接入自建推理网关或兼容接口，并搭配 **通义** 一次性集齐 `LLM`、`Text Embedding` 与 `Rerank` 三类激活模型；
2. **设定工作区默认模型**：理解五大系统默认模型槽位的作用范围与版本升级后的兼容性排查；
3. **交付首个聊天助手 (Chatbot)**：在不引入复杂画布的前提下，完成系统提示词、下拉选择变量、开场白与推荐问题配置，并跑通实时预览与流式响应测试；
4. **掌握控制面自动化复现**：能够通过可折叠的 `difyctl` 命令块快速核验模型清单、导入编排定义并发起非交互式对话测试。

---

## 2. 配置与构建全链路流程

```mermaid
flowchart LR
  A["1. 安装供应商插件<br/>(OpenAI-API-compatible + 通义)"] --> B["2. 配置模型与凭据<br/>(LLM / Embedding / Rerank)"]
  B --> C["3. 设定系统默认模型<br/>(推理 / 向量化 / 重排)"]
  C --> D["4. 创建聊天助手 (Chatbot)<br/>(提示词 + 变量 + 开场白)"]
  D --> E["5. 控制台预览 & difyctl 校验<br/>(观察耗时与 Token 吞吐)"]
```

---

## 3. 核心原理解析

### 3.1 模型能力的五大分工

在 Dify 控制台进入 **「集成」 → 「模型供应商」** 后，每个供应商卡片下方会标注其支持的模型能力标签。对于知识库与企业对话应用，最核心的是前三类：

| 模型能力标识 | 典型用途 | 常见代表模型（实测可见） | 缺失时的典型现象 |
| :--- | :--- | :--- | :--- |
| **`LLM`** | 对话生成、意图分类、参数提取、Agent 推理 | `qwen3.8-flash`、`qwen4-max`、`gpt-*` | 无法在工作室或编排画布中选择对话模型 |
| **`TEXT EMBEDDING`** | 知识库文档切片向量化与检索问题编码 | `text-embedding-v4`、`text-embedding-3-large` | 知识库上传文档时无法选择高质量索引模式 |
| **`RERANK`** | 混合检索或多种召回结果后的语义精排打分 | `gte-rerank-v2`、`qwen3-rerank`、`qwen3-vl-rerank` | 多路召回只能依赖简单权重排序，高精度场景召回下降 |
| **`SPEECH2TEXT` / `TTS`** | 语音转文字输入与文字转语音播报 | `paraformer-realtime-v2`、`qwen3-tts-flash` | 仅影响启用语音交互的应用 |

### 3.2 为什么入门首推「聊天助手 (Chatbot)」而非直接上画布？

与包含多节点有向无环图画布的 **对话流 (Chatflow)** 相比，**聊天助手 (Chatbot)**（底层 `mode: chat`）把“模型选型、系统提示词、用户输入变量、知识库挂接与视觉能力”集中在单页编排面板中，能够让你先把注意力聚焦在 **Prompt 清晰度、变量注入与模型参数调优** 上，再于 Stage 3 渐进过渡到多节点 **工作流 (Workflow)** 与 **对话流 (Chatflow)** 编排。

---

## 4. 分步实战操练

### 4.1 安装并查看模型供应商列表

1. 登录 Dify 控制台，在左侧主菜单点击 **「集成」**，默认进入 **「模型供应商」** 页签。
2. 若当前工作区尚未安装所需插件，可滚动至页面底部 **「安装模型供应商」** 区域点击 **Dify Marketplace**，搜索并安装 **`通义`**（可一站式跑通本仓库全部主线实战），以及按需安装 **`OpenAI-API-compatible`**、OpenAI、月之暗面等供应商接入自建推理网关。
3. 安装完成后，顶部区域会展示已就绪供应商卡片、支持的模型类别标签、当前激活凭据名称以及右上角的 **「默认模型设置」** 入口。

![Dify v1.20.0 模型供应商总览面板](./assets/model-provider-setup.png)

::: details 使用 difyctl 复现与校验已安装供应商及可用模型列表
在终端执行以下命令，无需打开浏览器即可核验当前工作区中两家示范供应商支持的模型类型、表单要求及已激活的模型列表（以下示例基于真实 Dify v1.20.0 实例实测输出精简整理）：

```bash
# 1. 查看 OpenAI-API-compatible 插件元信息与自定义模型表单契约
difyctl describe model_provider --provider langgenius/openai_api_compatible/openai_api_compatible --json

# 2. 按供应商过滤查询已激活模型（OpenAI-API-compatible 与通义）
difyctl get model --provider langgenius/openai_api_compatible/openai_api_compatible --json
difyctl get model --provider langgenius/tongyi/tongyi --limit 100 --json
```

实测 `OpenAI-API-compatible` 返回结构摘录：

```json
{
  "total": 3,
  "data": [
    {
      "provider": "langgenius/openai_api_compatible/openai_api_compatible",
      "provider_label": "OpenAI-API-compatible",
      "model": "qwen3.8-flash",
      "model_type": "llm",
      "status": "active",
      "features": ["agent-thought"]
    },
    {
      "provider": "langgenius/openai_api_compatible/openai_api_compatible",
      "provider_label": "OpenAI-API-compatible",
      "model": "text-embedding-v4",
      "model_type": "text-embedding",
      "status": "active"
    }
  ]
}
```

实测 **通义 (`langgenius/tongyi/tongyi`)** 统计返回：随插件小版本目录微调，早期 `0.2.31` 实测共 `49` 个激活模型（`36` 个 `llm`），当前新版 `0.2.32` 实测返回 `48` 个激活模型（包含 `35` 个 `llm`、`6` 个 `text-embedding`、`3` 个 `rerank` 如 `qwen3-rerank` / `qwen3-vl-rerank` / `gte-rerank-v2`、`3` 个 `speech2text` 与 `1` 个 `tts`），可一站式覆盖全站 RAG 与对话所需全部基础能力。
:::

### 4.2 接入 OpenAI-API-compatible 与通义（三类模型接入）

#### 方式 A：通过 `OpenAI-API-compatible` 接入私有或兼容网关

企业内网常见场景是通过 One API / LiteLLM / vLLM / Ollama 暴露标准 `/v1` 接口。点击 `OpenAI-API-compatible` 卡片右下角的 **「+ 添加模型」**：

1. **选择模型类型**：按需切换为 `LLM`、`Text Embedding` 或 `Rerank`；
2. **填写关键字段**（字段名已核对 Dify v1.20.0 实际 Schema）：
   - **模型名称 (`model`)**：填入网关实际路由的模型 ID（如 `qwen3.8-flash` 或 `text-embedding-v4`）；
   - **API Base URL (`endpoint_url`)**：填写网关基地址占位格式，例如 `https://your-llm-gateway.example.com/v1`（若为独立 Rerank 服务，可填 `rerank_endpoint_url`）；
   - **API Key (`api_key`)**：填写对应网关令牌占位符 `YOUR_OPENAI_COMPATIBLE_API_KEY`；
   - **模型上下文长度 (`context_size`)** & **最大 token 上限 (`max_tokens_to_sample`)**：按目标模型真实窗口填写（如 `131072` / `8192`）；添加 `text-embedding` 模型时还需额外填写 **模型每批的最大分块数**。

#### 方式 B：通过「通义」一次性打通 LLM + Embedding + Rerank

对于希望快速配齐中文向量与重排模型的场景，在 **「通义」** 卡片右上角点击 **「配置」**（或 **「管理凭据」**）：

1. 输入凭据名称（例如 `Workspace_Tongyi_Key`）与脱敏 API Key（`YOUR_DASHSCOPE_API_KEY`）；
2. 保存并通过内置连通性校验后，工作区即可直接启用通义旗下的对话模型（如 `qwen3.8-flash`、`qwen4-max`）、向量模型（`text-embedding-v4`）以及重排模型（`gte-rerank-v2`、`qwen3-rerank`）。

### 4.3 配置工作区「默认模型设置」

点击模型供应商页面右上角的 **「默认模型设置」** 按钮，为整个工作区指定兜底模型：

1. **系统推理模型**：选择 `qwen3.8-flash`（用于对话建议生成、自动化摘要等默认推理任务）；
2. **Embedding 模型**：选择 `text-embedding-v4`（作为新建知识库默认向量模型）；
3. **Rerank 模型**：选择 `gte-rerank-v2` 或 `qwen3-rerank`（作为知识库检索重排默认模型）；
4. **语音转文本 / 文本转语音模型**：如暂不使用可留空，或按需绑定。

> [!WARNING]
> **升级兼容性提示**：如果在升级 Dify 插件后打开「默认模型设置」，发现某一项模型名称旁带有 **「不兼容」** 黄色标记（例如旧版 `gte-rerank` 或 `tts-1` 在新版插件中被替换或重命名），请点击右侧清空按钮并重新选择当前激活列表中的可用模型（如 `gte-rerank-v2`）再保存，否则知识库检索或语音调用将报错。

### 4.4 创建并调试首个聊天助手 (`dify-learning-s1-chatbot`)

为了保持实操隔离且不干扰既有应用，我们以统一前缀创建演示用 **聊天助手 (Chatbot)** `dify-learning-s1-chatbot`：

1. 进入 **「工作室」 → 「+ 创建」 → 「创建空白应用」**，展开 **「新手适用」** 卡片区并选中 **「聊天助手」**，命名为 `dify-learning-s1-chatbot`，点击创建后进入 **「编排」** 面板。
2. **选定模型与参数**：点击右上角模型选择器（例如选中 `qwen3.8-flash`、`CHAT` 模式），在模型设置中将 `Temperature` 调低至 `0.3`，提升技术答疑输出稳定性。
3. **编排系统提示词与变量**：
   - 在左侧 **「提示词」** 编辑框中输入结构化角色指令，并用双花括号声明风格变量 `{{style}}`：
     ```text
     你是一名专注于 Dify 工程架构与运维部署的技术助教。
     请严格按照以下回答风格回复用户问题：{{style}}
     要求：结构清晰、重点突出，并优先给出可执行的核验建议。
     ```
   - 在下方 **「变量」** 栏添加下拉选项变量（变量名 `style`，显示名称 `回答风格`，类型为 `select`，必填），预设两个选项：`精炼分点（适合快速排查）`、`深入原理解析（含架构对比）`。
4. **开启开场白与推荐问题**：点击底部功能区开启 **「对话开场白」**（支持引用 `{{style}}`）与 **「下一步问题建议」**，并添加常用测试问题（如 `为什么修改 .env 后需要执行 docker compose up -d？`）。
5. **实时调试与预览**：在右侧 **「调试与预览」** 栏先确认「回答风格」下拉选择为 `精炼分点（适合快速排查）`，直接点击推荐问题发起提问，即可观察实时流式输出与底部记录的响应耗时及吞吐（如实测耗时 `6.88 秒`、消耗 `591 Tokens`、`74.25 tokens/s`）。

![dify-learning-s1-chatbot 聊天助手编排与调试预览界面](./assets/chatbot-orchestration-preview.png)

::: details 使用 difyctl 复现与校验聊天助手导入、详情读取及对话运行
虽然 `difyctl create console_app` 仅直接提供 `workflow` 与 `advanced_chat` 子命令，但对于轻量 **聊天助手 (Chatbot)**，我们同样可以通过 `difyctl import console_app dsl` 导入精简 YAML，并用 `describe` 和 `run` 命令完成非交互式测试：

1. 准备如下脱敏 YAML（注意 Dify v1.20.0 对应的 `version` 为 `0.7.0`；此处仅作片段展示，Stage 1 暂不单独建立 `dsl/` 目录）：

```yaml
app:
  description: Dify Learning Stage 1 入门演示聊天助手（Chatbot），演示系统提示词、变量注入与模型调参。
  mode: chat
  name: dify-learning-s1-chatbot
kind: app
version: 0.7.0
model_config:
  model:
    provider: langgenius/tongyi/tongyi
    name: qwen3.8-flash
    mode: chat
    completion_params:
      temperature: 0.3
  pre_prompt: |
    你是一名专注于 Dify 工程架构与运维部署的技术助教。
    请严格按照以下回答风格回复用户问题：{{style}}
    要求：结构清晰、重点突出，并优先给出可执行的核验建议。
  user_input_form:
    - select:
        variable: style
        label: 回答风格
        required: true
        default: 精炼分点（适合快速排查）
        options:
          - 精炼分点（适合快速排查）
          - 深入原理解析（含架构对比）
```

2. 执行导入、读取运行时 `input_schema` 并发起真实对话测试：

```bash
# 导入聊天助手 DSL（会返回生成的 <app_id> 与 status: completed）
difyctl import console_app dsl --mode yaml-content --yaml-content "$(cat dify-learning-s1-chatbot.yml)" --json

# 查看应用详情与校验后的输入参数 Schema
difyctl describe console_app --app-id <app_id> --json

# 构造 JSON 输入文件并通过 @file 方式发起非交互式对话测试（兼容 Bash 与 PowerShell 引号规则）
cat <<'EOF' > chat-input.json
{
  "app_id": "<app_id>",
  "query": "Dify 1.20.0 的聊天助手和 Chatflow 有什么区别？",
  "inputs": {
    "style": "精炼分点（适合快速排查）"
  }
}
EOF
difyctl run console_app chat --input @chat-input.json --json
```

实测返回摘要：

```json
{
  "status": "ended",
  "text": {
    "answer": "在 Dify 1.20.0（及后续版本）中，聊天助手与 Chatflow 的核心区别在于编排逻辑的灵活性与适用场景..."
  },
  "message_id": "<message_id>",
  "conversation_id": "<conversation_id>"
}
```
:::

---

## 5. 生产注意事项与常见排错

1. **`OpenAI-API-compatible` 填写 Endpoint 时误加 `/chat/completions`**：
   - 填写 `API Base URL` 时应统一填写至 `/v1` 根路径（如 `https://your-llm-gateway.example.com/v1`），不要把具体接口路径 `/chat/completions` 或 `/embeddings` 写进 Base URL，否则插件拼接路由会报 `404 Not Found`。
2. **`difyctl check console_app dsl` 校验 `mode: chat` 报错**：
   - 在 Dify v1.20.0 实测中，`difyctl check console_app dsl` 仅支持检查 `workflow` 与 `advanced-chat` 两类带节点拓扑的 DSL（对 `chat` 会提示 `Only workflow or advanced-chat DSLs can be checked`）；`chat` 应用直接使用 `difyctl import console_app dsl` 导入即可，导入后通过 `describe console_app` 查看 `input_schema` 验证变量约束。
3. **在 PowerShell 下使用 `--inputs` 或 `ConvertTo-Json` 传递多行 YAML/JSON 失败**：
   - 当 `--inputs` 包含中文或空格选项值时，不同 Shell 的引号转义极易破坏 JSON 对象格式；推荐统一采用 `--input @chat-input.json` 文件传参模式，既可避免转义坑点，也便于后续回归测试复用；
   - 在 Windows PowerShell 5.1 中用 `Get-Content -Raw` 读取 DSL 文件再管道传给 `ConvertTo-Json | difyctl ... --input '@-'` 时，因字符串携带 `PSPath` 附加属性会被序列化为对象导致 `yaml_content: must be string`（同时直接走 `--yaml-content $yaml` 遇 Python 代码内嵌双引号也会被命令行拆分），务必先用 `[string](Get-Content ... -Raw -Encoding UTF8)` 强转为纯字符串。
4. **严禁把真实模型 Key 留在导出模板或截图中**：
   - Dify 导出的应用 DSL 仅记录 `provider`、`model` 名称与运行参数，不会把模型凭据写入 YAML；但在浏览器控制台打开「管理凭据」抽屉或修改 `OpenAI-API-compatible` 表单截图时，务必确认密钥输入栏保持掩码状态或已遮罩处理。

---

> 下一篇我们将进入 [difyctl CLI 与 AI Agent 协同环境准备](./04-difyctl-and-agent-setup.md)，系统打通控制面只读巡检与 AI Agent 安全协同底座。
