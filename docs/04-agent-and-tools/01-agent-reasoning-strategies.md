---
title: Agent 推理策略深度拆解（Function Calling vs ReAct）
description: 基于 Dify v1.20.0 实测拆解经典 agent-chat 强制能力覆盖、langgenius/agent 策略插件（FunctionCalling vs ReAct）轨迹差异、max_iteration 护栏机制与 Agents (BETA) 架构边界。
order: 1
prev:
  text: Stage 4 导读
  link: /04-agent-and-tools/
next:
  text: 内置工具与自定义 OpenAPI（Swagger）工具实战
  link: /04-agent-and-tools/02-custom-openapi-tools
---

# Agent 推理策略深度拆解（Function Calling vs ReAct）

在构建能够自主检索实时状态、执行跨系统计算的工具型 AI 应用时，**推理策略（Agent Strategy）**决定了模型究竟如何思考、何时调用工具，以及在多步循环中如何收敛结果。很多开发者在 Dify 中刚从经典 `agent-chat` 切换到 Workflow 编排时，常会疑惑两个问题：
1. 明明在经典 `agent-chat` 的 DSL 里写了 `strategy: react`，为什么控制台运行日志里却始终没有显式 `thought` 思考过程，且工具经常被一轮并行发出？
2. 同一个支持原生工具调用的模型（如通义 `qwen3.8-flash`），在 Workflow `Agent` 节点中强行切换到 `FunctionCalling` 与 `ReAct` 两条轨迹时，真实 Token 消耗、迭代轮次与可观测性到底相差多少？

本文将以 **星云智算（NebulaOps）SRE 值班助手机器人** 为统一实战场景——**获取当前实时时间、完成跨时区换算，并用 Python 代码解释器精确核算系统 SLA 可用率（严禁模型口算）**——在本地 **Dify v1.20.0** 实验室环境上完成经典模式与双分支工作流全链路实测与 DSL 拆解。

---

## 1. Dify v1.20.0 Agent 三大形态与策略决策流

在深入细节前，请先分清 Dify v1.20.0 中并存的三套智能体技术路径（定义与命名对齐仓库根目录 `CONTEXT.md` 与 [ADR-0004](../adr/0004-stage4-agent-dual-track-and-native-mcp.md)）：

| 对比维度 | 经典 `agent-chat` 模式 | Workflow `Agent` 节点（`version: "1"`） | 新一代 `Agents (BETA)` |
| :--- | :--- | :--- | :--- |
| **DSL `app.mode`** | `agent-chat` | `workflow` / `advanced-chat` | `agent`（`AppMode.AGENT`） |
| **控制台定位** | 传统单体对话 Agent（界面标注 **旧版 AGENT**） | 工作流画布内嵌策略节点（`type: agent`） | 新一代原生沙箱智能体运行时 |
| **策略锁定机制** | 模型支持 `tool-call` / `multi-tool-call` 时，**强制覆盖**为 `Function Calling` | 由插件 `langgenius/agent` 提供策略列表，可显式锁定 `function_calling` 或 `ReAct` | 由独立 `agent_backend` 引擎托管执行循环 |
| **底层调度架构** | 单体内置 `fc_agent_runner` / `cot_agent_runner` | 策略插件反向调用（Backwards Invocation）宿主 LLM 与工具 | 独立容器组：`agent_backend` + `local_sandbox` + `agent_ssrf_proxy` |
| **适用场景定位** | 轻量单一工具问答、快速原型核验 | **生产推荐**：多节点混合编排、固定流程兜底、显式观测 `thought` | 长程自主环境操作（Stage 5 容器沙箱专题再展开） |

