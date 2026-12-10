---
title: 条件分支（IF/ELSE）、变量聚合与异常分支容错
order: 3
prev:
  text: 核心逻辑节点实战：LLM、问题分类、参数提取与模板转换
  link: /03-workflow/02-core-logic-nodes-and-structured-output
next:
  text: 循环（Loop）、迭代（Iteration）与列表并发控制
  link: /03-workflow/04-loop-and-iteration
---

# 条件分支（IF/ELSE）、变量聚合与异常分支容错

> [!NOTE]
> **实机验证基线**：本文全部 `IF/ELIF/ELSE` 条件逻辑、`retry_config`（毫秒退避）、`default-value` 兜底、`fail-branch` 异常分支、`variable-aggregator` 五路汇聚及 `difyctl` 五场景追踪数据，均已在真实 **Dify Community v1.20.0** 实例完成实测验证；配套脱敏 **应用编排定义 (DSL)** 已归档至 `dsl/03-workflow/03-resilient-branch-workflow.yml`。

---

## 1. 应用场景与学习目标

在上一篇结尾我们留了一个真实工程告警：当 `Question Classifier` 或 `IF/ELSE` 分出多条互斥支路后，若直接把各支路输出引用到下游汇总节点，发布时 Dify 会明确警告“可能读取被跳过分支的变量，请使用 `Variable Aggregator`”。同时，一旦主链路中的 `Code` 解析或外部 `HTTP Request` 出现瞬时抖动、超时或脚本崩溃，整条工作流就会直接红线中断。

本篇围绕 **“星云智算 / NebulaOps 高可用容错路由工作流 (`dify-learning-s3-resilient-router`)”**，通过 **受控 `simulate_mode` 确定性故障注入** 实操落地以下能力：

1. **多条件精确路由 (`if-else`)**：组合 `and`/`or` 逻辑与 `is`、`≥`、`not empty` 断言实现 `IF / ELIF / ELSE` 三级分流；
2. **三层节点错误策略 (`Node Error Strategy`)**：实测验证节点自动重试（`retry_config`）、默认值兜底（`default-value`）与异常分支降级（`fail-branch`）的执行时机与状态追踪差异；
3. **互斥分支无告警汇聚 (`variable-aggregator` v1)**：把正常主链路、两条异常降级支路与低优巡检共 5 路输出汇聚为唯一引用变量，彻底消除发布告警并划清与 `assigner` 的界限。

---

## 2. NebulaOps 高可用容错路由拓扑全景

```mermaid
flowchart TD
  S["开始 (Start)<br/>cluster_tier / cpu_usage / error_code / simulate_mode"] --> IF{"多条件优先级分流<br/>IF / ELIF / ELSE"}
  IF -- "IF: Enterprise 且 cpu≥85 且 error_code 非空" --> C1["配额预检 Code<br/>error_strategy: default-value"]
  C1 -- "正常或异常注入 default_fallback<br/>(均从主出边输出 quota_summary)" --> C2["核心诊断引擎 Code<br/>retry: 2 次 (200ms) + fail-branch"]
  C2 -- "成功 (source)" --> AGG["全分支响应聚合器<br/>Variable Aggregator (string)"]
  C2 -- "异常时 (fail-branch)<br/>传递 error_type / error_message" --> F1["诊断异常降级处理 Code"]
  F1 --> AGG

  IF -- "ELIF: simulate_mode == http_retry" --> HTTP["外部探针 HTTP Request<br/>read=1s · retry 2 次 (300ms) + fail-branch"]
  HTTP -- "成功 (source)" --> HOK["HTTP 成功结果格式化"]
  HTTP -- "异常时 (fail-branch)" --> HFAIL["HTTP 超时降级处理 Code"]
  HOK --> AGG
  HFAIL --> AGG

  IF -- "ELSE (false)" --> LOW["常规低优巡检格式化"]
  LOW --> AGG
  AGG --> END["结束 (End)<br/>输出唯一 final_message"]
```

![dify-learning-s3-resilient-router 11 节点容错与聚合画布全景](./assets/workflow-resilient-canvas.png)

---

## 3. 核心原理解析（约 25% 理论基座）

### 3.1 `IF/ELSE` 条件结构与 21 类比较操作符

