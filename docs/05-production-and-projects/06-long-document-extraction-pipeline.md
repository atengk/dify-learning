---
title: 【项目实战二】自动化长文档解析与结构化提取流水线
description: 基于 Dify v1.20.0 实测交付自动化长文档解析与结构化提取流水线：串联 Document Extractor、章节滑窗切片、3 路并行迭代、Node Error Strategy 双层容错（continue-on-error / default-value / Retry / Fail Branch），以及带 HMAC-SHA256 验签与 workflow_run_id 幂等去重的异步 Webhook 业务闭环。
order: 6
prev:
  text: 【项目实战一】企业私有知识库智能客服系统
  link: /05-production-and-projects/05-enterprise-kb-customer-support
next:
  text: 【项目实战三】企业内部业务助手智能体
  link: /05-production-and-projects/07-internal-business-assistant-agent
---

# 【项目实战二】自动化长文档解析与结构化提取流水线

<div class="flex flex-wrap items-center gap-2 my-4">
  <VpBadge type="tip" text="项目实战二" />
  <VpBadge type="info" text="Dify v1.20.0 实测" />
  <VpBadge type="success" text="已发布" />
</div>

> **实机验证基线**：本篇实战围绕独立后端模块 `examples/python-service-api/` 增量扩展的 `webhooks` 路由与一键客户端 `run-doc-pipeline`，以及归档 **应用编排定义 (`DSL`)** `dsl/05-projects/06-long-doc-extraction-workflow.yml` 展开；所有长文档上传（`.md` / `.pdf`）、并行迭代局部容错、**节点错误策略 (`Node Error Strategy`)** `Fail Branch` 降级与 `HMAC-SHA256` 幂等回调均在 **本地实验环境 (`Local Lab Environment`)**（Dify Community `v1.20.0` + `difyctl`）真机联调通过，全部凭据与内网地址已脱敏。

---

## 1. 应用场景与流水线架构

在 [第 5 篇：企业私有知识库智能客服系统](./05-enterprise-kb-customer-support.md) 中，我们解决了面向在线访客的有状态多轮对话与人工坐席接管问题；而在企业内部后台批处理场景（如季度 SRE 运维复盘报告、百页合同条款审查、安全巡检白皮书归档）中，系统面临完全不同的工程约束：

1. **突破单次上下文与结构稳定性上限**：万字以上长文（Markdown / PDF）直接塞入单个 `LLM` 节点容易导致注意力衰减、关键故障编号遗漏及 JSON Schema 输出截断；
2. **局部容错不得拖垮整篇产出**：批处理几十个分片时，单个分片偶发格式异常或超时不应使前序 90% 已成功提取的章节全部作废；
3. **高成本结果必须可靠异步交付**：全局报告通常由高阶推理模型（`qwen4-max`）合成，若下游 Webhook 接收端短暂抖动返回 `502` / `503`，工作流应在可控重试后进入 `Fail Branch` 降级保留主报告，而不是直接抛错丢失产物；
4. **公网回调必须兼顾防伪造与防重放**：异步接收端仅暴露隐式内部路由（不污染 OpenAPI 工具集），并强制校验 `HMAC-SHA256` 签名与 `workflow_run_id` 幂等键。

依据 [ADR-0005](../adr/0005-phase-c5-project-boundaries-and-guardrails.md)，本实战在无需额外知识库索引的无状态 **工作流 (`Workflow`)** 中落地端到端抽取与可靠投递闭环，并在 `examples/python-service-api/` 模块边界内扩展了异步 Webhook 接收器与上传运行客户端：