> [!IMPORTANT] 为什么 Stage 4 采用「经典 `agent-chat` + Workflow `Agent` 节点」双轨实战？
> 在 Dify `docker-compose.yaml` 架构下，`Agents (BETA)` 并非仅靠 API 容器即可运行，它强依赖隔离网络 `local_sandbox_proxy_network`、控制通道 `shellctl`（5004 端口）、`DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` 及专用 Squid 代理容器 `agent_ssrf_proxy`。因此 Stage 4 仅将 `Agents (BETA)` 列作架构边界认知，全部可复现实战与工程集成均构建于双轨主线之上。

下面这张流程图概括了当一次请求进入 `agent-chat` 或 Workflow `Agent` 节点时，Dify 引擎如何决定最终推理路径：

```mermaid
flowchart TD
    Req["用户或工作流输入 Query"] --> Route{"运行形态判断"}

    Route -->|"经典 agent-chat"| CapCheck{"模型声明 tool-call 或<br/>multi-tool-call?"}
    CapCheck -->|"是 (如 qwen3.8-flash)"| ForceFC["强制覆盖为 FunctionCallingRunner<br/>(忽略 YAML strategy: react)"]
    CapCheck -->|"否 (纯文本推理模型)"| ReActClassic["降级运行 CotAgentRunner (ReAct)"]

    Route -->|"Workflow Agent 节点"| StrategySel{"节点策略显式选择<br/>(langgenius/agent)"}
    StrategySel -->|"agent_strategy_name: function_calling"| WfFC["原生 Tool Calling 协议<br/>支持同轮并行多工具调用"]
    StrategySel -->|"agent_strategy_name: ReAct"| WfReAct["显式 Thought/Action/Observation 循环<br/>逐轮产出现场思维链"]

    ForceFC --> LoopGuard["迭代次数守卫<br/>达到 max_iteration 后触发无工具收尾轮"]
    ReActClassic --> LoopGuard
    WfFC --> LoopGuard
    WfReAct --> LoopGuard
```

---

## 2. 核心原理解析：为什么 `agent-chat` 会「强制覆盖」策略？

### 2.1 `AgentChatAppRunner` 源码级覆盖机制

拆解本地 Dify v1.20.0 源码中的 `api/core/app/apps/agent_chat/app_runner.py`（约第 199~200 行）可以清楚看到原因：Dify 在初始化经典智能体执行器时，并不会盲从应用配置里的 `agent_mode.strategy` 字段，而是优先检查底层模型声明的 `ModelFeature` 能力标签。只要目标 LLM 在模型供应商声明了 `MULTI_TOOL_CALL` 或 `TOOL_CALL` 特性（`qwen3.8-flash` 与 `qwen4-max` 均支持原生并发工具调用），运行时就会直接选取 `AgentEntity.Strategy.FUNCTION_CALLING` 分支，使用 `fc_agent_runner.py` 替代基于文本正则解析的 `cot_agent_runner.py`。

这也直接解释了控制台里的两个常见现象：
1. 导入即便声明了 `strategy: react` 的旧版 `agent-chat` YAML，在前端点开 **「Agent 设置」** 时，**Agent Mode** 下拉框仍会自动变为不可切换的静态展示 **Function Calling**；
2. 模型直接通过结构化 JSON Schema 输出 `tool_calls` 数组，`AgentThought.thought` 字段因此经常为空字符串，甚至能在同一轮迭代内一次发出多条工具调用。

### 2.2 `max_iteration` 迭代上限不是硬截断，而是「N+1 收尾护栏」

在生产环境中控制无限工具死循环的关键参数，在经典模式下叫 `max_iteration`（默认 `10`，源码实体定义见 `api/core/agent/entities.py`），在 Workflow `Agent` 节点中叫 `maximum_iterations`（面板滑块范围 `1~500`）。

很多人误以为设置 `max_iteration: 5` 意味着「第 5 轮一到就立刻中断报错」。查看 `fc_agent_runner.py` 与 `cot_agent_runner.py` 的真实循环逻辑可知：

