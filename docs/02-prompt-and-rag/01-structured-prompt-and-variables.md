---
title: 结构化 Prompt 工程与上下文变量设计
order: 1
prev:
  text: Stage 2 导读
  link: /02-prompt-and-rag/
next:
  text: 知识库索引模式与文档分段清洗实战
  link: /02-prompt-and-rag/02-indexing-and-chunking
---

# 结构化 Prompt 工程与上下文变量设计

> [!NOTE]
> 本文全部编排面板字段、变量注入效果、知识库引用归属截图及 `difyctl` 对话测试结果，均已在真实 **Dify Community v1.20.0** 实例上基于 `qwen3.8-flash` + `text-embedding-v4` + `gte-rerank-v2` 实测验证；配套脱敏 **应用编排定义 (DSL)** 已归档至仓库 `dsl/02-rag/01-prompt-lab-chatbot.yml`。

---

## 1. 应用场景与学习目标

在 Stage 1 我们已经创建了首个基础 **聊天助手 (Chatbot)**，但随着企业业务落地，简单的几句“你是一个技术助手”往往会遇到以下痛点：不同客户层级期望的输出格式完全不同、模型在知识库未覆盖时容易“脑补编造”价格或参数，以及前端无法追溯某条回答究竟引用了哪份文档切片。

完成本篇实操后，你将掌握以下关键能力：

1. **四段式结构化 System Prompt 设计**：采用 `# Role` / `# Context` / `# Rules` / `# Output Format` 分层结构约束模型边界与防幻觉规则；
2. **多类型上下文变量与对话前引导**：组合文本（`string`）、下拉选择（`select`）与数值（`number`）三类变量，同时注入系统提示词与 **对话开场白**；
3. **知识库挂载与引用归属配置**：在对话应用中挂载隔离 **知识库 (Dataset)**，开启 **引用和归属（Citation）** 与 **下一步问题建议**，让每条业务结论都可溯源；
4. **实测对比与控制面复现**：对照标准场景输出与越界防幻觉拒答测试，并掌握通过 `difyctl` 导入校验与批量运行对照的自动化路径。

---

## 2. 结构化提示词与检索上下文注入链路

```mermaid
flowchart LR
  U["用户输入问题 +<br/>对话前参数变量<br/>(customer_tier / reply_format / max_points)"] --> O["Chatbot 编排运行时"]
  KB["已初始化知识库 (Dataset)<br/>dify-learning-s2-kb-product"] --> R["混合检索 + gte-rerank-v2<br/>(Top-K=4, 阈值=0.2)"]
  R --> CTX["召回文档切片上下文"]
  P["四段式 System Prompt 模板<br/>(Role / Context / Rules / Output Format)"] --> ASM["上下文组装器"]
  U --> ASM
  CTX --> ASM
  ASM --> LLM["qwen3.8-flash 推理生成<br/>(Temperature=0.2)"]
  LLM --> OUT["结构化答复 + 引用归属标签 +<br/>下一步问题建议"]
```

---

## 3. 核心原理解析

### 3.1 为什么要用四段式结构化 Prompt？

在 Dify 的 **聊天助手 (Chatbot)** 编排面板中，左侧「提示词」（底层对应 DSL 的 `pre_prompt`）会在每轮推理前作为 System Message 发送给模型。相比自然语言流水账，四段式模板把**不可变角色规则**与**动态业务参数**彻底解耦：

| 模块 | 核心作用 | 工程落地要点 |
| :--- | :--- | :--- |
| **`# Role`** | 锚定专业视角与表达基调 | 声明领域角色与受众对象，降低模型回答飘忽或过度泛化的概率 |
| **`# Context`** | 注入运行期变量与信息来源边界 | 通过 <code v-pre>{{variable}}</code> 插入用户输入变量，并显式声明“仅采信下方注入的知识库切片” |
| **`# Rules`** | 设定硬性红线与拒答兜底条件 | 明确写死防幻觉条款（未命中时必须按指定话术拒答），并约束必须保留的条件例外说明 |
| **`# Output Format`** | 锁定结构化输出形态与篇幅上限 | 结合下拉选项与数字变量动态控制输出形式（对比表 vs 摘要）及要点数量 |

### 3.2 「提示词」、「用户输入字段」与「对话开场白」的分工

初次使用 Dify v1.20.0 控制台时，很多开发者容易混淆三类“提示词/对话前引导”概念：

