---
title: Workflow 与 Chatflow 选型及变量生命周期
order: 1
prev:
  text: Stage 3 导读
  link: /03-workflow/
next:
  text: 核心逻辑节点实战：LLM、问题分类、参数提取与模板转换
  link: /03-workflow/02-core-logic-nodes-and-structured-output
---

# Workflow 与 Chatflow 选型及变量生命周期

> [!NOTE]
> **实机验证基线**：本文全部节点配置、多轮变量演化轨迹、`secret` 导出脱敏行为、`difyctl` 命令行测试结果与实景截图，均基于真实 **Dify Community v1.20.0** 本地实验环境及 `langgenius/tongyi/tongyi`（`qwen3.8-flash`）完成验证；配套脱敏 **应用编排定义 (DSL)** 已归档至 `dsl/03-workflow/01-chatflow-variables-lifecycle.yml`。

---

## 1. 应用场景与学习目标

进入 Stage 3 画布编排后，开发者面对的第一个架构问题往往是：**何时使用无状态的 工作流 (Workflow)，何时升级为有状态的 对话流 (Chatflow)？** 紧接着则是变量作用域混乱——把跨轮次共享的**会话变量**误塞进每次请求重置的 `Start` 输入，或者把敏感接口密钥硬编码在提示词里随 DSL 明文外泄。

延续 Stage 2 虚构企业 **“星云智算 / NebulaOps”** 的运维支持场景，本篇通过构建一个 4 节点 **多轮工单诊断与 SLA 核验对话流 (`dify-learning-s3-var-lifecycle`)**，带你打通以下核心能力：

1. **理清应用编排选型边界**：对比无状态 **工作流 (Workflow)** 与有状态 **对话流 (Chatflow)** 的生命周期差异，明确 Dify v1.20.0 中 `human-input` 与 `trigger-*` 节点的定位边界；
2. **贯通四类核心变量作用域**：在同一条编排链路中串联 `sys.*` 系统变量、`Start` 请求输入、**环境变量**（含 `secret` 加密隔离）与**会话变量**；
3. **区分 变量赋值 (`assigner`) 与 变量聚合器 (`variable-aggregator`)**：用 `assigner` v2 实现计数累加（`+=`）、数组追加（`append`）与常量设置（`set`），避免与分支汇聚节点混淆；
4. **验证控制面安全导出与多轮实跑**：用 `difyctl` 实测 `secret` 导出自动剥离、多轮 `conversation_id` 接续与常见运行坑点排查。

---

## 2. 四类变量作用域流转全景

```mermaid
flowchart LR
  subgraph ReqScope["单次请求作用域 (每轮重置)"]
    SYS["sys.* 系统变量<br/>sys.query / dialogue_count / conversation_id"]
    START["Start 自定义输入<br/>customer_tier / cluster_id"]
  end

  subgraph AppScope["应用级只读作用域 (全图共享)"]
    ENV["环境变量 (env.*)<br/>ops_sla_policy (string)<br/>max_diag_turns (number)<br/>ops_webhook_secret (secret)"]
  end

  subgraph ConvScope["跨轮会话作用域 (Chatflow 专属持久化)"]
    CONV["会话变量 (conversation.*)<br/>turn_counter / symptom_notes / triage_stage"]
  end

  START --> ASG["变量赋值 (assigner v2)<br/>turn_counter += 1<br/>symptom_notes append sys.query<br/>triage_stage set triaged"]
  SYS --> ASG
  ASG -->|WRITE 持久化写回| CONV
  CONV -->|READ 跨轮读取| LLM["LLM 诊断节点 (qwen3.8-flash)<br/>+ Memory 5 轮窗口"]
  ENV --> LLM
  START --> LLM
  LLM -->|局部变量 text| ANS["直接回复 (Answer)<br/>输出诊断 + 变量作用域快照"]
  CONV --> ANS
```

---

## 3. 核心原理解析（约 25% 理论基座）