```python
# fc_agent_runner.py / cot_agent_runner.py 中的统一守卫逻辑（摘要）
max_iteration_steps = min(app_config.agent.max_iteration, 99) + 1
while function_call_state and iteration_step <= max_iteration_steps:
    if iteration_step == max_iteration_steps:
        # 达到最大迭代后的最后一步，清空所有可用工具，逼迫模型汇总已知结果作答
        prompt_messages_tools = []
```

换句话说，假设你设置 `max_iteration = 5`：
- **第 1 ~ 5 轮**：模型可以正常检索与调用外部工具，`iteration_step` 从 `1` 递增到 `5`；
- **第 6 轮（`N + 1` 收尾轮）**：引擎**主动剥离全部工具定义**再向模型发起最后一次请求，给予模型一次「基于已观测结果输出自然语言终答」的机会；
- 只有当模型在被剥夺工具后仍违规产出工具调用请求时，Dify 才会抛出 `AgentMaxIterationError`。

> [!TIP] 策略选择经验法则
> - 若任务追求**低轮次、结构化参数零解析错误且允许并行发请求**，使用默认原生支持 `Tool Calling` 的模式即可；
> - 若你的业务涉及**审计可解释性、逐步骤原因追溯（`Thought` 日志必须落库）**，或需要强制模型「做一步、看一眼 Observation 再决定下一步」，则应使用 **Workflow `Agent` 节点并锁定 `ReAct` 策略**。

---

## 3. 实战准备：核验模型基线与安装官方策略插件

本篇及 Stage 4 后续全部实测统一采用通义（`langgenius/tongyi/tongyi`）的 **`qwen3.8-flash`** 作为默认对话与工具调用主线模型。在编排 Workflow `Agent` 节点前，必须确认工作区已安装官方智能体策略插件 `langgenius/agent`（实测版本 `0.0.52`）。

通过 `difyctl` 检查并按需安装插件：

```powershell
# 1. 查看当前工作区已安装插件列表，确认是否存在 langgenius/agent
difyctl get plugin --json

# 2. 若未安装官方策略插件，直接通过唯一标识符拉取安装（已安装可跳过）
difyctl install plugin --identifiers "langgenius/agent:0.0.52@3642f03f1c6316f3f9129fe483213bb80345923962ec3e53a6ba311fdd8d9b6f"
```

> [!NOTE] 内置工具前提
> 两个实战模板仅依赖 Dify 内置工具提供方 `time`（`current_time`、`timezone_conversion`）与 `code`（`simple_code`），确保你的本地实验环境 `sandbox` 服务正常运行即可直接执行 Python 核算。

---

## 4. 实战一：经典 `agent-chat` 能力覆盖与 4 轮实测追踪

仓库已在 `dsl/04-agent/01-agent-chat-classic.yml` 中预置并脱敏经典应用模板。该文件刻意在 `model_config.agent_mode` 中保留了 `strategy: react` 与 `max_iteration: 5`，用来实地验证引擎的自动覆盖行为。

### 4.1 关键 DSL 片段拆解

```yaml
# dsl/04-agent/01-agent-chat-classic.yml 核心配置片段
app:
  mode: agent-chat
  name: dify-learning-s4-agent-classic
model_config:
  agent_mode:
    enabled: true
    max_iteration: 5
    strategy: react   # 若模型支持原生 Tool Calling，运行时将被强制覆盖为 function-calling
    tools:
    - provider_name: time
      tool_name: current_time
    - provider_name: time
      tool_name: timezone_conversion
    - provider_name: code
      tool_name: simple_code
  model:
    completion_params:
      temperature: 0.2
    mode: chat
    name: qwen3.8-flash
    provider: langgenius/tongyi/tongyi
```

### 4.2 通过 CLI 导入并观察控制台锁定表现

注意 Dify 的 `/apps/imports:check` 与覆盖导入接口均仅支持 `workflow` 和 `advanced-chat` 模式；因此 `agent-chat` 应用直接通过导入接口创建独立实例即可：