在 Dify v1.20.0 `IfElseNodeData` Schema 中，早期扁平 `conditions` 字段已标记为 `deprecated`，现行结构由 `cases` 数组驱动：
- 每个 `Case` 包含唯一 `case_id`（对应连线的 `sourceHandle`）、组内连接符 `logical_operator`（`and` 或 `or`）以及多条 `conditions`；
- 最后一个兜底出口固定使用 `sourceHandle: "false"`（即画布上的 `ELSE`）；
- `SupportedComparisonOperator` 共提供 `21` 类原生比较算子，覆盖字符串（`contains` / `not contains` / `start with` / `end with` / `is` / `is not`）、空值判断（`empty` / `not empty` / `null` / `not null` / `exists` / `not exists`）、数值比较（`=` / `≠` / `>` / `<` / `≥` / `≤`）及数组/集合（`in` / `not in` / `all of`）。

### 3.2 三层 节点错误策略 (`Node Error Strategy`) 运行机制对比

当 `Code`、`HTTP Request`、`LLM`、`Tool` 等节点配置了重试与异常处理时，Dify 图引擎严格遵循 **“先原地重试 (`retry_config`) → 重试耗尽后按 `error_strategy` 分发”** 的两阶段状态机：

| 容错机制 | YAML 核心字段 | 失败后连线走向 | 节点 Trace 状态与下游可观测数据 | 适用业务场景 |
| :--- | :--- | :--- | :--- | :--- |
| **自动重试 (`Retry`)** | `retry_config: { retry_enabled, max_retries, retry_interval }` | 仍在原节点重跑，最多尝试 `1 + max_retries` 次 | 每次失败记录 `status: "retry"`；若中途恢复则转 `succeeded` | 外部网络瞬时抖动、上游 API 偶发 5xx/超时 |
| **默认值兜底 (`Default Value`)** | `error_strategy: default-value` + `default_value[]` | **继续走主出边 `source`** | 原节点记录 `status: "exception"`（`error_strategy: "default-value"`），输出预设强类型常量 | 非关键增强查询（如配额预检、用户画像补充）挂掉时按安全默认值放行 |
| **失败分支 (`Fail Branch`)** | `error_strategy: fail-branch` | **切向橙色 `fail-branch` 出边** | 原节点记录 `status: "exception"`，向失败分支注入只读变量 <code v-pre>{{#节点.error_type#}}</code> 与 <code v-pre>{{#节点.error_message#}}</code> | 核心依赖彻底不可用时切换降级 LLM、人工工单或告警通知 |

> [!IMPORTANT]
> **`retry_interval` 单位提醒（核对 v1.20.0 源码）**：Dify 前端 `constants.ts` 定义 `DEFAULT_RETRY_INTERVAL = 100`，`retry_interval` 的单位是 **毫秒（ms）** 而非秒！因此在设计外部 API 退避时，间隔 `0.3` 秒应填写 `300`，间隔 `2` 秒应填写 `2000`。

### 3.3 变量聚合器 (`variable-aggregator` v1) 与多分组支持

**变量聚合器 (`variable-aggregator`)** 专门解决“多条互斥分支（包含 `IF/ELSE`、`Question Classifier` 以及主出边 vs `fail-branch`）在下游收敛时只能选择一个非空值”的问题：
- **单组聚合（默认）**：声明统一的 `output_type`（如 `string`、`object`、`array[object]`）并绑定多个互斥上游变量列表，运行期自动提取**最先到达且非空执行分支**的值暴露为 <code v-pre>{{#聚合器ID.output#}}</code>，单跳耗时实测仅 **`0.13~0.19 ms`**；
- **多组聚合 (`advanced_settings.group_enabled: true`)**：当每条分支需要同时输出多个不同类型的变量（例如同时聚合正文 `text` 与状态码 `status`）时，可开启分组模式为每组独立配置 `group_name`、`output_type` 与各自对应的分支 `variables`（输出变为 <code v-pre>{{#聚合器ID.分组名.output#}}</code>）：

```yaml
# 变量聚合器多分组配置形态（基于 VariableAggregatorNodeData Schema）
output_type: string
variables: []
advanced_settings:
  group_enabled: true
  groups:
    - group_name: summary_group
      output_type: string
      variables: [['node_ok', 'text'], ['node_fallback', 'msg']]
    - group_name: status_group
      output_type: number
      variables: [['node_ok', 'code'], ['node_fallback', 'code']]
```

> [!TIP]
> **避坑术语辨析**：在 Dify v1.20.0 中文画布上，**变量聚合器 (`variable-aggregator`)** 的节点卡片副标题仍带有一个历史翻译角标 `"变量赋值"`（可在本篇实景截图右侧聚合器卡片中看到），但它只做只读多路汇聚，与第 1 篇修改会话/循环状态的 **变量赋值 (`assigner` v2)** 完全不是同一个节点。

---

## 4. 分步实战操练：构建 `dify-learning-s3-resilient-router`

### 4.1 初始化工作流与 `IF / ELIF / ELSE` 多条件路由

1. 在 Dify 控制台创建空白 **工作流（Workflow）**，命名为 `dify-learning-s3-resilient-router`（或直接导入仓库模板 `dsl/03-workflow/03-resilient-branch-workflow.yml`）。
2. 在 **`开始 (Start)`** 定义 4 个可控输入参数：`cluster_tier`（`Enterprise` / `Pro` / `Standard`）、`cpu_usage`（`Number`，默认 `92`）、`error_code`（`String`，可留空，默认 `ERR-4012`）与 `simulate_mode`（`normal` / `default_fallback` / `fail_branch` / `http_retry`）。
3. 接入 **`多条件优先级分流 (IF/ELSE)`** 节点：
   - **`CASE 1 (IF)`**：`cluster_tier 是 Enterprise` **AND** `cpu_usage ≥ 85` **AND** `error_code 不为空` → 命中核心 P0 容错支路；
   - **`CASE 2 (ELIF)`**：`simulate_mode 是 http_retry` → 命中外部 HTTP 探针重试支路；
   - **`ELSE`**：其余低优或信息不全请求走常规巡检格式化支路。

### 4.2 支路一配置 `Default Value` 与 `Retry + Fail Branch` 双层护栏

在 `CASE 1 (IF)` 支路串联两个受控故障注入节点，形成“非核心前置报错兜底放行 + 核心节点重试失败降级”两道防线：

1. **第一跳：`配额预检 (Default Value)`（Python 3 `Code` 节点）**
   - 在节点面板展开 **「异常处理」** 选择 **默认值 (`default-value`)**，为输出变量 `quota_summary`（`String`）配置预设兜底文本：`[Default Value 兜底] 配额服务异常，暂按 Enterprise 标准 8 卡配额放行`；
   - 节点代码接收 `cluster_tier`、`cpu_usage` 与 `simulate_mode`，仅在注入 `default_fallback` 时显式抛错：

```python
def main(cluster_tier: str, cpu_usage: float, simulate_mode: str) -> dict:
    if simulate_mode == "default_fallback":
        raise RuntimeError("模拟配额服务异常：触发 default-value 兜底")
    return {
        "quota_summary": f"{cluster_tier} 核验通过 (负载 {cpu_usage}%)"
    }
```

2. **第二跳：`核心诊断引擎 (Retry + Fail Branch)`（Python 3 `Code` 节点）**
   - 读取上游 `quota_summary`、`error_code` 与 `simulate_mode`，开启 **「失败时重试」**（最大重试次数 `2` 次，重试间隔 `200` 毫秒），并将 **「异常处理」** 设为 **异常分支 (`fail-branch`)**：

```python
def main(quota_summary: str, error_code: str, simulate_mode: str) -> dict:
    if simulate_mode == "fail_branch":
        raise ValueError("主诊断服务不可用，已切换 fail-branch 降级支路")
    return {
        "diag_result": f"[P0 主链路成功] {quota_summary} ｜ 故障码 {error_code} 已升级值班 SRE"
    }
```

   - 节点右下角立即生长出橙色 **`异常时`** 端口，连向 **`诊断异常降级处理`** `Code` 节点并读取内置异常变量 <code v-pre>{{#1761000003004.error_type#}}</code> 与 <code v-pre>{{#1761000003004.error_message#}}</code> 生成降级文案（生产环境中建议先剥离沙箱路径堆栈再面向用户展示）：

```python
def main(error_type: str, error_message: str, quota_summary: str) -> dict:
    # 生产面向终端用户展示时，建议先剥离沙箱路径堆栈（如仅取 error_message.splitlines()[-1]）
    return {
        "fallback_msg": f"[Fail Branch 降级] 捕获异常 ({error_type}: {error_message})；前置状态={quota_summary}；已切换本地只读应急预案"
    }
```

![核心诊断引擎节点面板：失败时重试 2 次与异常分支配置](./assets/workflow-error-strategy-config.png)

### 4.3 支路二配置 `HTTP Request` 超时重试与支路汇聚

1. 在 `CASE 2 (ELIF)` 接入 **`外部探针 (HTTP Request)`**，请求 `GET https://httpbin.org/delay/4` 并将 **超时设置 (`timeout`)** 中的读取超时故意压低至 **`1` 秒**（连接/写入 `2` 秒），同时开启 **重试 `2` 次（间隔 `300` 毫秒）** 与 **异常分支 (`fail-branch`)**；
2. 正常出口连向 `HTTP 成功结果格式化`，橙色异常出口连向 `HTTP 超时降级处理`；
3. 在画布末端放置 **`全分支响应聚合器 (Variable Aggregator)`**（`output_type: string`），按顺序挂载全部 5 条互斥支路的输出（`diag_result`、`fallback_msg`、`HTTP 成功输出`、`http_fallback`、`常规巡检输出`），最后仅将该聚合器的 `output` 连入 **`结束 (End)`** 节点。

### 4.4 五场景全路径实测与重试追踪验证

通过 `difyctl` 发布并连续触发 5 组典型入参，验证 **发布零警告（`warning: null`）** 及全分支容错行为：

```powershell
# 1. 校验脱敏归档 YAML 并发布（注意：接入 Variable Aggregator 后 publish 返回 warning: null）
$yaml = [string](Get-Content -Path "dsl/03-workflow/03-resilient-branch-workflow.yml" -Raw -Encoding UTF8)
@{ yaml_content = $yaml } | ConvertTo-Json | difyctl check console_app dsl --input '@-' --json
difyctl publish console_app --app-id "<APP_ID>" --marked-name "v1.0-s3-03-resilient" --json

# 2. 注入 default_fallback：Code 1 崩溃后无缝返回预设配额并由 Code 2 完成主链路
@{ app_id = "<APP_ID>"; inputs = @{ cluster_tier = "Enterprise"; cpu_usage = 92; error_code = "ERR-4012"; simulate_mode = "default_fallback" } } |
  ConvertTo-Json -Depth 4 | difyctl test console_app workflow --input '@-' --json

# 3. 注入 fail_branch：Code 2 重试 2 次后切入异常分支降级处理
@{ app_id = "<APP_ID>"; inputs = @{ cluster_tier = "Enterprise"; cpu_usage = 92; error_code = "ERR-4012"; simulate_mode = "fail_branch" } } |
  ConvertTo-Json -Depth 4 | difyctl test console_app workflow --input '@-' --json

# 4. 触发 http_retry：HTTP Request 读超时 1s 重试 2 次（总耗时 ~5.85s）后切入 HTTP 降级分支
@{ app_id = "<APP_ID>"; inputs = @{ cluster_tier = "Pro"; cpu_usage = 60; error_code = "ERR-5001"; simulate_mode = "http_retry" } } |
  ConvertTo-Json -Depth 4 | difyctl test console_app workflow --input '@-' --json

# 5. 查看重试次数与降级跳数追踪
difyctl get run node --app-id "<APP_ID>" --run-id "<RUN_ID>" --json
```

在控制台打开 `http_retry` 测试运行的 **「追踪」** 面板，可清晰观察到 **`外部探针` 耗时 `5.848 s` 亮起黄色告警与 `2 重试次数` 标签**（记录 `"The read operation timed out"` 并暴露 `error_message`），紧接着自动流转至 `HTTP 超时降级处理`（`329.534 ms`）并经 `全分支响应聚合器`（`0.186 ms`）绿色收敛结束：

![HTTP 探针重试 2 次并自动切换失败分支追踪视图](./assets/workflow-fail-branch-trace.png)

![全分支响应聚合器零延迟绿色收敛全链路追踪](./assets/workflow-aggregator-converge-trace.png)

<details>
<summary>展开查看：五组边界测试真实输出与 `get run node` 关键状态摘录</summary>

| 测试场景 | 关键入参 | 实测耗时与轨迹特征 | `final_message` 实测输出 |
| :--- | :--- | :--- | :--- |
| **1. P0 主链路正常** | `Enterprise` / `92` / `ERR-4012` / `normal` | 全部绿勾 `ended` | `[P0 主链路成功] Enterprise 核验通过 (负载 92%) ｜ 故障码 ERR-4012 已升级值班 SRE` |
| **2. Default Value 兜底** | `Enterprise` / `92` / `ERR-4012` / `default_fallback` | `Code 1` 记录 `status: exception` + `error_strategy: default-value`，`Code 2` 正常 `succeeded` | `[P0 主链路成功] [Default Value 兜底] 配额服务异常，暂按 Enterprise 标准 8 卡配额放行 ｜ 故障码 ERR-4012 已升级值班 SRE` |
| **3. Code Retry + Fail Branch** | `Enterprise` / `92` / `ERR-4012` / `fail_branch` | `Code 2` 连续记录 `retry` × 2 → `exception`（`1.796s`）→ `诊断异常降级处理`（`0.409s`） | `[Fail Branch 降级] 捕获异常 (CodeExecutionError: ... ValueError: 主诊断服务不可用...)；前置状态=Enterprise 核验通过 (负载 92%)；已切换本地只读应急预案` |
| **4. HTTP Retry + Fail Branch** | `Pro` / `60` / `ERR-5001` / `http_retry` | `HTTP` 连续 `retry` (`2.14s`, `1.90s`) → `exception` (`5.85s`) → `HTTP 降级` (`0.33s`) | `[HTTP Fail Branch 降级] 重试 2 次后仍超时/失败 (HttpRequestNodeError: The read operation timed out)，已切回本地缓存健康状态` |
| **5. ELSE 低优巡检** | `Standard` / `40` / `""` / `normal` | 命中 `false` 出口 → `Template Transform` → `Variable Aggregator` | `[常规巡检支路] 套餐=Standard，负载=40%，无需触发 P0 紧急诊断` |

```json
{
  "http_retry_fail_branch_trace": [
    { "node_id": "1761000003006", "status": "retry", "elapsed_time": 2.143569, "error": "The read operation timed out" },
    { "node_id": "1761000003006", "status": "retry", "elapsed_time": 1.902054, "error": "The read operation timed out" },
    { "node_id": "1761000003006", "status": "exception", "elapsed_time": 5.847949, "meta": { "error_strategy": "fail-branch" } },
    { "node_id": "1761000003008", "node_type": "code", "status": "succeeded", "elapsed_time": 0.329534 },
    { "node_id": "1761000003010", "node_type": "variable-aggregator", "status": "succeeded", "elapsed_time": 0.000186 },
    { "node_id": "1761000003011", "node_type": "end", "status": "succeeded", "elapsed_time": 0.000115 }
  ]
}
```

</details>

---

## 5. 实测踩坑与生产排错清单

以下 4 条陷阱均在 Dify v1.20.0 实机容错演练期间真实触发或由源码核验确认：

1. **`retry_interval` 误当“秒”配置导致退避形同虚设**
   - **现象与根因**：不少从 YAML 手写工作流的开发者参考早期社区片段将 `retry_interval` 设为 `2`，实测几乎零等待即瞬间打满 3 次请求；核查 Dify v1.20.0 源码确认 `retry_interval` 单位为 **毫秒（默认 `100` ms）**。设置外部接口退避请务必按 `1000`、`2000` 填写。
2. **`default-value` 静默吞异常导致排查困难**
   - **现象**：在 `default_fallback` 场景下，整条工作流最终 `status` 返回 `ended`，只有展开 `get run node` 才会看到 `配额预检` 节点呈 `exception` 状态；而且 `default-value` **不会**向后续节点传递 `error_message`。
   - **最佳实践**：仅将 `default-value` 用于可安全降级的非核心元数据补充；一旦需要审计失败原因、发送告警或切换备用算法，必须改用 `fail-branch`。
3. **异常分支透传原始 `error_message` 可能暴露沙箱内部路径**
   - **实测现象**：`Code` 节点失败时，Dify 会把 `CodeExecutionError` 连同沙箱临时文件路径（`/var/sandbox/sandbox-python/tmp/<uuid>.py`）及完整 Python Traceback 一并填入 `error_message`；若直接原样返回给外部终端用户，存在栈信息泄露风险。
   - **解法**：必须在 `fail-branch` 下游降级节点内截取或映射为用户友好的脱敏错误摘要，完整 Traceback 仅记入后端日志或内部告警通道。
4. **画布中文角标混淆 `Variable Aggregator` 与 `Assigner`**
   - **现象**：添加 **变量聚合器** 节点时，部分版本前端卡片内部显示小字角标 `"变量赋值"`，极易让新手误以为它能修改 `conversation_variables`。请始终依据节点类型（`variable-aggregator` 只做互斥分支汇聚，`assigner` v2 才做变量状态写入）区分二者。

---

## 6. 小结与下一步

至此，我们通过一条 11 节点容错路由流实现了 `IF/ELIF/ELSE` 多条件分流、三层**节点错误策略**（`Retry`、`Default Value`、`Fail Branch`）及 **变量聚合器** 零告警分支收敛的完整闭环。

- **可导入脱敏模板**：`dsl/03-workflow/03-resilient-branch-workflow.yml`（`difyctl check`、五组正负边界测试及 `publish warning: null` 全部通过）；
- **下一篇预告**：进入 Stage 3 第 4 篇，攻克批量处理与动态循环控制——实战 **`List Operator` 前置清洗、`Iteration` 并发度与三类错误处理模式，以及 `Loop` 循环变量 (`assigner`) 与收敛退出设计**。