### 3.1 工作流 (Workflow) vs 对话流 (Chatflow) 选型矩阵

| 对比维度 | 工作流 (Workflow, `mode: workflow`) | 对话流 (Chatflow, `mode: advanced-chat`) |
| :--- | :--- | :--- |
| **状态持久化模型** | **无状态单次批处理**：每次运行独立生成 `workflow_run_id`，无会话概念 | **有状态多轮对话**：维护 `conversation_id`、对话历史 Memory 与**会话变量** |
| **典型起始与结束节点** | `start`（或 1.20.0 `trigger-*`）→ `end`（结构化变量输出） | `start`（强制暴露 <code v-pre>{{#sys.query#}}</code>）→ `answer`（支持多处流式直接回复） |
| **适用变量作用域** | `Start` 输入、有限 `sys.*`、**环境变量**、节点局部变量 | 完整支持 `sys.dialogue_count` / `conversation_id` 与可读写的**会话变量** |
| **典型业务场景** | 表单审批、长文档结构化抽取、定时批量巡检、Webhook 自动化回调 | 多轮槽位收集、带上下文指代消解的客服路由、多阶段诊断助手 |

> [!NOTE]
> **Dify v1.20.0 邻近节点边界说明**：在官方 v1.20.0 节点目录中，还包含面向人机协同暂停审批的 `human-input` (v2) 以及事件驱动的 `trigger-webhook` / `trigger-schedule` / `trigger-plugin` 触发器。由于这两类节点在编排运行时依赖人工恢复表单或外部异步事件触发（`difyctl` 亦明确限制其无法通过常规草稿命令单步调试与恢复），Stage 3 主线聚焦标准 `Start` 驱动的编排模式，触发器与人工介入留待 Stage 5 与专题进阶展开。

### 3.2 四类变量作用域与生命周期对比

对照 Dify v1.20.0 核心源码（`system_variables.py` 与 `environment_variables.py`），不同变量在内存初始化、跨轮生命周期与安全脱敏策略上存在本质差异：

| 变量类别 | 引用前缀 | 可变性 | 跨轮生命周期 | 导出 DSL 与安全行为 |
| :--- | :--- | :--- | :--- | :--- |
| **系统变量** | <code v-pre>{{#sys.*#}}</code> | 只读 | 随对话引擎自动维护（`dialogue_count` 递增、`query` 每轮更新） | 无需声明即可在画布直接引用 |
| **Start 输入变量** | <code v-pre>{{#节点ID.字段#}}</code> | 只读 | **单次请求有效**；多轮 API 调用时每轮均须传入必填字段 | 随节点 `variables` 持久化结构定义 |
| **环境变量** | <code v-pre>{{#env.*#}}</code> | 只读 | 应用级全局常量；加载时由租户密钥解密 `secret` | `secret` 类型在界面掩码展示，默认导出 DSL **自动置空 (`''`)** |
| **会话变量** | <code v-pre>{{#conversation.*#}}</code> | **可读写** | **跨轮持久化**于当前 `conversation_id`（初始值随应用发布态生效） | 仅在 Chatflow 存在，通过 **变量赋值 (`assigner`)** 更新 |

### 3.3 变量赋值 (`assigner`) vs 变量聚合器 (`variable-aggregator`)

初学者极易混淆名称相近的两个变量节点，在 Dify v1.20.0 Schema 中二者职责完全正交：

- **变量赋值 (`assigner` v2)**：用于**修改状态变量**（**会话变量**或 Stage 3 第 4 篇的 `loop_variables`），按目标变量类型提供 `11` 种原子操作符，支持静态常量（`input_type: constant`）或上游变量（`input_type: variable`）写入：

| 目标变量类型 | 支持操作 (`operation`) | 典型工程用途 |
| :--- | :--- | :--- |
| **通用类型（`string` / `object` / `boolean` 等）** | `set`（常量设置）、`over-write`（变量覆盖）、`clear`（清空复位） | 切换工单所处阶段 `triage_stage`、重置上下文摘要 |
| **数值类型（`number` / `integer` / `float`）** | `set`、`over-write`、`clear`、`+=`、`-=`、`*=`、`/=` | 统计交互轮次 `turn_counter`、累计重试次数或配额扣减 |
| **数组类型（`array[*]`）** | `over-write`、`clear`、`append`（追加单个元素）、`extend`（拼接数组）、`remove-first`、`remove-last` | 跨轮收集症状数组 `symptom_notes`、维护定长滑动记录 |

- **变量聚合器 (`variable-aggregator` v1)**：只负责**汇聚互斥控制流分支**（例如多路 `IF/ELSE` 或 `Question Classifier` 后将多条支路收敛为单一引用变量），本身不持久化跨轮状态，将在 Stage 3 第 3 篇深入实操。

### 3.4 高频系统变量 (`sys.*`) 速查（核对 v1.20.0 源码）

除对话流常用的 <code v-pre>{{#sys.query#}}</code> 外，Dify `system_variables.py` 还向运行期图引擎注入了以下只读系统字段（其中 `document_id`、`batch`、`dataset_id` 等仅在 Knowledge Pipeline 知识管线上下文注入）：

| 系统变量引用 | 适用应用类型 | 典型运行时语义 |
| :--- | :--- | :--- |
| <code v-pre>{{#sys.query#}}</code> | Chatflow | 当前这一轮用户的原始提问文本 |
| <code v-pre>{{#sys.files#}}</code> | Workflow / Chatflow | 随本轮运行附件上传的文件对象列表（`attachments`） |
| <code v-pre>{{#sys.conversation_id#}}</code> | Chatflow | 当前多轮会话唯一标识，多轮接续传参的核心键 |
| <code v-pre>{{#sys.dialogue_count#}}</code> | Chatflow | 引擎内置当前会话累计问答轮次计数（从 `1` 起递增） |
| <code v-pre>{{#sys.user_id#}}</code> / <code v-pre>{{#sys.invoke_from#}}</code> | Workflow / Chatflow | 调用方用户标识与调用来源（Web / Service API / Debug） |
| <code v-pre>{{#sys.workflow_run_id#}}</code> / <code v-pre>{{#sys.timestamp#}}</code> | Workflow / Chatflow | 本次单次执行追踪 ID 与触发时间戳，适合日志审计与外部幂等键 |

---

## 4. 分步实战操练：构建 `dify-learning-s3-var-lifecycle`

### 4.1 创建对话流并配置环境变量与会话变量

1. 在 Dify 控制台 **「工作室 → + 创建 → 创建空白应用」** 选择 **聊天流（Chatflow）**，命名为 `dify-learning-s3-var-lifecycle`（或者直接导入仓库归档模板 `dsl/03-workflow/01-chatflow-variables-lifecycle.yml` 对照观察）。
2. 点击画布右上角 **「环境变量 (`ENV`)」** 抽屉，依次添加三项全局只读变量：
   - `ops_sla_policy`（`String`）：`Enterprise P0<=15m | Pro P0<=30m | Standard P1<=4h`
   - `max_diag_turns`（`Number`）：`3`
   - `ops_webhook_secret`（`Secret`）：填入测试占位密钥（界面将立即以 `********************` 掩码显示，后续用于验证默认导出自动剔除机制）

![环境变量面板与 Secret 掩码隔离展示](./assets/chatflow-env-variables.png)

3. 点击画布右上角 **「会话变量」** 抽屉，观察 Dify 官方内置的 **`WRITE 变量赋值 / READ LLM`** 数据流示意图，并创建三项跨轮持久化状态：
   - `turn_counter`（`Number`，初始值 `0`）：记录当前会话累计诊断轮次；
   - `symptom_notes`（`Array[String]`，初始值 `[]`）：跨轮收集用户描述过的全部故障现象；
   - `triage_stage`（`String`，初始值 `collecting`）：标记当前工单诊断阶段。

![会话变量面板与写入读取约束图解](./assets/chatflow-conversation-variables.png)

### 4.2 编排四节点画布与 `assigner` 状态变更

按 **`开始 (start)` → `更新会话状态与症状清单 (assigner)` → `结合会话状态生成诊断建议 (llm)` → `输出诊断与变量作用域快照 (answer)`** 顺序连接画布：

1. **配置 `开始` 节点输入字段**：新增下拉变量 `customer_tier`（`Standard` / `Pro` / `Enterprise`，设为 **必填**，默认 `Pro`）与可选文本 `cluster_id`（默认 `nebula-cn-east-01`）。
2. **配置 `assigner`（变量赋值 v2）节点**：添加三条状态变更规则：
   - `turn_counter`（`Number`）→ 操作选 **`+=`** → 常量填入 `1`；
   - `symptom_notes`（`Array[String]`）→ 操作选 **追加 (`append`)** → 变量选择器绑定 <code v-pre>{{#sys.query#}}</code>；
   - `triage_stage`（`String`）→ 操作选 **设置 (`set`)** → 常量输入 `triaged`。

![Chatflow 画布与 assigner v2 变量赋值配置面板](./assets/chatflow-assigner-config.png)

3. **配置 `LLM` 节点（`qwen3.8-flash`）**：
   - 开启 **记忆 (`Memory`)**，窗口大小设为 `5`；
   - 在 `System Prompt` 中同时注入四类变量，并在 `query_prompt_template` 尾部附加格式护栏（原因见第 5 节实测踩坑）：

```markdown
你是星云智算（NebulaOps）多轮工单诊断助手。
请结合以下运行期变量上下文，针对用户最新提问给出清晰、可执行的两到三条排查建议（总字数不超过 160 字）：
- 客户套餐（Start 输入）：{{#1761000001001.customer_tier#}}（集群：{{#1761000001001.cluster_id#}}）
- 官方 SLA 基准（环境变量）：{{#env.ops_sla_policy#}}
- 连续排查轮次进度：第 {{#conversation.turn_counter#}} 轮（环境变量允许上限为 {{#env.max_diag_turns#}} 轮，未达上限时请正常延续排查；系统计数 sys.dialogue_count={{#sys.dialogue_count#}}）
- 跨轮累计症状清单（会话变量数组）：{{#conversation.symptom_notes#}}
输出约束：仅输出精简排查建议正文，严禁自行生成或复写“变量作用域实时快照”区块（该区块由下游直接回复节点自动附加）。
```

4. **配置 `直接回复 (Answer)` 节点**：先输出 <code v-pre>{{#1761000001003.text#}}</code>，随后附带四类作用域实时快照，便于逐轮观测状态跃迁：

```markdown
{{#1761000001003.text#}}

---
**变量作用域实时快照**（`triage_stage={{#conversation.triage_stage#}}`）
- `sys.*` 系统变量：轮次 `{{#sys.dialogue_count#}}` ｜ 会话 ID `{{#sys.conversation_id#}}`
- `start.*` 请求输入：套餐 `{{#1761000001001.customer_tier#}}` ｜ 集群 `{{#1761000001001.cluster_id#}}`
- `env.*` 环境变量：`{{#env.ops_sla_policy#}}`（最大轮次 `{{#env.max_diag_turns#}}`）
- `conversation.*` 会话变量：`turn_counter={{#conversation.turn_counter#}}` ｜ 累计症状 `{{#conversation.symptom_notes#}}`
```

### 4.3 控制台多轮预览实测变量演化

点击右上角 **「预览」**，保持 `customer_tier=Pro`、`cluster_id=nebula-cn-east-01` 连续发送两轮追问：
- **第 1 轮提问**：`GPU 节点刚报 CUDA out of memory 错误，显存打满怎么办？`
- **第 2 轮提问**：`另外刚才那台机器的 NVLink 带宽也跌了一半，下一步如何核查？`

实测结果清晰可见：右侧回复中 `sys.dialogue_count` 与 `conversation.turn_counter` 同步从 `1` 递增为 `2`，`conversation.symptom_notes` 自动追加保留了两轮完整提问文本，`triage_stage` 由初始 `collecting` 切换为 `triaged`，左侧画布全部 4 个节点亮起绿色执行对勾：

![预览面板两轮连续对话下的跨轮变量演化实景](./assets/chatflow-multi-turn-preview.png)

### 4.4 使用 `difyctl` 验证 `secret` 导出脱敏与多轮接续

在 PowerShell 终端依托 `difyctl` 验证 DSL 导出安全机制、多轮会话接续与单节点耗时追踪（以下命令及耗时均来自本地实验环境实测）：

```powershell
# 1. 导出当前应用草稿（默认 include_secret=false），检查 secret 类型变量是否已自动置空
difyctl export console_app dsl --app-id "<APP_ID>" --json
# 实测 exported YAML 中 ops_webhook_secret 变为: value: ''（已彻底剥离明文）

# 2. 校验归档脱敏 DSL 零报错（valid: true, issues: []）
$yaml = [string](Get-Content -Path "dsl/03-workflow/01-chatflow-variables-lifecycle.yml" -Raw -Encoding UTF8)
@{ yaml_content = $yaml } | ConvertTo-Json | difyctl check console_app dsl --input '@-' --json

# 3. 发起第 1 轮对话并捕获 conversation_id
$t1 = @{ app_id = "<APP_ID>"; query = "GPU 节点刚报 CUDA out of memory 错误，显存打满怎么办？"; inputs = @{ customer_tier = "Enterprise"; cluster_id = "nebula-cn-east-01" } } |
  ConvertTo-Json -Depth 4 | difyctl run console_app advanced_chat --input '@-' --json
$convId = ($t1 | ConvertFrom-Json).conversation_id

# 4. 携带相同 conversation_id 发起第 2 轮追问（注意必填 Start 参数仍需随请求传入）
$t2 = @{ app_id = "<APP_ID>"; conversation_id = $convId; query = "另外刚才那台机器的 NVLink 带宽也跌了一半，下一步如何核查？"; inputs = @{ customer_tier = "Enterprise"; cluster_id = "nebula-cn-east-01" } } |
  ConvertTo-Json -Depth 4 | difyctl run console_app advanced_chat --input '@-' --json

# 5. 查看第 2 轮各节点实测耗时（assigner 仅 7.82 ms，qwen3.8-flash 1.751 s / 693 tokens）
$runId = ($t2 | ConvertFrom-Json).run_id
difyctl get run node --app-id "<APP_ID>" --run-id $runId --json
```

<details>
<summary>展开查看：第 2 轮实测返回的脱敏变量快照与逐跳节点耗时摘要</summary>

```json
{
  "turn_2_reply": {
    "status": "ended",
    "conversation_id": "<CONVERSATION_ID>",
    "run_id": "<RUN_ID>",
    "total_tokens": 693,
    "snapshot_excerpt": [
      "triage_stage=triaged",
      "sys.dialogue_count=2",
      "env.ops_sla_policy=Enterprise P0<=15m | Pro P0<=30m | Standard P1<=4h",
      "conversation.turn_counter=2",
      "conversation.symptom_notes=[GPU 节点刚报 CUDA out of memory..., 另外刚才那台机器的 NVLink 带宽也跌了一半...]"
    ]
  },
  "node_trace": [
    { "node_id": "1761000001001", "node_type": "start", "status": "succeeded", "elapsed_time": 0.000268 },
    { "node_id": "1761000001002", "node_type": "assigner", "status": "succeeded", "elapsed_time": 0.00782 },
    { "node_id": "1761000001003", "node_type": "llm", "status": "succeeded", "elapsed_time": 1.751178 },
    { "node_id": "1761000001004", "node_type": "answer", "status": "succeeded", "elapsed_time": 0.001081 }
  ]
}
```

> **安全提示**：`difyctl export console_app dsl` 默认参数 `include_secret` 为 `false`，适合 Git 仓库归档与 CI/CD 迁移；仅当在可信备份流水线中明确需要迁移明文凭据时才会显式传入 `--include-secret`，且严禁将含明文凭据的导出产物提交进代码仓库。

</details>

---

## 5. 实测踩坑与生产排错清单

以下 4 条高频坑点均在本次 Dify v1.20.0 实操过程真实触发并完成定位修复：

1. **多轮 API 调用遗漏 `Start` 必填字段直接报错 `is required in input form`**
   - **实测现象**：当通过 `difyctl run console_app advanced_chat` 携带既有 `conversation_id` 发起第 2 轮请求但传入空 `inputs: {}` 时，运行立刻失败并返回 `"customer_tier is required in input form"`（`total_tokens: 0`）。
   - **根因**：`Start` 节点变量属于**单次请求作用域**，控制台 Web 预览界面会在前端自动缓存在第 1 轮填写过的表单字段并每轮随包重传，而服务端 OpenAPI / Service API 不会从会话中补全 `Start` 必填入参；真正由服务端跨轮自动持久化的是 **会话变量 (`conversation_variables`)**。
2. **`assigner` v2 中 `over-write` 与 `set` 在画布 UI 的语义差异**
   - **实测现象**：在 YAML 中为字符串变量填写 `operation: over-write` 与 `input_type: constant` 时，后端校验与运行虽能通过，但控制台画布配置面板会在该条目上标出红色感叹号提示未选择来源变量。
   - **解法**：赋值**固定常量**时统一使用 `operation: set`（画布对应“设置”文本框），仅当把**另一个上游变量的值**赋给会话变量时才使用 `operation: over-write`（画布对应“覆盖”变量选择器）。
3. **Chatflow 的对话开场白（`opening_statement`）不会渲染 <code v-pre>{{#env.*#}}</code>**
   - **实测现象**：在开场白中写入 <code v-pre>{{#env.ops_sla_policy#}}</code> 后，预览首屏会原样把未解析的花括号占位符吐给终端用户。
   - **根因与解法**：开场白在图运行时启动前渲染，尚未初始化工作流变量池；开场白应保持静态引导文案（或仅引用 `Start` 表单变量），环境变量应在画布内 `LLM` / `Answer` 等运行节点中读取。
4. **开启 `Memory` 后 `LLM` 模仿下游 `Answer` 附加的快照区块**
   - **实测现象**：由于第 1 轮回复中由 `Answer` 节点拼装了“变量作用域实时快照”，第 2 轮开启 5 轮 Memory 的 `qwen3.8-flash` 会在生成正文末尾顺手“脑补”一段过期快照，造成回复末尾出现两份快照。
   - **解法**：在 `LLM` 节点的 `query_prompt_template` 尾部显式追加负向格式约束，禁止模型复写下游模板块，实测第 2 轮即可彻底恢复纯净正文。

---

## 6. 小结与下一步

至此，我们依托单个多轮对话流彻底理顺了 **Workflow vs Chatflow** 的架构分工，并实证掌握了 `sys.*`、`Start`、`env.*`（含 `secret` 自动剔除）与 `conversation.*` + `assigner` 四大变量体系的生命周期与边界陷阱。

- **可导入脱敏模板**：`dsl/03-workflow/01-chatflow-variables-lifecycle.yml`（默认已脱敏并经 `difyctl check` 与两轮实跑通过）；
- **下一篇预告**：进入 Stage 3 第 2 篇，深入 **核心逻辑节点实战**：结合 `Question Classifier`、`LLM` 结构化输出、`Parameter Extractor` 与 `Template Transform`（Jinja2）构建 NebulaOps 智能工单分诊工作流。