```mermaid
flowchart LR
  CLI["CLI 触发器 (run-doc-pipeline)<br/>1. POST /v1/files/upload<br/>2. POST /v1/workflows/run"] -->|"local_file (doc_file)"| Ext["文档全文抽取<br/>(Document Extractor)"]
  Ext -->|"plain_text"| Split["章节正则 + 滑窗可控分片<br/>(Code · 4~6 chunks)"]
  Split -->|"array[string]"| Iter["并行分片结构化提取<br/>(Iteration · parallel_nums=3<br/>continue-on-error)"]
  subgraph IterBox["迭代子图 (逐片独立隔离)"]
    direction LR
    Prep["分片校验与可控故障注入<br/>(simulate_chunk_fail)"] --> SubLLM["qwen3.8-flash 切片抽取<br/>(Retry 1x + default-value)"]
  end
  Iter --> IterBox
  IterBox -->|"output array[string]"| Agg["聚合分片结果与容错计数<br/>(succeeded / failed_chunks)"]
  Agg --> Global["全局结构化报告合成<br/>(qwen4-max · JSON Schema)"]
  Global --> Sign["构造 Webhook 载荷与<br/>HMAC-SHA256 签名"]
  Sign -->|"target_url + payload_json"| Http["异步推送 Webhook 回调<br/>(HTTP Request · Retry 2x)"]
  Http -->|"2xx 正常分支"| OkFmt["回调成功回执整理<br/>(delivered)"]
  Http -->|"fail-branch 异常分支"| FailFmt["Fail Branch 降级保留主报告<br/>(degraded_saved_locally)"]
  OkFmt --> VarAgg["回调分支状态聚合器<br/>(Variable Aggregator)"]
  FailFmt --> VarAgg
  VarAgg --> End["结束输出<br/>(delivery_result / structured_report)"]
```

异步回调投递、签名校验与重试幂等时序如下：

```mermaid
sequenceDiagram
  autonumber
  participant Runner as "DocPipelineRunner CLI"
  participant DifyAPI as "Dify Service API (/v1)"
  participant Engine as "Workflow 图引擎 (dify-learning-s5-doc-pipeline)"
  participant Hook as "FastAPI Webhooks (/webhooks/v1)"

  Runner->>DifyAPI: "POST /v1/files/upload (multipart file + form user)"
  DifyAPI-->>Runner: "201 Created { id: upload_file_id }"
  Runner->>DifyAPI: "POST /v1/workflows/run (doc_file + blocking/streaming)"
  DifyAPI->>Engine: "调度执行 Start -> Extractor -> Iteration(3并发) -> qwen4-max"
  Engine->>Engine: "HMAC-SHA256(doc_webhook_secret, payload_json)"
  Engine->>Hook: "POST /webhooks/v1/dify-doc-callback (+ X-Nebula-Signature)"
  alt "接收端正常响应"
    Hook->>Hook: "恒定时间比对签名 -> 按 workflow_run_id 去重"
    Hook-->>Engine: "201 Created (首次) / 200 OK (重放 deduplicated=true)"
    Engine-->>DifyAPI: "status=succeeded / partial-succeeded, delivery_status=delivered"
  else "接收端返回 503 (连续重试 2 次仍失败)"
    Hook-->>Engine: "503 Service Unavailable"
    Engine->>Engine: "触发 fail-branch -> 保留 structured_report"
    Engine-->>DifyAPI: "delivery_status=degraded_saved_locally (主报告完整无损)"
  end
  DifyAPI-->>Runner: "返回完整 JSON / SSE workflow_finished"
```

---

## 2. 核心原理解析

### 2.1 `Document Extractor` 与章节滑窗可控切片

查阅本地 Dify `v1.20.0` `api/constants/__init__.py` 与 `DocumentExtractorNode` 源码契约：
- **默认解析矩阵 (`_DEFAULT_DOCUMENT_EXTENSION_BASE`)**：内置支持 `txt`、`markdown`、`md`、`mdx`、`pdf`、`html`、`htm`、`xlsx`、`xls`、`docx`、`csv`、`vtt`、`properties`、`odt` 共 `14` 类文件扩展名（若额外配置 `ETL_TYPE=Unstructured` 与 `UNSTRUCTURED_API_URL`，扩展至 `_UNSTRUCTURED_DOCUMENT_EXTENSION_BASE` 支持 `doc`、`eml`、`msg`、`pptx`、`xml`、`epub` 等）；
- **无状态提取局限**：`Document Extractor` 只输出扁平化纯文本 `text`（单文件）或 `array[string]`（数组文件），**不会主动按语义切片**。若直接将其送入下游迭代节点，`Iteration` 只接受 `array[*]` 类型变量。