```powershell
# 导入经典 agent-chat 模板（记录返回的 app.id 作为 <CLASSIC_APP_ID>）
$classicYaml = Get-Content -Raw -Encoding UTF8 dsl/04-agent/01-agent-chat-classic.yml
difyctl import console_app dsl --mode yaml-content --yaml-content $classicYaml --json
```

导入完成后在浏览器打开该应用的 **「编排」** 页面并点击右上角 **「Agent 设置」**，可以看到即便顶部出现了橙色的 **`旧版 AGENT`** 警示标签、YAML 里也明确写了 `strategy: react`，面板上的 **Agent Mode** 依然锁定显示为 **`Function Calling`**（同时最大迭代次数为 `5`）：

![经典 agent-chat 在 Agent 设置面板中被模型能力强制锁定为 Function Calling，最大迭代次数设为 5](./assets/agent-chat-classic-settings.png)

### 4.3 执行多工具 SLA 核算请求与逐轮消耗剖析

现在通过 `difyctl run console_app chat` 发送模板内置的典型 SRE 值班问题：

```powershell
difyctl run console_app chat `
  --app-id "<CLASSIC_APP_ID>" `
  --query "请查询当前 Asia/Shanghai 时间并换算成 UTC 与 America/New_York，再调用代码解释器计算本月停机 43 分钟（按 30 天共 43200 分钟计）对应的实际可用率 SLA（保留 4 位小数）。" `
  --json
```

在本地 Dify v1.20.0 实验环境实测中，该请求完整运行 **4 轮迭代**（`elapsed_time: 19.85 秒`，累计消耗 **`4,257` Tokens**）并返回准确结论：**可用率 SLA 为 `99.9005%`（停机占比 `0.0995%`）**。拆解日志表中的 `agent_thoughts` 轨迹可以清楚发现 `Function Calling` 的真实调度特征：

| 迭代轮次 | 本轮 Tokens | 调用工具与单步耗时 | 推理特征观察 |
| :--- | :--- | :--- | :--- |
| Iteration 1 | `723` | `current_time`（`0.011s`） | 获取当前基准时间 `2026-12-10 22:21:03` |
| Iteration 2 | `904` | `timezone_conversion`（`0.040s`） | **`thought` 字段为空**，同轮并行触发多时区换算（如 `2026-12-10 09:21:03`） |
| Iteration 3 | `1,077` | `simple_code`（`1.525s`） | 在沙箱内执行 Python 浮点运算得到 `99.9005%` |
| Iteration 4 | `1,553` | 无工具调用 | 汇总所有实测结果输出最终 Markdown 报告 |

---

## 5. 实战二：Workflow `Agent` 节点双分支并行对照（FunctionCalling vs ReAct）

为了彻底排除「不同模型」或「不同提示词」带来的干扰，我们在 `dsl/04-agent/01-agent-node-strategy.yml` 中设计了一个**并行对照工作流**：从同一个 `开始` 节点（输入变量 `task_query`）同时分发给两个 `type: agent, version: "1"` 节点——完全相同的 `qwen3.8-flash` 模型、相同的 `temperature: 0.2`、相同的 `instruction` 指令和 3 个内置工具，仅把 `agent_strategy_name` 分别锁定为 **`function_calling`** 与 **`ReAct`**。

### 5.1 模板核验、导入、草稿测试与版本发布

Workflow 类型模板全面支持先静态体检（`check console_app dsl`），再导入和全链条 CLI 测试：

```powershell
# 1. 静态语法与节点拓扑体检（预期返回 valid: true, issues: []）
$wfYaml = Get-Content -Raw -Encoding UTF8 dsl/04-agent/01-agent-node-strategy.yml
difyctl check console_app dsl --yaml-content $wfYaml --json

# 2. 导入工作流模板（记录返回的 app.id 作为 <WF_APP_ID>）
difyctl import console_app dsl --mode yaml-content --yaml-content $wfYaml --json

