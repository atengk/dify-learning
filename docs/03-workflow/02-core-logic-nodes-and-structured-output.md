---
title: 核心逻辑节点实战：LLM、问题分类、参数提取与模板转换
order: 2
prev:
  text: Workflow 与 Chatflow 选型及变量生命周期
  link: /03-workflow/01-workflow-vs-chatflow-and-variables
next:
  text: 条件分支（IF/ELSE）、变量聚合与异常分支容错
  link: /03-workflow/03-if-else-aggregator-and-error-handling
---

# 核心逻辑节点实战：LLM、问题分类、参数提取与模板转换

> [!NOTE]
> **实机验证基线**：本文全部节点拓扑、`LLM Structured Output` 与 `Parameter Extractor`（`function_call` vs `prompt`）单节点对比数据、Jinja2 `Template Transform` 渲染及 `difyctl` 三路运行追踪，均已在真实 **Dify Community v1.20.0** 实例（`qwen3.8-flash`）完成验证；配套脱敏 **应用编排定义 (DSL)** 已归档至 `dsl/03-workflow/02-logic-triage-workflow.yml`。

---

## 1. 应用场景与学习目标

在上一篇理清四类变量作用域与选型差异后，实际构建企业级 **工作流 (Workflow)** 时最常碰到的三类逻辑难题是：**怎么把自由文本意图准确分流？结构化抽取该选 `LLM Structured Output` 还是 `Parameter Extractor`？不同支路的字段最后怎么统一格式化输出？**

本篇继续以 **“星云智算 / NebulaOps”** 为例，构建一个 7 节点 **智能工单分诊与通知汇总工作流 (`dify-learning-s3-logic-triage`)**，带你掌握以下核心能力：

1. **语义路由 (`question-classifier`)**：将非结构化工单文本精准划分到 GPU 故障、商务计费或常规咨询三条互斥分支；
2. **两类结构化解析方案实测对照**：在同一编排中并行使用 **`LLM` 结构化输出 (`Structured Output`)** 与 **`Parameter Extractor`（`function_call` vs `prompt` 模式）**，并用实测 Token 与延迟数据给出选型依据；
3. **Jinja2 模板拼装 (`template-transform`)**：用条件模板整合多分支变量输出标准化 Markdown 工单回执，并厘清其依赖 `dify-sandbox` 执行的沙箱边界。

---

## 2. NebulaOps 工单分诊拓扑全景

```mermaid
flowchart TD
  S["开始 (Start)<br/>ticket_text (必填) / reporter_name"] --> QC{"工单意图分类器<br/>Question Classifier (qwen3.8-flash)"}
  QC -- "cls_gpu: GPU 算力故障" --> GPU["LLM 结构化输出<br/>JSON Schema -> structured_output<br/>(实测 187 tokens · 1.93s)"]
  QC -- "cls_billing: 计费与扩容" --> EXT["商务参数提取器<br/>Parameter Extractor (function_call)<br/>(实测 1416 tokens · 2.16s)"]
  QC -- "cls_general: 常规操作咨询" --> GEN["常规咨询答复 LLM<br/>标准文本输出 text"]
  GPU --> TPL["模板转换 (Template Transform)<br/>Jinja2 条件渲染标准化 Markdown"]
  EXT --> TPL
  GEN --> TPL
  TPL --> END["结束 (End)<br/>输出 triage_report & matched_route"]
```

![dify-learning-s3-logic-triage 七节点工单分诊工作流画布](./assets/workflow-logic-triage-canvas.png)

---

## 3. 核心原理解析（约 25% 理论基座）

### 3.1 问题分类 (`question-classifier`) vs 条件分支 (`if-else`)

| 对比维度 | 问题分类器 (`question-classifier`) | 条件分支 (`if-else`) |
| :--- | :--- | :--- |
| **判断机制** | 基于大模型语义理解动态归类（`qwen3.8-flash`） | 基于规则引擎执行确定性字符串/数值/空值断言 |
| **输出能力** | 除触发对应 `cls_*` 出口边外，还会暴露 `class_name`、`class_label` 与 `usage` | 仅决定控制流走向，不生成新业务字段 |
| **适用阶段** | 入口自然语言意图分流、工单粗分类 | 下游精确状态码、置信度阈值、字段空值校验（第 3 篇详解） |