因此，我们在 `split_chunks_node`（`Code` 节点）实现两级确定性切分策略：
1. **结构边界优先**：先使用正则 `r"(?=(?:^|\n)(?:##\s*)?第\s*\d+\s*节[：:])"` 识别 Markdown 二级标题或 PDF 抽取后的纯文本章节边界，过滤长度 `<= 60` 字符的碎片行；
2. **固定滑窗兜底与批上限熔断**：若无标准章节编号（`len(sections) < 2`），自动降级为按 `max(1200, len(text) // 5)` 字符均分滑窗；若章节超过 `6` 段，自动把第 `6` 段及之后内容合并为第 `6` 切片，避免大文档单次迭代任务数失控触发执行超时。

### 2.2 并行 `Iteration` 机制与并发度取舍

核对 Dify 前端组件 `web/app/components/workflow/nodes/iteration/panel.tsx`、`constants.ts` 与服务端默认配置 `docker/envs/core-services/web.defaults`，`Iteration` 节点的并发与容错核心约束如下：

| 配置字段 | 允许值 / 默认边界 | 运行期语义与工程取舍 |
| :--- | :--- | :--- |
| `is_parallel` | `true` / `false`（默认 `false`） | 开启并行池调度多个子迭代分支；对纯摘要抽取无前后序依赖的任务可显著缩短总耗时 |
| `parallel_nums` | `MIN_ITERATION_PARALLEL_NUM = 1` ~ `MAX_PARALLEL_LIMIT`（默认 `10`） | 默认上限为 `10`，但同时拉起 `10` 路大模型并发极易触发供应商 TPM/RPM 限流或 Sandbox Python 容器竞争。本项目锁定 **`parallel_nums: 3`** 兼顾加速比与稳定性 |
| `error_handle_mode` | `terminated` / `continue-on-error` / `remove-abnormal-output` | `terminated` 一错全停；`remove-abnormal-output` 会剔除异常项导致输出数组长度塌缩且错位；**本实战选用 `continue-on-error`**，在异常分片位置写入空占位使下游能准确核算出 `failed_chunks` 数量 |

### 2.3 双层 **节点错误策略 (`Node Error Strategy`)** 协同

本工作流刻意构建了**迭代内 + 迭代外**两道互不替代的防线，避免单点异常击穿全局报告：

1. **迭代内层（分片级）—— 容错隔离 + `default-value` 兜底**：
   - `iter_prep`（`Code` 节点）本身无 `error_strategy`，当其在第 5 节注入 `RuntimeError` 时，直接由外层 `Iteration` 的 `error_handle_mode: continue-on-error` 接管，整个迭代流被记为“部分失败”，但剩余 5 个分片照常完成；
   - `iter_extract_llm`（`qwen3.8-flash`）配置了 `retry_config`（`retry_enabled: true`、`max_retries: 1`、`retry_interval: 300` ms；UI 面板调节范围 `1~10` 次、`100~5000` ms）及 `error_strategy: default-value`：一旦某分片遭遇上游网关抖动超时，立即回退为预设 JSON 哨兵字符串（`"status": "fallback"`）。
   - 下游 `aggregate_chunks_node` 同时兼容两类信号——空输出项（`ITER_ERROR`）与 JSON `"status": "fallback"` 均计入 `failed_chunks`，确保无论哪一层异常都不漏计、不阻断 `qwen4-max` 汇总。
