---
title: 循环（Loop）、迭代（Iteration）与列表并发控制
order: 4
prev:
  text: 条件分支（IF/ELSE）、变量聚合与异常分支容错
  link: /03-workflow/03-if-else-aggregator-and-error-handling
next:
  text: Code 代码节点与 HTTP Request 外部接口联动
  link: /03-workflow/05-code-and-http-request
---

# 循环（Loop）、迭代（Iteration）与列表并发控制

<div class="flex flex-wrap items-center gap-2 my-4">
  <VpBadge type="tip" text="工作流批处理" />
  <VpBadge type="info" text="Dify v1.20.0 实测" />
  <VpBadge type="success" text="已发布" />
</div>

> **实机验证基线**：本文所有 `List Operator` 过滤裁剪、`Iteration` 串并行耗时对比与 3 种 **节点错误策略**、`Loop` 循环变量赋值（`assigner`）与三路径退出机制，以及 `difyctl` 全图校验运行结果，均已在真实 **Dify Community v1.20.0** 本地实验环境及通义 `qwen3.8-flash` 完成实测；完整脱敏 **应用编排定义 (DSL)** 已归档至 `dsl/03-workflow/04-loop-and-iteration-workflow.yml`。

---

## 一、应用场景与学习目标

生产级 **工作流 (Workflow)** 经常需要同时处理两类重复执行需求：一是**对一组已知清单并行提炼**（如批量告警摘要、多文件初筛），二是**围绕同一目标反复重试直到达标或触达上限**（如多轮巡检收敛、生成-自检修正循环）。若直接对未清洗的大列表开启高并发 `Iteration`，或设计缺少硬性退出阈值的 `Loop`，极易引发模型限流、Sandbox 超时雪崩或死循环。

本文围绕 **NebulaOps 批量告警分级与巡检收敛流（`dify-learning-s3-loop-iteration`）** 完成全链路搭建与实测，达成 4 个核心目标：
1. 掌握在进入循环前通过 `List Operator`（列表操作）零代码完成过滤、排序与 Top-N 截断，从源头控制并发上限；
2. 掌握 `Iteration` 容器的并发度调优（`is_parallel` / `parallel_nums`）、`flatten_output` 展平语义与 3 种错误响应策略差异；
3. 掌握 `Loop` 容器内联合 **变量赋值（`assigner`）**、声明式 `break_conditions`、`IF/ELSE` + `loop-end` 动态提前退出及 `loop_count` 上限兜底；
4. 掌握容器节点无法脱离全图单节点试跑的底层约束，用 `difyctl` 完成全图草稿校验、流式追踪与导出复核。

### 端到端双容器编排架构

```mermaid
flowchart LR
    S["开始<br/>raw_alerts / simulate_fail / target_score"] --> P["解析告警列表 (Code)<br/>array[string]"]
    P --> LF["筛选与 Top-N 截断 (List Operator)<br/>过滤 |active| · 优先级升序 · Top 3"]
    LF --> IT["告警并发批处理 (Iteration · 3 路并发)"]

    subgraph IT_SUB ["Iteration 子图（每项独立隔离）"]
        IS["迭代开始"] --> IP["字段拆解与故障注入 (Code)"]
        IP --> LLM["单条告警速判 (qwen3.8-flash)"]
    end

    IT --> CB["汇总批处理健康分 (Code)<br/>valid_count · initial_score"]
    CB --> LP["多轮巡检与上限熔断 (Loop · loop_count ≤ 4)"]

    subgraph LP_SUB ["Loop 子图（共享 loop_variables）"]
        LS["循环开始"] --> PR["单轮恢复探针计算 (Code)"]
        PR --> AS["变量赋值 (assigner v2)<br/>attempt += 1 · health_score · audit_trail"]
        AS --> GT{"是否达到 target_score"}
        GT -- "true" --> LE["退出循环 (Loop End)"]
    end

    LP --> E["结束<br/>输出批处理与巡检轨迹"]
```

---

## 二、核心原理解析：List Operator、Iteration 与 Loop 选型

### 2.1 前置列表操作（List Operator）定位与类型边界

在执行 `Iteration` 前插入 `List Operator` 节点，可在不编写额外脚本的前提下完成四项动作：`过滤条件（filter_by）`、`排序（order_by）`、`取前 N 项（limit）` 以及 `取第 N 项（extract_by）`，并同时向外暴露 `result`、`first_record` 和 `last_record` 三个只读输出变量。