> [!TIP]
> **v1.20.0 `ClassConfig` 的 `name` 与 `label` 分离**：在 `question-classifier` 节点 Schema 中，每个分类项支持 `id`（连线 `sourceHandle`）、`name`（直接注入分类 Prompt 供模型判定，并暴露为 `class_name`）以及可选的 `label`（面向展示层的短标签，独立暴露为 `class_label`）。生产中可把判定细节留在 `name`、把干净短标题放在 `label` 供下游摘要引用。

### 3.2 `LLM Structured Output` vs `Parameter Extractor` 实测选型对照

很多开发者不清楚为什么 Dify 同时提供 **LLM 节点的“结构化输出”** 与独立的 **“参数提取器”** 节点。我们在当前 Dify v1.20.0 实例对同一条商务/故障提取场景执行实机单节点基准测试，差异一目了然：

| 对比维度 | `LLM` 结构化输出 (`structured_output`) | `Parameter Extractor` (`function_call`) | `Parameter Extractor` (`prompt`) |
| :--- | :--- | :--- | :--- |
| **实测 Token 消耗** | **`187` tokens**（极省，无冗余脚手架） | **`1416` tokens**（prompt `1340` + completion `76`） | **`885` tokens**（prompt `835` + completion `50`） |
| **实测单节点耗时** | `1.929 s` | `2.156 s ~ 2.448 s` | `1.643 s` |
| **内置提示词开销** | **无额外注入**，仅发你定义的 `System/User` + JSON Schema | 注入 **2 轮英语 tool-calling 示例**（SF 天气 / apple pie）+ `<structure>` | 注入 **2 轮 XML `<structure>` 示例** 并要求输出纯 JSON |
| **输出变量形态** | 单个 `object`（<code v-pre>{{#节点.structured_output#}}</code>），支持深层嵌套对象与数组 | **扁平顶层变量**（每个参数独立暴露）+ 内置 `__is_success` / `__reason` | 同左（扁平顶层变量 + `__is_success` / `__reason`） |
| **模型能力前置要求** | 需模型具备 `structured-output` 特性 | 需模型支持 Tool / Function Calling | **任意对话模型均可降级使用** |

> [!TIP]
> **选型决策建议**：
> - 若选用 `qwen3.8-flash` / `qwen4-max` 等原生支持 `structured-output` 的模型且追求**最低 Token 成本与复杂嵌套 JSON**，首选 **LLM 结构化输出**；
> - 若希望下游节点直接点选扁平字段、且需要 `__is_success`（`1` / `0`）内置抽取状态标志做容错路由，使用 **参数提取器 (`Parameter Extractor`)**；当目标开源模型不支持工具调用时，将 `reasoning_mode` 切换为 `prompt` 即可无缝兼容。

### 3.3 `Template Transform`（Jinja2）的沙箱运行机制

在 Dify v1.20.0 中，`template-transform` **并非**简单的 API 进程内字符串替换：它会把绑定的 `variables` 与 Jinja2 模板文本发送到 **`dify-sandbox`**（`sandbox:8194`）隔离执行，因此：
- 单跳耗时通常在 **`0.79 s ~ 1.38 s`** 之间（实测包含容器间 HTTP 与沙箱进程调度开销），明显慢于 `Start`/`End` 的亚毫秒级执行；
- 支持标准 Jinja2 过滤器（如 `default`）、条件块（<code v-pre>{% if ... %}{% elif ... %}{% endif %}</code>）与循环渲染，但不允许引入外部第三方 Python 包或突破沙箱字符串长度限制（大 JSON 计算或外部清洗请交给第 5 篇的 `Code` 节点）。

---

## 4. 分步实战操练：构建并实跑 `dify-learning-s3-logic-triage`

### 4.1 初始化工作流与 `Question Classifier` 三路分诊

1. 在 Dify 控制台 **「工作室 → + 创建 → 创建空白应用」** 选择 **工作流（Workflow）**，命名为 `dify-learning-s3-logic-triage`（也可直接导入仓库已归档模板 `dsl/03-workflow/02-logic-triage-workflow.yml`）。
2. 配置 **`开始 (Start)`** 节点：
   - `ticket_text`（`paragraph`，必填）：原始工单文本；
   - `reporter_name`（`text-input`，非必填，默认 `王敏`）：提单人姓名。
3. 接入 **`工单意图分类器 (Question Classifier)`**（`qwen3.8-flash`，`Temperature=0.1`），输入绑定 <code v-pre>{{#1761000002001.ticket_text#}}</code>，建立三个互斥分类出口：
   - **`cls_gpu`**：`GPU 算力故障与显存/互联告警（CUDA OOM、NVLink 降速、驱动报错、GPU 节点离线等技术问题）`
   - **`cls_billing`**：`计费、套餐升级与年度续费咨询（Nebula-Lite/Pro/Enterprise 报价、GPU 扩容配额与预算评估）`
   - **`cls_general`**：`常规平台操作与控制台使用咨询（账号权限、文档指引、普通使用咨询）`
   - 在 **分类指令 (`instruction`)** 中明确边界规则：涉及显卡报错、超时或硬件故障一律归入 `cls_gpu`；涉及价格、套餐升级、卡数扩容或预算一律归入 `cls_billing`。

### 4.2 支路一配置 `LLM Structured Output`（JSON Schema）

在 `cls_gpu` 出口接入 `LLM` 节点 **`GPU 故障结构化输出 (LLM)`**（`qwen3.8-flash`，`Temperature=0.1`）：

1. 在消息区填入系统提示词（`你是星云智算（NebulaOps）GPU 故障结构化解析器。请严格从工单原文抽取紧急度、GPU 型号、核心错误码/故障关键词、是否需升级 SRE 及一句话摘要。`），用户消息绑定 <code v-pre>{{#1761000002001.ticket_text#}}</code>；
2. 展开节点面板底部的 **「输出变量」**，打开右上角 **「结构化输出」** 开关，点击 **配置** 定义 `structured_output` Schema（注意嵌套对象须显式保留 `additionalProperties: false`）：

```json
{
  "type": "object",
  "additionalProperties": false,
  "required": ["severity", "gpu_model", "error_code", "needs_escalation", "summary"],
  "properties": {
    "severity": { "type": "string", "enum": ["P0", "P1", "P2"], "description": "紧急度等级" },
    "gpu_model": { "type": "string", "description": "GPU 型号，未提及则填 unknown" },
    "error_code": { "type": "string", "description": "错误编号或核心异常标识，未提及则填 NONE" },
    "needs_escalation": { "type": "boolean", "description": "P0/严重故障时为 true" },
    "summary": { "type": "string", "description": "30 字以内技术故障摘要" }
  }
}
```

![LLM 节点结构化输出开关与 JSON Schema 变量定义面板](./assets/workflow-structured-output-schema.png)

> [!NOTE]
> **DSL 字段名细节**：在工作流 YAML 中，前端 UI 与 DSL 持久化的开关字段名为 `structured_output_enabled: true`，Dify 后端节点工厂会自动将其映射为运行期校验字段 `structured_output_switch_on: true`。

### 4.3 支路二/三配置 `Parameter Extractor` 与 `Template Transform`

1. **`cls_billing` → `商务参数提取器 (Parameter Extractor)`**：
   - 模型选择 `qwen3.8-flash`，推理模式先设为 **`function_call`**；
   - 提取指令补充单位换算规则：`从商务咨询文本中抽取目标套餐、GPU 卡数、人民币预算（元，如“12万”换算为 120000）以及计费周期。未提及的字段留空。`
   - 声明 4 个输出参数：`target_tier`（`string`，必填，枚举 `Nebula-Lite` / `Nebula-Pro` / `Nebula-Enterprise`）、`gpu_count`（`number`）、`budget_cny`（`number`）与 `billing_cycle`（`string`，枚举 `monthly` / `annual` / `unknown`）。
2. **`cls_general` → `常规咨询答复 (LLM)`**：输入 <code v-pre>{{#1761000002001.ticket_text#}}</code>，输出不超过 100 字的操作引导。
3. **汇聚 → `拼装标准化 Markdown 工单摘要 (Template Transform)`**：将三条支路（以及 `Start.reporter_name`、`Question Classifier.class_name`）统一引至模板转换节点，使用 Jinja2 条件分支按实际命中通道渲染回执并接入 **`结束 (End)`** 输出 `triage_report` 与 `matched_route`。注意绑定来自三条互斥分支的上游变量（`gpu_struct`、`ext_success`、`general_reply`）时，未被命中的支路会向 Jinja2 传递空值，因此外层必须依次做 `{% if gpu_struct %}`、`{% elif ext_success is not none %}` 与 `| default(...)` 判空兜底：

```jinja
### NebulaOps 工单分诊回执
- **提单人**：{{ reporter | default('匿名用户') }}
- **命中意图**：`{{ route_class }}`
{% if gpu_struct %}
- **处理通道**：`LLM Structured Output (JSON Schema)`
- **紧急度**：**{{ gpu_struct.severity }}** ｜ **升级 SRE**：{{ '是' if gpu_struct.needs_escalation else '否' }}
- **设备与错误码**：`{{ gpu_struct.gpu_model }}` / `{{ gpu_struct.error_code }}`
- **故障摘要**：{{ gpu_struct.summary }}
{% elif ext_success is not none %}
- **处理通道**：`Parameter Extractor ({{ '成功' if ext_success else '抽取异常' }})`
- **目标套餐**：`{{ target_tier | default('未指定') }}`
- **GPU 需求 / 预算**：{{ gpu_count | default('未明确') }} 卡 ｜ ¥{{ budget_cny | default('待评估') }}（周期：`{{ billing_cycle | default('unknown') }}`）
{% else %}
- **处理通道**：`标准文本生成`
- **答复建议**：{{ general_reply }}
{% endif %}
```

### 4.4 三路测试运行、节点追踪与 `difyctl` 推理模式对比

在控制台点击 **「测试运行」** 并切换 **「追踪」** 与 **「结果」** 标签页，可直观看到系统仅激活命中支路（如商务咨询仅点亮 `开始 → 工单意图分类器 → 商务参数提取器 → 拼装摘要 → 结束`），将 `"48 万"` 精确换算为 `480000` 并输出标准化 Markdown：

![测试运行追踪面板：商务参数提取器输入、内置提示词与结构化输出](./assets/workflow-triage-run-trace.png)

![测试运行结果面板：Jinja2 Template Transform 输出的标准化分诊回执](./assets/workflow-triage-result.png)

通过 `difyctl` 执行三路全量回归与单节点 `function_call` vs `prompt` 对照验证（实测命令与数据摘录）：

```powershell
# 1. 校验脱敏归档 YAML（valid: true, issues: []）
$yaml = [string](Get-Content -Path "dsl/03-workflow/02-logic-triage-workflow.yml" -Raw -Encoding UTF8)
@{ yaml_content = $yaml } | ConvertTo-Json | difyctl check console_app dsl --input '@-' --json

# 2. 全草稿测试三条意图分支（均返回 status: ended）
@{ app_id = "<APP_ID>"; inputs = @{ ticket_text = "生产环境 4 台 H100 节点训练中断，报 ERR-4012 且 NCCL 超时，请立刻安排处理"; reporter_name = "张涛" } } |
  ConvertTo-Json -Depth 4 | difyctl test console_app workflow --input '@-' --json

@{ app_id = "<APP_ID>"; inputs = @{ ticket_text = "我们想升配到 Nebula-Enterprise，大概需要 8 张 L40S，一年预算 48 万左右，能给个年付方案吗？"; reporter_name = "李雪" } } |
  ConvertTo-Json -Depth 4 | difyctl test console_app workflow --input '@-' --json

# 3. 单节点独立测试 Parameter Extractor（注意输入变量键名须为 <node_id>.query）
@{ app_id = "<APP_ID>"; node_id = "1761000002004"; inputs = @{ "1761000002004.query" = "我们想升配到 Nebula-Enterprise，大概需要 8 张 L40S，一年预算 48 万左右，能给个年付方案吗？" } } |
  ConvertTo-Json -Depth 4 | difyctl test node workflow --input '@-' --json
```

<details>
<summary>展开查看：三路端到端运行摘要与单节点推理模式实测对照</summary>

- **TEST 1（GPU 算力故障，`cls_gpu`）**：`总计 1242 tokens`（分类器 `1055` / `1.689s` → `LLM Structured Output` `187` / `1.929s` → `Template Transform` `1.380s`），稳定返回 `severity: P0`, `gpu_model: H100`, `error_code: ERR-4012`, `needs_escalation: true`；
- **TEST 2（计费与扩容，`cls_billing`）**：`总计 2466 tokens`（分类器 `1050` / `1.900s` → `Parameter Extractor [function_call]` `1416` / `2.156s` → `Template Transform` `0.789s`），准确提取 `target_tier: Nebula-Enterprise`, `gpu_count: 8`, `budget_cny: 480000`, `billing_cycle: annual`；
- **TEST 3（常规咨询，`cls_general`）**：`总计 1106 tokens`，准确引导控制台只读角色分配流程；
- **单节点推理模式同题对照（`1761000002004`）**：
  - `function_call`：`1416` tokens（`1340` prompt + `76` completion），耗时 `2.448 s`，`__is_success: 1`；
  - `prompt`：`885` tokens（`835` prompt + `50` completion），耗时 `1.643 s`，`__is_success: 1`，同样准确返回 `Nebula-Enterprise` / `8` / `480000` / `annual`。

```json
{
  "gpu_fault_run": {
    "status": "ended",
    "total_tokens": 1242,
    "outputs": {
      "triage_report": "### NebulaOps 工单分诊回执\n- **提单人**：张涛\n- **处理通道**：`LLM Structured Output (JSON Schema)`\n- **紧急度**：**P0** ｜ **升级 SRE**：是\n- **设备与错误码**：`H100` / `ERR-4012`"
    }
  },
  "billing_run": {
    "status": "ended",
    "total_tokens": 2466,
    "outputs": {
      "triage_report": "### NebulaOps 工单分诊回执\n- **提单人**：李雪\n- **处理通道**：`Parameter Extractor (成功)`\n- **目标套餐**：`Nebula-Enterprise`\n- **GPU 需求 / 预算**：8 卡 ｜ ¥480000（周期：`annual`）"
    }
  }
}
```

</details>

---

## 5. 实测踩坑与生产排错清单

以下 4 条现象均在 Dify v1.20.0 本篇实操期间真实触发并定位根因：

1. **多互斥支路直接连向 `Template Transform` 时，发布阶段会弹出 `Variable Aggregator` 警告**
   - **实测现象**：执行 `difyctl publish console_app` 时虽成功生成版本，但返回警告：`"3 variable references may read a skipped branch output. Use a Variable Aggregator or a default value — 拼装标准化 Markdown 工单摘要 ← ..."`。
   - **原因与解法**：虽然 Jinja2 里 `{% if gpu_struct %}` 配合 `default(...)` 能正常处理未执行支路传来的空值，但工业级编排更推荐先用 **变量聚合器 (`variable-aggregator`)** 将互斥支路输出收敛成唯一变量再交由下游消费——这正是下一篇要重点解决的问题。
2. **使用 `difyctl test node` 单测 `Parameter Extractor` 报错 `Variable key <node_id>.query not found`**
   - **实测现象**：重新导入清空草稿变量池后，若按直觉只传 `"#1761000002001.ticket_text#"`，服务端会返回 HTTP 400：`Variable key 1761000002004.query not found in user inputs.`；而且如果草稿池里残留了上次全量运行的输入，只传上游 Start 键还会静默复用旧文本！
   - **解法**：单测 `Parameter Extractor` 节点时，必须显式传入以节点自身输入槽命名的键 `"<node_id>.query"`（如 `"1761000002004.query"`）。
3. **非目标文本流入 `Parameter Extractor` 时触发 `__is_success: 0` 与零值回填**
   - **实测现象**：将常规权限咨询文本直接送入商务参数提取器单节点调试时，模型仅传回 `{"target_tier": "Nebula-Lite", "billing_cycle": "unknown"}` 而省略了 `gpu_count` 与 `budget_cny`，导致节点输出 `__is_success: 0`、`__reason: "Invalid number of parameters"`，且数值字段自动落回 `0`。
   - **解法**：生产中务必在下游配合 `if-else` 检查 `__is_success == 1` 后再采信数值字段（避免把缺失的 `0` 预算当成真实报价写入数据库）。
4. **`Template Transform` 在容器沙箱故障时会同步阻塞工作流**
   - **实测现象**：即使模板里只有简单 `if/else` 文本拼装，单跳仍需 `0.79s ~ 1.38s`，因为全量渲染交由 `dify-sandbox` 执行；一旦 Stage 1 提到的 `SANDBOX_ENABLE_NETWORK=false` 或 `SANDBOX_API_KEY` 不匹配，`Template Transform` 会与 `Code` 节点一同报错。

---

## 6. 小结与下一步

至此，我们用一条 7 节点分诊工作流打通了语义意图分流、两类结构化提取方案（含原生 `structured_output` 与 `Parameter Extractor` 双模式实测对照）及 Jinja2 模板汇总全流程。

- **可导入脱敏模板**：`dsl/03-workflow/02-logic-triage-workflow.yml`（`difyctl check` 与三路端到端运行验证通过）；
- **下一篇预告**：进入 Stage 3 第 3 篇，针对本篇末尾留下的多支路收敛告警与节点容错诉求，实战 **条件分支 (`IF/ELSE`)、变量聚合器 (`Variable Aggregator`) 与 `Retry` / `Default Value` / `Fail Branch` 异常容错机制**。