2. **迭代外层（投递级）—— `Retry` + `Fail Branch` 保护高价值主报告**：
   - `webhook_http_node` 开启 `retry_config`（`max_retries: 2`、`retry_interval: 300` ms）并配置 `error_strategy: fail-branch`；
   - 在 Dify 工作流图引擎中，`http-request` 只有在耗尽全部重试次数后仍抛出异常（如 `HTTPResponseCodeError: 503` 或连接超时），才会从 `sourceHandle: fail-branch` 句柄向下游路由；
   - `webhook_ok_fmt`（正常 `2xx` 回执）与 `webhook_fail_fmt`（降级 `degraded_saved_locally` 回执）再经过 **变量聚合器 (`Variable Aggregator`)** `delivery_status_agg` 收敛为统一的 `delivery_result` 字符串变量，从而保证 **无论外部回调成败，`end_node` 都能完好交出耗时最长、成本最高的 `structured_report`**。

### 2.4 `/v1/files/upload` 契约与异步 Webhook 安全防重设计

结合本地 Dify `v1.20.0` `api/controllers/service_api/app/file.py` 与 `examples/python-service-api/` 实现，后端集成必须严守三项契约：

- **文件上传的 `user` 强绑定**：`POST /v1/files/upload` 通过 `@validate_app_token(fetch_user_arg=FetchUserArg(fetch_from=WhereisUserArg.FORM))` 从 `multipart/form-data` 表单读取 `user`，只允许上传单个 `file` 字段并返回 `201` 与 `upload_file_id`；后续触发 `POST /v1/workflows/run` 传入 `local_file` 对象时，`user` 必须与上传时严格一致，否则权限校验会拒绝读取该文件。
- **Fail-Closed 双向签名验签（`auth.py`）**：
  - `build_webhook_payload` 在发送请求前对紧凑 JSON 字节（`separators=(",", ":")`、`ensure_ascii=False`）以 `env.doc_webhook_secret` 计算 `X-Nebula-Signature: sha256=<HEX>`；
  - 接收端 `_require_webhook_secret` 检测到未配置 `NEBULAOPS_WEBHOOK_SECRET` 时直接返回 **`HTTP 503`** 拒绝裸奔接收；存在密钥时通过 `hmac.compare_digest` 恒定时间比对签名或 `X-Nebula-Webhook-Secret`。
- **基于 `workflow_run_id` 的幂等防重与 Schema 隔离**：
  - `NebulaOpsStore.record_webhook_callback` 以 `workflow_run_id` 为唯一索引（见 `store.py`）：首次到达创建 `CBK-2026-xxxx` 返回 `HTTP 201`（`deduplicated: false`）；若网络超时导致上游重试或人工重放，直接返回已有记录并返回 `HTTP 200`（`deduplicated: true`）；
  - `routers/webhooks.py` 声明 `include_in_schema=False`，使得 `examples/python-service-api/openapi/nebulaops-openapi.json` 始终维持 Stage 4 的 `7` 个公开 OpenAPI 工具端点，不被内部回调路由污染。

---

## 3. 分步实战操练

### 步骤 1：核验后端 Webhook 扩展模块与长文档夹具

进入已增量升级的示例工程目录 `examples/python-service-api/`，同步依赖并核验夹具文件、环境变量模版与公开 OpenAPI 端点数：

```powershell
cd examples/python-service-api
uv sync

# 1. 核验静态长文档夹具已就绪（Markdown 约 9,500 字符；PDF 预生成为 3 页）
Get-ChildItem fixtures/

# 2. 复制环境变量模板（严禁提交真实 .env）
Copy-Item .env.example .env

# 3. 验证 webhooks 路由虽已注册但不会泄露到公开 OpenAPI 工具 Schema（应仅 6 条路径 / 7 个操作）
uv run python -c "from nebulaops_api.app import create_app; s = create_app().openapi(); print(sorted(s['paths'].keys()), sum(len(v) for v in s['paths'].values()))"
```