# 3. 直接使用默认运维评估任务触发草稿全链路试跑
difyctl test console_app workflow --app-id "<WF_APP_ID>" --json

# 4. 校验并发布快照版本
difyctl check console_app release --app-id "<WF_APP_ID>" --json
difyctl publish console_app --app-id "<WF_APP_ID>" --marked-name "v1.0-s4-01-strategy"
```

在 Dify 1.x 中，`Agent` 节点字段采用了强类型参数封装，留意 YAML 中两个容易踩坑的细节：
1. 策略命名大小写：`function_calling` 为全小写下划线格式，`ReAct` 则为驼峰混写（`agent_strategy_name: ReAct`）；
2. 上游变量注入采用 `type: mixed` 混合引用 <code v-pre>{{#1762000001001.task_query#}}</code>，工具静态配置参数放在 `settings` 下，交由大模型动态决策的入参则设为 `auto: 1`：

```yaml
# dsl/04-agent/01-agent-node-strategy.yml 中 ReAct 节点核心片段
- data:
    type: agent
    version: '1'
    title: ReAct 智能体
    agent_strategy_provider_name: langgenius/agent/agent
    agent_strategy_name: ReAct
    agent_strategy_label: ReAct
    plugin_unique_identifier: langgenius/agent:0.0.52@3642f03f1c6316f3f9129fe483213bb80345923962ec3e53a6ba311fdd8d9b6f
    agent_parameters:
      maximum_iterations:
        type: constant
        value: 5
      model:
        type: constant
        value:
          completion_params:
            temperature: 0.2
          mode: chat
          model: qwen3.8-flash
          model_type: llm
          provider: langgenius/tongyi/tongyi
      query:
        type: mixed
        value: '{{#1762000001001.task_query#}}'