- **提示词（`pre_prompt`）**：对模型生效的全局指令模板，用户不可见，允许通过双花括号引用全部变量；
- **用户输入字段（`user_input_form`）**：面向用户的对话前变量表单，支持单行文本（`string`）、段落、下拉选项（`select`）与数字（`number`）；当变量标记为必填（`REQUIRED`）时，用户在发起首轮对话前必须先确认或填好这些上下文参数；
- **对话开场白（`opening_statement`）**：会话建立之初由助手主动发出的欢迎语与引导文案，**同样支持直接渲染 <code v-pre>{{customer_tier}}</code> 等变量**，让用户在提问前就能核对当前激活的上下文模式。

---

## 4. 分步实战操练

### 4.1 前置准备：初始化并核验隔离知识库

本篇实操以及后续 Stage 2 各章节使用的 `dify-learning-s2-kb-*` 隔离 **知识库 (Dataset)**（内含虚构企业“星云智算 / NebulaOps”产品规格、运维规范、FAQ 与含噪文档夹具），均由仓库独立语料工程 `examples/rag-corpus` 统一提供与初始化。

1. **先做只读核验**（若你的工作区已初始化过，可直接跳过建库步骤）：

```bash
difyctl get knowledge_base --query dify-learning-s2-kb-product --json
```

若返回中已存在 `dify-learning-s2-kb-product`，且 `document_count` 为 `1`、`usable` 为 `true`，直接进入 `4.2` 节即可。

2. **若工作区尚未建库，使用 `examples/rag-corpus` 一键幂等初始化**：
   - **获取 Dataset API 密钥**：在 Dify Web 控制台进入顶部 **「知识库」**，点击右上角（或左侧导航）**「API」/「API 访问」**，创建一个以 `dataset-` 开头的知识库 API 密钥。
   - **安装隔离依赖并配置环境变量**：进入仓库 `examples/rag-corpus` 目录，参照 `examples/rag-corpus/.env.example` 配置 `DIFY_BASE_URL`（Dify 实例基地址，不含 `/v1` 与尾部斜杠）和 `DIFY_DATASET_API_KEY`（**严禁将含真实密钥的 `.env` 提交至 Git**；默认模型配置已对齐通义 `text-embedding-v4` 与 `gte-rerank-v2`）：

```bash
cd examples/rag-corpus
uv sync
cp .env.example .env
# 编辑 .env 填入你的 DIFY_BASE_URL 与 DIFY_DATASET_API_KEY 后执行：

# （可选）仅预检建库计划，不向 Dify 发送写请求
uv run rag-corpus seed --dry-run

# 幂等创建 Stage 2 全部 4 个隔离知识库、生成含噪夹具并绑定 Metadata
uv run rag-corpus seed
```

> [!TIP]
> - `uv run rag-corpus seed` 会幂等创建 `dify-learning-s2-kb-product`、`dify-learning-s2-kb-ops`、`dify-learning-s2-kb-support` 与 `dify-learning-s2-kb-noisy` 四组隔离库（已存在同名库会自动跳过），后续第 2~5 篇将直接复用，无需重复导入。
> - 若只想先完成本篇实操而暂不运行 Python 脚本，也可在 Dify Web 控制台手动新建名为 `dify-learning-s2-kb-product` 的知识库，上传仓库内的 `examples/rag-corpus/data/raw/product-pricing-guide.md`，并选择 **高质量索引 + `text-embedding-v4`**。

3. **等待向量化完成后再次核验**（文档导入后通常需数秒完成异步 Embedding）：

```bash
difyctl get knowledge_base --query dify-learning-s2-kb-product --json
```

确认返回的 `document_count` 为 `1` 且 `usable` 为 `true`（`difyctl get knowledge_base` 脱敏返回结构见 `Stage 1` 第 4 篇）。

### 4.2 创建演示聊天助手并配置四段式提示词与变量