随仓附带两份同源静态长文档夹具（含故意设计的 `第 5 节：边界异常与缺失字段噪点测试节` 供容错验证）：
- `fixtures/nebulaops-q4-ops-sla-review.md`
- `fixtures/nebulaops-q4-ops-sla-review.pdf`（预生成静态 PDF，免除示例工程引入体积庞大的 PDF 运行时生成库）

确认 `.env` 或后续终端已预备两项新增变量：
- `NEBULAOPS_WEBHOOK_SECRET=YOUR_WEBHOOK_HMAC_SECRET`
- `DIFY_DOC_PIPELINE_API_KEY=app-YOUR_DOC_PIPELINE_API_KEY`（待步骤 2 签发后填入）

---

### 步骤 2：导入 `06-long-doc-extraction-workflow.yml`、绑定回调地址并发布

仓库归档路径 `dsl/05-projects/06-long-doc-extraction-workflow.yml` 已在导出时启用 `--include-secret=false`，因此环境变量 `doc_webhook_secret` 自动清为空串 `''`，`doc_webhook_url` 为脱敏占位地址 `https://your-service-api.example.com/webhooks/v1/dify-doc-callback`。

1. 先执行静态检查、导入并发布该无状态 **工作流 (`Workflow`)**，并开启 `Service API`：

```powershell
# 返回仓库根目录导入归档 DSL
cd ../..
$dsl = [System.IO.File]::ReadAllText(
  "$PWD\dsl\05-projects\06-long-doc-extraction-workflow.yml",
  [System.Text.UTF8Encoding]::new($false)
)

# 1. 静态检查节点与连线合法性
@{ yaml_content = $dsl } | ConvertTo-Json -Compress |
  difyctl check console_app dsl --input "@-" --json

# 2. 导入生成应用（记录返回的 app_id）
@{ mode = "yaml-content"; yaml_content = $dsl } | ConvertTo-Json -Compress |
  difyctl import console_app dsl --input "@-" --json

# 3. 发布工作流并开启 Service API
difyctl publish console_app --app-id "<DOC_PIPELINE_APP_ID>" --marked-name "v1" --json
difyctl set service_api --app-id "<DOC_PIPELINE_APP_ID>" --enabled --json
```

2. 打开 Dify 控制台进入 `dify-learning-s5-doc-pipeline` 的 **「编排」** 画布：
   - 点击右上角 **「环境变量 (`ENV`)」**，将 `doc_webhook_url` 改为实机回调 URL（如 `http://<YOUR_HOST_IP>:8080/webhooks/v1/dify-doc-callback`），将 `secret` 类型环境变量 `doc_webhook_secret` 填入与后端 `NEBULAOPS_WEBHOOK_SECRET` 一致的密钥（`YOUR_WEBHOOK_HMAC_SECRET`），然后重新点击 **「发布」** 使环境变量生效；
   - 检查完整 11 节点 DAG 拓扑，确认迭代节点并行度与错误策略配置无误，并在侧边栏 **「访问入口 → 后端服务 API → API 密钥」** 创建一把 `app-*` 密钥备用：

![Dify 控制台 dify-learning-s5-doc-pipeline 完整工作流画布与并行迭代分支](./assets/doc-pipeline-workflow-canvas.png)

![HTTP Request 节点错误策略配置：失败时重试 2 次与 Fail Branch 异常分支](./assets/doc-pipeline-node-error-strategy.png)

---

### 步骤 3：启动本地 Webhook 接收端与 `local-vm` 临时 `ssrf_proxy` 放行

1. 在宿主机启动 `examples/python-service-api/` 服务（监听 `0.0.0.0:8080` 以接收实验虚拟机回连）：