```

打开工作流编排画布选中 `ReAct 智能体` 节点，右侧配置面板清晰呈现了受策略插件托管的 **`AGENT 策略`**（可手动切换 `FunctionCalling` 或 `ReAct`）、`模型` 与 `工具列表`：

![Workflow 画布并行运行 FunctionCalling 智能体与 ReAct 智能体双节点，右侧面板展示策略锁定与工具列表](./assets/agent-node-strategy-canvas.png)

### 5.2 同源并行追踪对照与实测指标

向该工作流输入统一评测任务：*「请查询当前时间（注意工具返回时区并换算成 Asia/Shanghai 与 UTC 时间），再用代码解释器计算：若节点每小时处理 1280 次推理请求，连续 24 小时共处理多少次请求？其中失败 192 次时成功率是多少（按百分比保留 3 位小数，例如 99.375%）？」*

一次完整并行运行的耗时、Token 与思维链实测数据（累计 `8,688` Tokens）如下表所示：

| 对比指标 | `FunctionCalling 智能体` 分支 | `ReAct 智能体` 分支 |
| :--- | :--- | :--- |
| **策略标识** | `function_calling` | `ReAct` |
| **节点实际轮数** | `5` 轮（`696 -> 803 -> 908 -> 1,048 -> 1,402`） | `4` 轮（`667 -> 869 -> 1,059 -> 1,236`） |
| **累计 Token 消耗** | **`4,857` Tokens**（`0.0049477` 元） | **`3,831` Tokens**（`0.0040433` 元） |
| **节点总耗时** | **`138.016s`**（`2 m 18.016 s`） | **`118.619s`**（`1 m 58.619 s`） |
| **单轮工具并行度** | 支持单轮多工具调度（注：另一次同模板测试中模型在 Round 1 直接并行调用 `current_time;simple_code`，仅用 3 轮 / `2,971` Tokens / `59.97s` 收敛） | 严格遵守 **单轮单 Action** 顺序执行（`current_time` -> `timezone_conversion` -> `simple_code` -> 终答） |
| **`Thought` 显式可读性** | 全程 `thought: ""`，仅记录结构化调用与返回 | 每轮均包含中文自然语言 `thought` 与明确归因逻辑 |
| **最终计算答案** | `30720` 次请求，`99.375%` 成功率 | `30,720` 次请求，`99.375%` 成功率 |

在运行历史的 **「追踪」** 标签页中，可以直观对比同一份输入在两条路径上的耗时与 Token 差异，右侧可见系统在 `tool` 与 `text` 中的完整输出：

![Workflow 测试运行追踪视图呈现两条分支的 Token 与耗时对比及最终输出](./assets/agent-node-strategy-trace.png)

进一步点开 **`ReAct 智能体 -> AGENT 策略 -> 详情`**，能够逐轮审阅 Dify 收集的 `AGENT_LOG` 结构化追踪日志——每一轮 `ROUND` 的 JSON 数据里都完整保留了 `thought`、`action_name`、`action_input` 与 `observation`，这正是 `ReAct` 在金融审批、运维审计等强合规链路中不可替代的价值：

![ReAct 智能体追踪详情：每轮严格包含显式 thought 思考链、单一 action_name 与 observation 返回值](./assets/agent-react-thought-trace.png)

---

## 6. 生产注意事项与常见排错

### 6.1 插件反向调用下 `current_time` 始终返回 UTC 的时区陷阱

实测中最隐蔽也最容易导致业务出错的一个现象发生在 `ReAct 智能体` 的 `ROUND 1` 日志里（见上图 `observation` 字段）：即便我们在节点的 `settings.timezone` 静态配置了 `Asia/Shanghai`、在 `format` 中写了 `%Y-%m-%d %H:%M:%S %Z`，但**通过 `langgenius/agent` 策略插件反向调用内置 `current_time` 工具时，工具仍返回 UTC 时间字符串 `2026-12-10 14:29:48`**（且 Python Naive DateTime 下 `%Z` 不会额外附带 `UTC` 字母后缀）。

- **源码原因**：查看 `api/core/tools/builtin_tool/providers/time/tools/current_time.py` 可知该工具参数默认值为 `tz = "UTC"`；策略插件反向调用内置工具时，节点静态 `settings` 并未完全透传覆盖，因此工具继续按默认 `UTC` 产出时间戳。
- **工程避坑规范**：在涉及插件内嵌 `current_time` 的智能体指令（`instruction`）中，**严禁假设返回时间已经过本地时区格式化**；必须明确约束模型「将 `current_time` 返回值认定为 `UTC`，涉及东八区展示必须再调用 `timezone_conversion` 从 `UTC` 转换至 `Asia/Shanghai`」。

### 6.2 `check` / 覆盖导入接口不支持经典 `agent-chat` 模式

使用自动化流水线批量校验仓库 DSL 时，`difyctl check console_app dsl` 与携带 `--app-id` 的覆盖导入接口对 `mode: agent-chat` 会直接返回 HTTP `400`（`Only workflow or advanced-chat DSLs can be checked`）。若要持续维护历史 `agent-chat` 应用，建议只通过增量创建新实例（不传 `--app-id`）并在验证通过后迁移流量，或者直接按 Stage 4 推荐范式重塑为 Workflow / Chatflow 内的 `Agent` 节点。

### 6.3 并行多 Agent 压测时的网关并发与 `SSLEOFError` 防护

本篇对比工作流同时让两条独立的 Agent 循环分支并发执行（共约 8~9 次 LLM 往返调用），若在同一时间既用浏览器控制台点击「测试运行」、又通过 `difyctl` 命令行高并发压测，容易触发上游模型提供商网关连接复用断开（如 `SSLEOFError`）或速率限制。生产环境中，建议：
1. 无强烈对照需求时优先将多个工具收敛进**单 `Agent` 节点**或串行交接，必要并行场景控制好上游并发配额；
2. 对核心 `Agent` 节点按第 3 阶段规范开启节点级异常分支与重试退避策略，避免偶发网络抖动中断整条工作流。