::: warning 类型兼容边界（Dify v1.20.0 源码实测）
查看 Dify 前端变量过滤器实现可见，`List Operator` 当前**仅支持 `array[string]`、`array[number]`、`array[boolean]` 与 `array[file]`** 四类数组，且只有 `array[file]` 支持按子属性 `key`（如文件名、大小、类型）筛选。若上游产出的是任意结构的 `array[object]` JSON 对象数组，**需先通过一个轻量 `Code` 节点规整为定界字符串（如 `"P1|active|orders-db|..."`）后再接入 `List Operator`**。
:::

### 2.2 Iteration（迭代）vs Loop（循环）本质差异

| 对比维度 | Iteration（迭代容器） | Loop（循环容器） |
| :--- | :--- | :--- |
| **驱动机制** | 围绕输入列表长度自动按项遍历（`ForEach`） | 围绕状态变量与终止条件按轮次反复推进（`While / Until`） |
| **输入强约束** | 必填 `iterator_selector`（列表）与 `output_selector`（单轮输出） | 无强制输入列表；支持挂载可变的 `loop_variables`（作用域变量） |
| **跨轮状态共享** | 各子轮次相互独立；子图通过 <code v-pre>{{#节点ID.item#}}</code> 取当前项 | 通过容器级 `loop_variables` + 内部 **变量赋值（`assigner`）** 跨轮累加或覆盖 |
| **执行顺序与并发** | 支持开启 `并行模式`（`parallel_nums`，最大可设 `10`），各轮异步并发 | 严格**串行执行**下一轮（依赖上一轮写回的循环状态） |
| **提前结束方式** | 不支持中途打断；全量或异常隔离收口后产出数组 `output` | 支持 `loop-end` 节点动态跳出、声明式 `break_conditions` 及 `loop_count` 上限保护 |
| **节点错误策略** | 原生提供 `terminated` / `continue-on-error` / `remove-abnormal-output` | Dify v1.20.0 节点面板未开放独立错误响应开关（靠内部分支与上限防护） |

### 2.3 Iteration 错误响应策略与扁平化输出

当批处理中的第 *k* 条数据偶发超时或参数解析失败时，`Iteration` 的三种 **节点错误策略** 决定了上游局部失败如何映射为下游数组：
1. **`错误时终止`（`terminated`）**：任一子轮异常立即中断容器并令工作流以失败结束；注意在并发模式下，同时发出的其余兄弟轮次若已完成调用，仍会产生 Token 计费。
2. **`忽略错误并继续`（`continue-on-error`）**：保留完整数组槽位，将失败子轮位置置为 `null`，最适合需要保持「输入列表与输出列表索引 1:1 严格对齐」的场景。
3. **`移除错误输出`（`remove-abnormal-output`）**：直接剔除失败子轮的结果，只返回有效元素，适合仅关注成功摘要、不依赖原数组下标映射的聚合统计。

此外，当子图 `output_selector` 本身返回**嵌套列表**（例如每次迭代返回 `[item, item * 2]`）时：开启 `扁平化输出（flatten_output: true）` 会将结果展平为 `[1, 2, 2, 4, 3, 6]`；关闭则维持嵌套矩阵 `[[1, 2], [2, 4], [3, 6]]`。当每次输出本身是标量（如 `string`）时，两开关输出完全一致。

---

## 三、分步实战：构建批处理与收敛工作流

完整画布包含 11 个顶层及容器内部节点，画布全览如下：

![NebulaOps 批量告警分级与巡检收敛工作流全览图](./assets/workflow-loop-iteration-canvas.png)

### 步骤 1：配置 Start 输入、List Operator 预处理与单节点检验

1. 在 Dify 控制台创建空白 **工作流（Workflow）**，命名为 `dify-learning-s3-loop-iteration`（也可直接导入 `dsl/03-workflow/04-loop-and-iteration-workflow.yml`）。
2. 在 `开始` 节点定义 3 个可控运行变量：
   - `raw_alerts`（`paragraph`，必填）：预置 5 行合成 NebulaOps 告警，包含 1 条 `|ignored|` 噪声与多条 `P1`/`P2` 活跃告警；
   - `simulate_fail`（`select`，选项 `no` / `yes`）：设为 `yes` 时在 `orders-db` 子轮抛出受控异常，用于精确观测 3 种错误策略；
   - `target_score`（`number`，默认 `70`）：设为 `70` 验证提前退出，设为 `999` 验证 `break_conditions` 与 `loop_count` 上限拦截。
3. 新增 `解析告警列表`（`Code`）按行切分非空文本为 `items: array[string]`，接入 `筛选与 Top-N 截断`（`list-operator`）：

```yaml
type: list-operator
variable: [parse_alerts_node, items]
var_type: array[string]
item_var_type: string
filter_by:
  enabled: true
  conditions:
    - key: ''
      comparison_operator: contains
      value: '|active|'
order_by:
  enabled: true
  key: ''
  value: asc
limit:
  enabled: true
  size: 3
```

4. 在本地终端使用 `difyctl test node workflow` 单独检验 `list_filter_node`（耗时 **`0.029 s`**），确认仅保留 `|active|`、按 `P1 < P2` 升序排列且正确导出 `first_record` 与 `last_record`：

```powershell
# 测试非容器普通节点（PowerShell 示例）
@'
{
  "app_id": "<你的应用_ID>",
  "node_id": "list_filter_node",
  "inputs": {
    "#parse_alerts_node.items#": ["P2|active|edge|slow", "P3|ignored|disk|ok", "P1|active|db|down"]
  }
}
'@ | Set-Content -Encoding UTF8 tn-list.json
difyctl test node workflow --input "@tn-list.json" --json
# outputs: {"first_record": "P1|active|db|down", "last_record": "P2|active|edge|slow", "result": ["P1|active|db|down", "P2|active|edge|slow"]}
```

### 步骤 2：配置 Iteration 并发批处理与错误策略实测对照

在画布中添加 **迭代（Iteration）** 节点 `告警并发批处理 (Iteration)`，并完成右侧配置面板设置：
- **输入（`iterator_selector`）**：选择 `筛选与 Top-N 截断 / result`（`Array[String]`）；
- **输出变量（`output_selector`）**：选择子图末节点 `单条告警速判 (LLM) / text`（`Array[String]`）；
- **并行模式与最大并行度**：开启 `并行模式`，设置 `parallel_nums: 3`；
- **错误响应方法**：主线保留 **`忽略错误并继续（continue-on-error）`**，并开启 `扁平化输出`。

![Iteration 并发度、错误响应方法与扁平化输出配置面板](./assets/workflow-iteration-config.png)

子图内部依次串联 `迭代开始 -> 字段拆解与故障注入 (Code) -> 单条告警速判 (LLM, qwen3.8-flash)`：
- `iter_precheck` 读取 <code v-pre>["iteration_node", "item"]</code> 与 <code v-pre>["start_node", "simulate_fail"]</code>，若开启故障注入且服务名含 `orders-db`，主动抛出 `RuntimeError("Simulated upstream timeout while querying orders-db metrics")`；
- `iter_triage_llm` 通过用户提示词引用 <code v-pre>{{#iter_precheck.alert_line#}}</code> 输出不超过 25 字的单条中文处置建议。

#### 实测对比 1：串行 vs 并发耗时表现（`simulate_fail = "no"`，3 条告警）

通过 `difyctl test console_app workflow --stream --json` 记录同一批 3 条告警的真实服务端 `elapsed_time`：

| 调度配置 | `iter_precheck` 子节点耗时 | `iter_triage_llm` 子节点耗时 | `iteration_node` 容器总耗时 | 全工作流总耗时 | 消耗 Tokens |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **串行模式**（`is_parallel: false`） | 依次串行 | 依次串行 | **`4.823 s`** | **`7.839 s`** | `225` |
| **并发模式**（`is_parallel: true, parallel_nums: 3`） | `0.654 s` / `0.744 s` / `0.990 s` | `1.210 s` / `1.023 s` / `0.987 s` | **`2.354 s`**（↓ 51%） | **`4.471 s`** | `225` |

在控制台 **追踪** 面板点开 `3 个迭代`，也能直观看到 `迭代 1 (2.11 s)`、`迭代 2 (2.01 s)`、`迭代 3 (2.11 s)` 几乎同时启动并完成，整个容器总耗时仅 `2.351 s`：

![Iteration 3 路并发运行追踪各轮耗时对照](./assets/workflow-iteration-parallel-rounds.png)

#### 实测对比 2：故障注入下的三种错误响应策略（`simulate_fail = "yes"`）

保持输入不变，切换 `simulate_fail = "yes"` 使第 2 条 `orders-db` 必现异常，实测三种错误响应方式返回结构如下：

| `error_handle_mode` | 整条流状态 | `triage_results` 实测输出长度与结构 | 实测 Token | 工程选型建议 |
| :--- | :--- | :--- | :--- | :--- |
| **`terminated`**<br/>（错误时终止） | `failed` | `{}`（空输出，抛出 `RuntimeError` 中断后续节点） | `153`（并发邻项已发请求仍计费） | 强一致性事务流，任何单条残缺均不可交付下游 |
| **`continue-on-error`**<br/>（忽略错误并继续） | `ended` | 长度 **`3`**：`["[api-gateway] ...", null, "[billing-worker] ..."]` | `153` | **推荐主线**。失败槽位以 `null` 占位，与原列表下标严格对齐 |
| **`remove-abnormal-output`**<br/>（移除错误输出） | `ended` | 长度 **`2`**：`["[api-gateway] ...", "[billing-worker] ..."]` | `153` | 仅需汇总非空结果文本，不需要按位置与上游输入一一对应 |

### 步骤 3：配置 Loop 循环变量、assigner 更新与三路径退出保护

`汇总批处理健康分` 统计有效产出数（`valid_count * 15`）与失败数（`failed_count`）后进入 **`多轮巡检与上限熔断 (Loop)`** 容器：

![Loop 循环变量声明、break_conditions 与最大循环次数配置](./assets/workflow-loop-assigner-config.png)

1. **声明 3 个循环变量（`loop_variables`）**：
   - `attempt`（`Number`，常量 `0`）：记录累计巡检轮次；
   - `health_score`（`Number`，变量绑定 `汇总批处理健康分 / initial_score`）：演示**从上游节点动态注入初始循环状态**（3 条全成功时初值 `45`，降级为 2 条时初值 `30`）；
   - `audit_trail`（`Array[string]`，常量 `[]`）：追加每轮恢复日志轨迹。
2. **搭建子图内部拓扑**：
   - `单轮恢复探针计算`（`Code`）：若 `failed_count == 0` 每轮 `+20` 分，降级批每轮 `+15` 分；比对 `next_score >= target_score` 产出 `"yes"` / `"no"`；
   - `变量赋值（assigner v2）`：对 `attempt` 执行 `+= 1`，对 `health_score` 用 `next_score` 执行 `覆盖（over-write）`，对 `audit_trail` 执行 `追加（append）`；
   - `是否达到阈值（IF/ELSE）`：当 `reached is "yes"` 时沿 `IF` 分支进入 **`退出循环（loop-end）`** 节点提前跳出；`ELSE` 分支留空表示本轮正常收束，交由外层条件决定是否续跑。
3. **双重容器兜底防线**：
   - **声明式终止条件（`break_conditions`）**：配置 `health_score ≥ 105`；
   - **最大循环次数（`loop_count`）**：设置为 `4`（控制台受环境变量 `NEXT_PUBLIC_LOOP_NODE_MAX_COUNT` 限制，默认上限 `100`）。

#### 实测 Loop 三条退出路径验证结果

| 测试场景 | 运行入参 | 真实执行轨迹（`loop_audit_trail`） | 退出机制 | 终态结果 |
| :--- | :--- | :--- | :--- | :--- |
| **路径 A：动态达标提前退出** | `simulate_fail="no"`<br/>`target_score=70` | `R1: +20 -> 65 (reached=no)`<br/>`R2: +20 -> 85 (reached=yes)` | 内部 `IF/ELSE` 命中 **`loop-end`** | `final_attempts=2`<br/>`final_health_score=85` |
| **路径 B：声明式阈值熔断** | `simulate_fail="no"`<br/>`target_score=999` | `R1 -> 65` → `R2 -> 85` → `R3 -> 105` | 外层 **`break_conditions`**（`≥ 105`） | `final_attempts=3`<br/>`final_health_score=105` |
| **路径 C：循环次数硬上限兜底** | `simulate_fail="yes"`<br/>`target_score=999` | `R1: +15 -> 45` → `R2 -> 60` → `R3 -> 75` → `R4 -> 90` | 触发 **`loop_count = 4`** 硬性熔断 | `final_attempts=4`<br/>`final_health_score=90` |

### 步骤 4：全图草稿测试、运行追踪复核与 DSL 导出

打开控制台 **「查看运行历史 → 追踪」**，可以清晰看到整条流水线耗时 `4.47 s`（其中 `Iteration 2.351 s` + `Loop 1.082 s`）且全部节点状态为成功：

![全链路测试运行追踪面板（Iteration 与 Loop 联合耗时）](./assets/workflow-loop-iteration-trace.png)

通过 `difyctl` 执行草稿校验、发布与脱敏导出复核（注意容器节点必须整图运行）：

```powershell
# 1. 导出前先做全图静态检查（IF/ELSE ELSE 留空会产出 1 条非阻断 warning）
difyctl check console_app release --app-id "<你的应用_ID>" --json

# 2. 执行整图试跑（验证容器节点与动态循环流转）
@'
{
  "app_id": "<你的应用_ID>",
  "inputs": {
    "raw_alerts": "P2|active|edge-proxy|p99 latency spike 620ms\nP3|ignored|metrics-agent|disk cache 71%\nP1|active|orders-db|connection pool exhausted\nP1|active|api-gateway|502 upstream reset\nP2|active|billing-worker|retry queue backlog 180",
    "simulate_fail": "no",
    "target_score": 70
  }
}
'@ | Set-Content -Encoding UTF8 run-baseline.json
difyctl test console_app workflow --input "@run-baseline.json" --json

# 3. 发布版本并导出为标准脱敏 DSL（marked_name 最长 20 字符）
difyctl publish console_app --app-id "<你的应用_ID>" --marked-name "v1.0-s3-04-final" --json
(difyctl export console_app dsl --app-id "<你的应用_ID>" --json | ConvertFrom-Json).data |
  Set-Content -Encoding UTF8 "dsl/03-workflow/04-loop-and-iteration-workflow.yml"

# 4. 对归档 YAML 做二次结构校验，确保可跨工作区直接导入
$payload = @{ yaml_content = [string](Get-Content "dsl/03-workflow/04-loop-and-iteration-workflow.yml" -Raw -Encoding UTF8) } | ConvertTo-Json -Depth 5
[System.IO.File]::WriteAllText("check-dsl.json", $payload, (New-Object System.Text.UTF8Encoding($false)))
difyctl check console_app dsl --input "@check-dsl.json" --json
```

---

## 四、生产注意事项与常见排错

1. **禁止单独调试 `Iteration` 或 `Loop` 容器节点**：
   若对 `iteration_node` 或 `loop_node` 直接调用单节点测试（`difyctl test node workflow`），Dify 服务端会明确拒绝并返回 HTTP `400`：`"Loop and iteration nodes can't run alone; test them with a full draft run"`。验证容器内部逻辑必须先经上游 `List Operator` 或 `Start` 触发全图运行，再通过**追踪**视图下钻具体轮次。
2. **高并发 `parallel_nums` 引发 Sandbox worker 超时退避**：
   在本地高密度压测 `parallel_nums: 3` 时，曾复现其中 1 路内部 `Code` 节点触发 `error: timeout / error: signal: killed`（耗时 `15.068 s`），整条流退化为 `partial-succeeded`（幸有 `continue-on-error` 保住其余两路正常完成）。生产环境切忌无脑拉满 `10` 路并发：含 `Code` 或受上游速率限制的 LLM/API 调用建议先将 `parallel_nums` 控制在 `2~5`，并前置 `List Operator` 做 Top-N 截断。
3. **`remove-abnormal-output` 会造成输入输出索引漂移**：
   当上游有 3 条告警而第 2 条失败时，`remove-abnormal-output` 仅返回 2 条有效字符串。若下游直接把 `iteration.output[1]` 与 `filtered_alerts[1]` 按位置配对，就会发生错位张冠李戴；需要位置映射时请坚持用 **`continue-on-error`** 并显式过滤 `null`。
4. **Loop 内 `IF/ELSE` 分支留空触发的非阻断 Warning**：
   `loop_exit_gate` 只在满足条件时连向 `loop-end`，`ELSE` 分支刻意留空表示“继续下一轮循环”。此时 `difyctl check console_app release` 会提示 `branch_unconnected` warning（`ready: false`），但属于预期图结构，**不影响 `publish console_app` 正常发布与执行**。

---

## 五、本课配套产物清单

- **可导入脱敏应用编排定义 (DSL)**：`dsl/03-workflow/04-loop-and-iteration-workflow.yml`（含 `List Operator` + 3 路并发 `Iteration` + 跨轮变量赋值 `Loop` 完整图结构，已通过 `difyctl check` 与重导入冒烟验证）；
- **下一步学习**：至此 Stage 3 核心流控与批处理体系已打通。继续前往 [Stage 4 导读](/04-agent-and-tools/)，或按阶段进度继续演进 `Chatflow 会话记忆（Stage 3-05）`。