```powershell
cd examples/python-service-api

$env:NEBULAOPS_API_KEY = "YOUR_NEBULAOPS_API_TOKEN"
$env:NEBULAOPS_WEBHOOK_SECRET = "YOUR_WEBHOOK_HMAC_SECRET"
$env:DIFY_BASE_URL = "https://your-dify-domain.example.com/v1"
$env:DIFY_DOC_PIPELINE_API_KEY = "app-YOUR_DOC_PIPELINE_API_KEY"

uv run nebulaops-api serve --host 0.0.0.0 --port 8080
```

2. 在 **本地实验环境** 为 `ssrf_proxy`（Squid）临时写入宿主机精确 `/32` 白名单（联调完成后务必按步骤 5 移除）：

```bash
cd /opt/dify/docker
printf 'SSRF_PROXY_ALLOW_PRIVATE_IPS=<YOUR_HOST_IP>/32\n' > envs/infrastructure/ssrf-proxy.env
docker compose up -d ssrf_proxy

# 从 api 容器经 ssrf_proxy 验证回调网关可达
docker exec docker-api-1 curl -sS -m 5 -x http://ssrf_proxy:3128 http://<YOUR_HOST_IP>:8080/healthz
```

期望返回 `{"status":"ok","service":"nebulaops-service-api","version":"0.1.0","ticket_count":2}`。

---

### 步骤 4：四大核心场景全链路实测与日志追踪

另开终端保持上述 `:8080` 服务运行，使用 `DocPipelineRunner`（`examples/python-service-api/src/nebulaops_api/doc_pipeline_client.py`）封装的 `nebulaops-api run-doc-pipeline` 命令依次实测 4 个典型工况（若工作流 `env.doc_webhook_url` 已指向实机地址，可省略 `--callback-url` 参数）：

#### 场景 1：Markdown 长文全量成功与 HMAC 签收（`blocking`）

```powershell
cd examples/python-service-api
$env:DIFY_BASE_URL = "https://your-dify-domain.example.com/v1"
$env:DIFY_DOC_PIPELINE_API_KEY = "app-YOUR_DOC_PIPELINE_API_KEY"

uv run nebulaops-api run-doc-pipeline `
  --file fixtures/nebulaops-q4-ops-sla-review.md `
  --callback-url "http://<YOUR_HOST_IP>:8080/webhooks/v1/dify-doc-callback" `
  --simulate-chunk-fail no `
  --simulate-webhook-error 0 `
  --mode blocking --json
```

实测输出关键指标：
- `workflow_result.data.status` 为 **`succeeded`**，耗时 `57.49s`、总消耗 `9,152` Tokens、`total_steps: 11`；
- `outputs.total_chunks == 6`、`outputs.failed_chunks == 0`；
- `outputs.delivery_result` 显示 `delivery_status: "delivered"`、`http_status: 201`，回调回执生成 `CBK-2026-0001`，`auth_mode: "hmac_sha256"`、`deduplicated: false`。

#### 场景 2：PDF 解析叠加第 5 节切片容错隔离（`blocking` + `continue-on-error`）

```powershell
uv run nebulaops-api run-doc-pipeline `
  --file fixtures/nebulaops-q4-ops-sla-review.pdf `
  --callback-url "http://<YOUR_HOST_IP>:8080/webhooks/v1/dify-doc-callback" `
  --simulate-chunk-fail yes `
  --simulate-webhook-error 0 `
  --mode blocking --json
```

实测输出与控制台追踪核验：
- 内部 `iter_prep` 在包含 `第 5 节` / `边界异常` 的分片抛出受控 `RuntimeError: Simulated chunk timeout on Section 5 boundary fixture`，被外层 `Iteration` 的 `continue-on-error` 隔离；
- 最终工作流运行状态为 **`partial-succeeded`**（`8,019` Tokens、`57.54s`），`total_chunks == 6`、`failed_chunks == 1`；
- 其余 5 个有效分片照常汇总至 `qwen4-max` 生成 `structured_report`，并将 `status: "partial_success"` 成功推送至后端生成 `CBK-2026-0002`（`HTTP 201`）。回到 Dify 控制台 **「日志 → 追踪」** 可直观看到 **`6个迭代，1个失败`** 与完整后续交付轨迹：