1. 进入 Dify 控制台 **「工作室」 → 「+ 创建」 → 「创建空白应用」**，选择 **「聊天助手」**，命名为 `dify-learning-s2-prompt-lab`，右上角模型选择 `qwen3.8-flash`（`CHAT` 模式），在 **「模型设置」** 中将 `Temperature` 调低至 `0.2`，减少报价数字推理的随机波动。
2. 在左侧 **「提示词」** 编辑器中输入以下四段式模板（直接键入 <code v-pre>{{</code> 或点击 `/` 可唤出变量插入菜单）：

```markdown
# Role（角色定位）
你是星云智算（NebulaOps）的资深售前解决方案架构师，擅长依据官方规格手册为不同规模企业客户提供严谨、可核验的选型与报价咨询。

# Context（上下文变量与知识边界）
- 目标客户场景：{{customer_tier}}
- 期望输出格式：{{reply_format}}
- 核心摘要要点上限：不超过 {{max_points}} 条
- 唯一权威信息来源：下方注入的 NebulaOps 产品规格与报价知识库检索片段。

# Rules（行为约束与防幻觉红线）
1. 严格忠实于知识库检索片段中的版本号、并发上限（QPS）、SLA 与人民币报价，严禁自行推算或编造任何不存在的版本或价格。
2. 若用户询问的版本、模块或指标在知识库上下文中未出现，必须明确答复“现有官方产品手册暂未覆盖该规格，无法提供准确报价”。
3. 涉及可叠加扩展包（如弹性边缘网关包）时，必须显式提示“不享受年度包年叠加折扣”等例外限制条件。

# Output Format（输出规范）
请严格按照 {{reply_format}} 输出回答：先给出针对 {{customer_tier}} 的直接选型结论，再分条列出关键参数与费用对比（控制在 {{max_points}} 条以内），最后附一条可执行的下一步评估建议。
```

3. 在下方 **「变量」** 栏点击 **「+ 添加」**，依次创建三个必填变量以覆盖常见输入类型：
   - **`customer_tier`**（文本 `string`，标签 `客户业务场景`，最大长度 `80`，默认值 `成长型企业客户（约 80 人研发团队）`）；
   - **`reply_format`**（下拉选项 `select`，标签 `回复输出格式`，选项 `Markdown 结构化对比清单` / `精简高管决策摘要`）；
   - **`max_points`**（数字 `number`，标签 `核心要点条数上限`，默认值 `4`）。

4. 在 **「知识库」** 栏点击 **「+ 添加」** 选中 `dify-learning-s2-kb-product`，并点击 **「召回设置」** 将模式调整为 **多路召回 + Rerank 模型**（选用 `langgenius/tongyi/tongyi` 下的 `gte-rerank-v2`，`Top K = 4`、`Score 阈值 = 0.2`）。

![dify-learning-s2-prompt-lab 编排面板、变量表单与开场白插值界面](./assets/prompt-orchestration-panel.png)

### 4.3 配置开场白、推荐问题与「引用和归属」

1. 点击右侧底部工具栏的 **「管理 →」** 打开 **「功能」** 抽屉：
   - 开启 **「对话开场白」**，点击 **「编写开场白」** 填入含变量插值的迎宾模板并添加两条预设开场问题；
   - 开启 **「下一步问题建议」**（使用系统默认模型在每轮回复后自动推荐追问）；
   - **关键一步**：开启 **「引用和归属」**（界面说明：“显示源文档和生成内容的归属部分”），使聊天界面在回复下方展示来源文档名与可点击核验的切片正文。

![功能抽屉中开启对话开场白、下一步问题建议与引用和归属](./assets/prompt-features-drawer.png)

### 4.4 实测对比：正常知识库引用 vs 越界防幻觉拒答

#### 实测一：标准知识库问答与引用归属验证

在右侧 **「调试与预览」** 保持默认变量值，直接点击开场白预设问题：
> `请对比 Nebula-Pro 与 Nebula-Enterprise-Max 的并发上限、SLA 和年付折后总价，并说明弹性边缘网关包能否叠加年付折扣？`

实测结果显示：模型严格遵循四段式约束，先针对 `80 人成长型研发团队` 推荐了 `Nebula-Pro`，随后分 4 条列出精确的 QPS（`2,000` vs `10,000`）、SLA（`99.9%` vs `99.95%`）、年付总价（`¥ 122,400` vs `¥ 489,600`）与弹性网关包**不能叠加年付折扣**的限制，并在消息底部清晰展示 **`引用: product-pricing-guide.md`**（单轮实测耗时 `4.70 秒`、消耗 `1,639 Tokens`、输出速率 `81.05 tokens/s`）。

![调试与预览界面展示结构化答复与底部引用归属标签](./assets/prompt-citation-response.png)

#### 实测二：切换变量与越界防幻觉边界对比

为了验证 `# Rules` 约束条款与多类型变量切换的稳定性，我们通过 `difyctl` 将变量切换为 `12人初创AI工具团队` + `精简高管决策摘要` + `max_points=2`，并故意询问手册中**根本不存在**的产品版本，观察两次实测对比：

| 实验场景 | 输入变量状态 | 提问内容 | 实测输出结果摘要 | 关键验证点 |
| :--- | :--- | :--- | :--- | :--- |
| **场景 A（命中规格表）** | `成长型企业客户` / `Markdown 结构化对比清单` / `4` | 对比 `Nebula-Pro` 与 `Enterprise-Max` 及网关包折扣 | 结构化输出 4 项对比表、精准列出 `¥ 122,400` 与不享受叠加折扣限制，附 `product-pricing-guide.md` 引用 | 变量插值、条目上限与 Citation 全部命中 |
| **场景 B（越界防幻觉）** | `12人初创AI工具团队` / `精简高管决策摘要` / `2` | `Nebula-Quantum 量子加速版的年付报价是多少？` | 精确输出：`现有官方产品手册暂未覆盖该规格，无法提供准确报价。` | `# Rules` 拦截未覆盖型号幻觉，零编造报价 |

::: details 使用 difyctl 导入、校验并复现上述两组对比对话
本篇脱敏编排定义已归档至仓库 `dsl/02-rag/01-prompt-lab-chatbot.yml`。导入时只需将 `dataset_configs` 中的占位 UUID 替换为你的工作区知识库 ID（或在导入后直接在控制台重新挂载）：

```bash
# 1. 导入 Chatbot 编排定义并获取生成的 <app_id>
difyctl import console_app dsl --mode yaml-content --yaml-content "$(cat dsl/02-rag/01-prompt-lab-chatbot.yml)" --json

# 2. 查看运行时 input_schema，确认 text-input / select / number 约束已生效
difyctl describe console_app --app-id <app_id> --json

# 3. 构造防幻觉测试输入文件并发起非交互式对话
cat <<'EOF' > chat-guardrail.json
{
  "app_id": "<app_id>",
  "query": "Nebula-Quantum 量子加速版的年付报价是多少？",
  "inputs": {
    "customer_tier": "12人初创AI工具团队",
    "reply_format": "精简高管决策摘要",
    "max_points": 2
  }
}
EOF
difyctl run console_app chat --input @chat-guardrail.json --json
```

实测返回摘要：

```json
{
  "status": "ended",
  "text": {
    "answer": "现有官方产品手册暂未覆盖该规格，无法提供准确报价。"
  },
  "message_id": "<message_id>",
  "conversation_id": "<conversation_id>"
}
```
:::

---

## 5. 生产注意事项与常见排错

1. **开启了「引用和归属」但聊天界面底部始终没有显示引用标签**：
   - 排查一：检查「功能」抽屉中的「引用和归属」开关是否已显式打开（新建空白 **聊天助手 (Chatbot)** 默认是关闭状态）；
   - 排查二：检查是否只在系统提示词写了知识库名字而未在 **「知识库」** 栏真实挂载 **知识库 (Dataset)**，或者 `Score 阈值` 设置过高（如用 `gte-rerank-v2` 时沿用了 `0.5` 以上的高阈值导致无任何片段过线注入）。
2. **变量名拼写与表单变量不一致导致提示词原样输出 <code v-pre>{{var}}</code>**：
   - Dify 仅会替换已在「变量」列表登记的变量；若在提示词里手写了 <code v-pre>{{customer_level}}</code> 而变量表里叫 `customer_tier`，模型会直接把字面量 <code v-pre>{{customer_level}}</code> 当成文本读入。推荐在编辑器输入 <code v-pre>{{</code> 后从自动联想菜单点选变量。
3. **跨环境导入 Chatbot DSL 挂载知识库失败或需手动重绑**：
   - 每个 Dify 工作区的 `dataset_id` 都是独立生成的 UUID；导出的 **应用编排定义 (DSL)** 中应剥离生产环境真实 `dataset_id` 并以零值或语义占位符归档，团队成员导入后先在控制台重新选中目标环境对应的知识库保存即可。
4. **Chatbot 无法满足多知识库条件路由或复杂结构化提取时何时升级？**
   - **聊天助手 (Chatbot)** 本质上是单轮提示词模板与全库自动检索的轻量形态，无法写条件分支或二次重写用户 Query；如需要按意图动态选择不同知识库或串联前置问题改写节点，请直接结合本阶段第 5 篇的最小 **对话流 (Chatflow)** 演示过渡至 Stage 3。

---

> 下一篇我们将进入 [知识库索引模式与文档分段清洗实战](./02-indexing-and-chunking.md)，通过真实多格式语料实测高质量 vs 经济索引、通用 vs 父子分段及文档预处理清洗边界。