![Dify 控制台日志追踪面板：PDF 分片迭代 6 个迭代 1 个失败与 continue-on-error 局部容错](./assets/doc-pipeline-logs-iter-partial.png)

#### 场景 3：Webhook `503` 重试与 `Fail Branch` 降级保护（`streaming`）

```powershell
uv run nebulaops-api run-doc-pipeline `
  --file fixtures/nebulaops-q4-ops-sla-review.md `
  --callback-url "http://<YOUR_HOST_IP>:8080/webhooks/v1/dify-doc-callback" `
  --simulate-chunk-fail no `
  --simulate-webhook-error 503 `
  --mode streaming --json
```

实测输出与控制台追踪核验：
- `build_webhook_payload` 向目标 URL 附加 `?simulate_error=503`；接收端在 HMAC 鉴权通过后直接返回 `HTTP 503`，`webhook_http_node` 按配置重试 2 次均返回 `HTTPResponseCodeError` 后转入橙色 `fail-branch`；
- CLI 端收到 `63` 条 SSE 事件，`workflow_finished.data.status` 为 **`partial-succeeded`**（`exceptions_count: 3`、`7,560` Tokens、`40.65s`）；
- `outputs.delivery_result` 输出 `delivery_status: "degraded_saved_locally"`，同时 `outputs.structured_report` **完整保留 6/6 分片的全局 JSON 报告**：

![Dify 控制台日志追踪面板：Webhook 503 重试耗尽后触发 Fail Branch 降级保留主报告](./assets/doc-pipeline-logs-fail-branch.png)

#### 场景 4：HMAC 重放幂等性与回调记录查询

通过 `GET /webhooks/v1/callbacks` 检视后端落盘记录，并使用同一 `workflow_run_id` 与合法 `X-Nebula-Signature` 重复投递，验证防重机制：

```powershell
$pyReplay = @'
import hashlib, hmac, json, httpx

secret = b"YOUR_WEBHOOK_HMAC_SECRET"
base = "http://127.0.0.1:8080"
headers = {"X-Nebula-Webhook-Secret": "YOUR_WEBHOOK_HMAC_SECRET"}

with httpx.Client(timeout=15.0) as client:
    records = client.get(f"{base}/webhooks/v1/callbacks", headers=headers).json()
    print("当前已落盘回调条数:", records["total"])
    first = records["items"][-1]
    body = json.dumps({
        "workflow_run_id": first["workflow_run_id"],
        "task_id": first["task_id"],
        "document_name": first["document_name"],
        "status": first["status"],
        "total_chunks": first["total_chunks"],
        "failed_chunks": first["failed_chunks"],
        "report_summary": first["report_summary"],
        "structured_report": first.get("structured_report"),
    }, ensure_ascii=False).encode("utf-8")
    sig = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()
    replay = client.post(
        f"{base}/webhooks/v1/dify-doc-callback",
        content=body,
        headers={"Content-Type": "application/json", "X-Nebula-Signature": sig},
    )
    print("重放响应状态:", replay.status_code, "deduplicated:", replay.json()["deduplicated"])
'@
uv run python -c $pyReplay
```

实测结果：查询到 `CBK-2026-0001`（`6/0 succeeded`）与 `CBK-2026-0002`（`6/1 partial_success`）共 `2` 条记录（均由 `hmac_sha256` 签收）；重复投递相同 `workflow_run_id` 后返回 `HTTP 200` 且 `deduplicated: True`，总记录数保持 `2` 条不递增。

---

### 步骤 5：安全复原实验环境与工程校验

1. **立即回收 `ssrf_proxy` 临时白名单（必填步骤）**：停止本地 `:8080` 测试服务，在实验虚拟机移除 `envs/infrastructure/ssrf-proxy.env` 并复测恢复 `HTTP 403`：

```bash
cd /opt/dify/docker
rm -f envs/infrastructure/ssrf-proxy.env
docker compose up -d ssrf_proxy
docker exec docker-api-1 curl -sS -i -m 5 -x http://ssrf_proxy:3128 http://<YOUR_HOST_IP>:8080/healthz | head -n 5
# 期望输出包含：HTTP/1.1 403 Forbidden 与 X-Squid-Error: ERR_ACCESS_DENIED
```

2. **工程语法与单元测试说明**：在 `examples/python-service-api/` 下确认新增及修改的 Python 源码与测试模块均无语法与导入错误；需要执行全量离线 `MockTransport` / `TestClient` 单元测试套件时可按需运行 `uv run pytest`（当前快速交付流程已完成全部 21 个 `.py` 文件的 `py_compile` 静态编译核验及上述真机端到端实测，未额外执行 `pytest` 运行态命令）：

```powershell
cd examples/python-service-api
$pyFiles = Get-ChildItem -Path src, tests -Recurse -Filter "*.py" | ForEach-Object { $_.FullName }
uv run python -m py_compile @pyFiles
# 按需执行离线自动化单测套件：
# uv run pytest
```

---

## 4. 生产注意事项与常见排错

| 故障现象 / 报错 | 根因定位 | 实测解决策略 |
| :--- | :--- | :--- |
| `/v1/workflows/run` 报无权访问 `upload_file_id` 或 `/v1/files/upload` 报 `400` | Dify `/v1/files/upload` 强制从 `multipart/form-data` 读取 `user` 字段，且上传文件与当前 `EndUser` 绑定 | 确保 `POST /v1/files/upload` 的表单 `data={"user": user}` 与 `POST /v1/workflows/run` 的 JSON `"user": user` 使用完全一致的标识字符串 |
| 冷导入 `06-long-doc-extraction-workflow.yml` 后 Webhook 报 `HTTP 403` | 脱敏 DSL 导出时 `secret` 环境变量 `doc_webhook_secret` 自动置空，`build_webhook_payload` 以空串计算的 HMAC 与接收端密钥不匹配 | 导入工作流后，必须在「环境变量」面板重新填入与接收端 `NEBULAOPS_WEBHOOK_SECRET` 一致的共享密钥并重新「发布」生效 |
| 后端 `/webhooks/v1/*` 持续返回 `HTTP 503` | `auth.py` 强制实施 Fail-Closed 保护，当未配置 `NEBULAOPS_WEBHOOK_SECRET` 时拒绝开放无验签回调路由 | 在服务启动环境或 `.env` 中注入非空 `NEBULAOPS_WEBHOOK_SECRET` 后重启 Uvicorn |
| `Iteration` 开启并行后频繁被大模型平台限流 `429` | Dify 默认支持最多 `10` 路并行（`MAX_PARALLEL_LIMIT=10`），叠加内部节点重试会放大瞬时 QPS | 在迭代节点面板将 `parallel_nums` 下调为 `2~3`，并通过 `split_chunks_node` 合并控制单次最大分片数为 `6` 段左右 |
| `Iteration` 与内部 `LLM` 错误策略配置冲突或计数漏记 | 内部节点异常用 `default-value` 兜底时会返回正常状态，若未约定的降级哨兵被上游忽略则无法统计失败分片 | `Code` 节点强制异常走外层 `Iteration` 的 `continue-on-error`（输出空槽），`LLM` 节点内部用 `"status": "fallback"` 默认 JSON 兜底，由下游 `aggregate_chunks_node` 同时聚合两类信号 |
| 容器访问宿主机 Webhook 回调失败 | 私有化部署默认通过 `ssrf_proxy`（Squid）阻断内网私有 IP 段（`ERR_ACCESS_DENIED`） | 生产环境使用合规公网/集群域名或取消该内部服务的代理转发；本地调试仅允许临时写入精确 `/32` 白名单并在验收后立即清理 |
