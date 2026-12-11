---
title: 【项目实战一】企业私有知识库智能客服系统
description: 基于 Dify v1.20.0 实测交付业务级智能客服系统：融合应用级关键词内容审查规则、NebulaOps 多知识库混合检索与 Rerank、防重复人工转接回调、鉴权限流 BFF 网关与“人工接管暂停 AI / 结单交回 AI”双栏坐席工作台。
order: 5
prev:
  text: Dify 版本升级、数据备份恢复与 difyctl CI/CD 迁移
  link: /05-production-and-projects/04-upgrade-backup-and-cicd
next:
  text: 【项目实战二】自动化长文档解析与结构化提取流水线
  link: /05-production-and-projects/06-long-document-extraction-pipeline
---

# 【项目实战一】企业私有知识库智能客服系统

<div class="flex flex-wrap items-center gap-2 my-4">
  <VpBadge type="tip" text="项目实战一" />
  <VpBadge type="info" text="Dify v1.20.0 实测" />
  <VpBadge type="success" text="已发布" />
</div>

> **实机验证基线**：本篇实战围绕独立工程 `examples/project-kb-support/`（`:8082`）与归档 **应用编排定义 (`DSL`)** `dsl/05-projects/05-kb-support-chatflow.yml` 展开；所有 **内容审查规则 (`Content Moderation`)** 行为、多知识库检索命中、人工转接回调与接管状态机均基于 **本地实验环境 (`Local Lab Environment`)**（Dify Community `v1.20.0` + `difyctl v1.20.0`）实机联调通过，全部模型与服务凭据已脱敏为占位符。

---

## 1. 应用场景与业务级架构

在 [第 1 篇：Service API 与流式 SSE 后端集成实战](./01-service-api-and-sse.md) 中，我们通过 `examples/python-service-api/` 与 `examples/ts-chatflow-web/` 打通了标准协议级 **前端鉴权代理层 (`BFF Proxy`)**，解决了不在浏览器暴露 `app-*` 密钥的底层问题。但在真实企业对外客服场景下，仅有协议转发远远不够，生产系统还必须应对四项核心业务挑战：

1. **防刷与访客级配额管控**：公开客服入口需要校验终端访客会话令牌，并按访客 ID 实施滑动窗口限流（触发返回 `HTTP 429` 与 `Retry-After`），防止恶意高频刷爆后端模型配额；
2. **输入与输出双层合规护栏**：高危敏感提问应在进入模型与知识库检索前被实时阻断（零 Token 消耗），同时模型输出也需经过脱敏校验防止内部凭据或违禁词外泄；
3. **跨库精确路由与低置信度自动兜底**：不同咨询（产品报价、现行运维规范、售后故障 FAQ）需精准命中对应 **知识库 (`Dataset`)** 并过滤历史废止文档；当知识库未命中权威片段或客户显式要求转人工时，应自动触发转接；
4. **人工坐席接管互斥状态机**：工单转入人工坐席后，同一会话后续追问绝不能继续让 AI 抢答，必须由网关拦截并同步至人工坐席线程，直到坐席确认结单后才无缝交回 AI **对话流 (`Chatflow`)**。

依据 [ADR-0005](../adr/0005-phase-c5-project-boundaries-and-guardrails.md)，我们将本项目独立沉淀于 `examples/project-kb-support/`，形成如下端到端闭环架构：

```mermaid
flowchart LR
  Visitor["终端访客门户<br/>(左栏 · X-Visitor-Token + X-Visitor-Id)"] -->|"POST /bff/support/chat"| BFF["业务级客服 BFF 网关 (:8082)<br/>1. 常时间令牌校验 (503/401/403)<br/>2. 滑动窗口限流 (429)"]
  BFF -->|"open / claimed 人工接管期"| Takeover["记录访客补充消息<br/>返回 human_takeover 提示<br/>(零上游 AI 抢答)"]
  BFF -->|"ai 模式 (Bearer app-* 仅服务端持有)"| Mod["Dify 原生内容审查<br/>(keywords 输入直截 · 0 Token)"]
  Mod -->|"合规通过"| Cls["Question Classifier<br/>产品 / 运维 / FAQ / 转人工"]
  Cls -->|"三路知识库检索 + gte-rerank-v2"| Gate{"命中有效片段?"}
  Gate -- "是" --> Ans["qwen3.8-flash 问答 -> Code 输出脱敏检查 -> Answer"]
  Cls -- "明确转人工" --> Dedup{"会话变量 handoff_triggered?"}
  Gate -- "否 (低置信兜底)" --> Dedup
  Dedup -- "true (防重入)" --> DupAns["返回既有工单号 HTK-2026-xxxx"]
  Dedup -- "false" --> Http["HTTP Request (X-Handoff-Secret)<br/>重试 2 次 + Fail Branch 降级"]
  Http -->|"POST /api/handoff/tickets"| Desk["人工坐席工作台 (右栏)<br/>认领 -> 人工回复 -> 结单交回 AI"]
```

人工接管与 AI 恢复之间的状态流转遵循严格的互斥状态机：

```mermaid
stateDiagram-v2
  [*] --> AI_Active: 新会话初始化
  AI_Active --> Handoff_Open: Dify HTTP Request 回调建单<br/>(handoff_triggered=true)
  Handoff_Open --> Handoff_Claimed: 坐席点击「认领接管」<br/>(AI 持续暂停转发)
  Handoff_Open --> Handoff_Open: 访客追问 -> 网关拦截追加至工单线程
  Handoff_Claimed --> Handoff_Claimed: 坐席回复 / 访客补充 -> 线程同步
  Handoff_Claimed --> AI_Active: 坐席点击「结单交回 AI」<br/>(status=resolved)
  Handoff_Open --> AI_Active: 坐席直接回复并结单 (resolve=true)
```

---

## 2. 核心原理解析

### 2.1 内容审查规则 (`Content Moderation`) 机制与源码实测边界

查阅本地 Dify `v1.20.0` `SensitiveWordAvoidanceConfigManager`、`KeywordsModeration` 与 `ApiModeration` 源码，应用级 **内容审查规则 (`Content Moderation`)** 提供了两类在自部署环境最常使用的模式：

| 对比维度 | 内置关键词模式 (`keywords`) — **本篇主线** | 外部扩展接口模式 (`api`) |
| :--- | :--- | :--- |
| **规则载体与上限** | 内联声明于 `features.sensitive_word_avoidance.config`，最多 `100` 行词条（总长 ≤ `10000` 字符），预设回复限 `100` 字符以内 | 绑定工作区配置的 `APIBasedExtension`（实现 `app.moderation.input` 与 `app.moderation.output` 扩展点） |
| **处置动作能力** | 仅支持 `ModerationAction.DIRECT_OUTPUT`（命中即中断并直接返回预设安全话术） | 支持 `direct_output` 阻断，也支持 `overridden`（对脱敏替换后的文本继续送入模型） |
| **DSL 冷导入可移植性** | **零外部 UUID 依赖**，`difyctl import` 后即开即用 | 依赖工作区专属 `api_based_extension_id` UUID，跨环境导入须先建扩展再重绑定 |

> [!WARNING] Dify `v1.20.0` 源码实测避坑：不要同时启用 `keywords` 的输入与输出审查
> 在本次实机验证中我们发现，当 `Chatflow` 同时开启 `inputs_config.enabled: true` 与 `outputs_config.enabled: true` 时，`InputModeration` 命中所推送的 `QueueTextChunkEvent` 会进入 `OutputModeration.append_new_token` 缓冲区等待凑满 `MODERATION_BUFFER_SIZE`（默认 `300` 字符，见 `configs/feature/__init__.py`）；而 `QueueStopEvent(StopBy.INPUT_MODERATION)` 结束分支并未刷新输出审查缓存，导致 `preset_response`（限制 ≤ `100` 字符）被静默吞掉、流式只吐出 `message_end` 空答复！
>
> **工程解法**：将原生 `sensitive_word_avoidance` 设为 **`inputs_config.enabled: true` + `outputs_config.enabled: false`**（入口零 Token 硬阻断并完整吐出提示），同时在下游 `LLM` 与 `Answer` 之间串联一个确定性 `Code` 节点（`输出合规脱敏检查`），对高危泄漏词或 `sk-*` 密钥片段执行实时正则掩码兜底。

### 2.2 多知识库意图路由、Metadata 过滤与低置信转接

`dify-learning-s5-kb-support` 复用了 Stage 2 `examples/rag-corpus/` 构建的四库中三组权威语料，全部采用 `text-embedding-v4` 混合检索叠加 `gte-rerank-v2` 精排：
- **产品规格与报价库（`dify-learning-s2-kb-product`）**：`score_threshold: 0.25`、`top_k: 4`；
- **现行运维规范库（`dify-learning-s2-kb-ops`）**：`score_threshold: 0.20`，强制配置手动 Metadata 过滤 `status is active AND effective_year ≥ 2025`，硬隔离同一知识库内已废止的 `v2.0` 旧规；
- **售后故障 FAQ 库（`dify-learning-s2-kb-support`）**：`score_threshold: 0.25`、`top_k: 4`。

三路召回结果经 `Variable Aggregator` 汇聚为 `array[object]` 后，交由轻量门控 `Code` 节点统计命中片段数 `chunk_count`：当用户提问超出 NebulaOps 官方业务域且均低于阈值（`chunk_count == 0`）时，不再强行让 LLM 编造，而是自动路由至人工转接分支实现低置信兜底。

### 2.3 `assigner` v2 防重入与业务级 `BFF Proxy` 双端幂等

- **Dify 图内防重复**：利用两个 **会话变量 (`Conversation Variable`)** `handoff_triggered`（初始 `'false'`）与 `handoff_ticket_id`（初始 `''`）。回调创建工单成功后通过 `assigner`（`version: '2'`）更新状态；**注意**：核验 Dify 运行期校验规则，当 `input_type` 为 `variable` 时，操作符必须使用 `over-write` 而非 `set`（`set` 仅接受 `constant` 常量），否则运行期会直接报错 `Input type variable is not supported for operation set`。
- **后端状态机与兜底幂等**：`examples/project-kb-support/` 在 `HandoffStore` 维护 `_active_by_conversation` 索引，即便极端情况下收到同一活跃会话的重复回调，也会幂等返回既有未结单工单（`HTTP 200`, `deduplicated: true`）；同时结合 `SlidingWindowRateLimiter` 对访客按窗口计数并在接管期内短路绕开上游 `DifySupportClient`。

---

## 3. 分步实战操练

### 步骤 1：核验复用 `rag-corpus` 隔离知识库

若工作区尚未初始化 NebulaOps 知识库，先在 `examples/rag-corpus/` 完成幂等建库，随后通过 `difyctl` 查出三个数据集的真实 UUID：

```powershell
# 1. 若尚未导入语料，先执行幂等建库（已建库可跳过）
cd examples/rag-corpus
uv sync
uv run rag-corpus seed

# 2. 获取三个核心知识库的 UUID 与可用文档数
difyctl get knowledge_base --json
```

确认 `dify-learning-s2-kb-product`、`dify-learning-s2-kb-ops`（含 `2` 篇文档区分 `active`/`deprecated`）与 `dify-learning-s2-kb-support` 的 `usable` 均为 `true`。

---

### 步骤 2：导入 `05-kb-support-chatflow.yml` 并完成冷导入重绑定

仓库归档路径 `dsl/05-projects/05-kb-support-chatflow.yml` 已剥离全部真实数据集 ID 与 `handoff_secret`。**冷导入前必须完成以下 3 项环境重绑定**：

1. **替换 3 处知识库占位 UUID**：将文件中 `00000000-0000-0000-0000-000000000001`（产品库）、`00000000-0000-0000-0000-000000000002`（运维规范库）与 `00000000-0000-0000-0000-000000000003`（售后 FAQ 库）替换为步骤 1 查得的真实 UUID；
2. **填入人工转接回调地址与密钥**：将环境变量 `handoff_callback_url` 设为 Dify 容器可达的客服网关地址（如 `http://<YOUR_HOST_IP>:8082/api/handoff/tickets`），并将 `secret` 类型环境变量 `handoff_secret` 设为与后端一致的共享密钥（如 `YOUR_HANDOFF_SECRET`）；
3. **检查、导入、发布并开启 `Service API`**：

```powershell
# 1. 静态预检替换后的 DSL（确保无节点或语法错误）
$dsl = [System.IO.File]::ReadAllText(
  "$PWD\dsl\05-projects\05-kb-support-chatflow.yml",
  [System.Text.UTF8Encoding]::new($false)
)
@{ yaml_content = $dsl } | ConvertTo-Json -Compress |
  difyctl check console_app dsl --input "@-" --json

# 2. 导入创建 Chatflow（记录返回的 app_id）
@{ mode = "yaml-content"; yaml_content = $dsl } | ConvertTo-Json -Compress |
  difyctl import console_app dsl --input "@-" --json

# 3. 发布草稿版本并开启后端 Service API
difyctl publish console_app --app-id "<SUPPORT_APP_ID>" --marked-name "v1" --json
difyctl set service_api --app-id "<SUPPORT_APP_ID>" --enabled --json
```

打开 Dify 控制台进入 `dify-learning-s5-kb-support` 的 **「编排」** 与 **「功能 → 内容审查」**，可以看到完整四路意图分类、三知识库混合检索、输出脱敏节点与防重入转接拓扑，以及关键词审查配置：

![Dify 控制台 dify-learning-s5-kb-support 完整 Chatflow 编排画布](./assets/kb-support-chatflow-canvas.png)

![Dify Chatflow 应用级内容审查设置（关键词模式 + 审查输入内容）](./assets/kb-support-moderation-feature.png)

随后在应用侧边栏 **「访问入口 → 后端服务 API → API 密钥」** 创建一把 `app-*` 密钥（仅填入下一步服务端环境变量）。

---

### 步骤 3：配置并启动 `examples/project-kb-support/` 与临时 `ssrf_proxy` 放行

1. 在宿主机进入隔离工程安装依赖并注入内存凭据启动服务（监听 `0.0.0.0:8082` 以便实验虚拟机回连）：

```powershell
cd examples/project-kb-support
uv sync
Copy-Item .env.example .env

$env:KB_SUPPORT_VISITOR_TOKEN = "YOUR_VISITOR_TOKEN"
$env:KB_SUPPORT_HANDOFF_SECRET = "YOUR_HANDOFF_SECRET"
$env:KB_SUPPORT_AGENT_TOKEN = "YOUR_AGENT_TOKEN"
$env:DIFY_BASE_URL = "https://your-dify-domain.example.com/v1"
$env:DIFY_SUPPORT_API_KEY = "app-YOUR_KB_SUPPORT_API_KEY"

uv run kb-support serve --host 0.0.0.0 --port 8082
```

2. 在 **本地实验环境** 为 `ssrf_proxy` 配置精确 `/32` 宿主机白名单使 Dify `HTTP Request` 节点可访问 `:8082`（联调完成后务必按第 5 步移除）：

```bash
cd /opt/dify/docker
printf 'SSRF_PROXY_ALLOW_PRIVATE_IPS=<YOUR_HOST_IP>/32\n' > envs/infrastructure/ssrf-proxy.env
docker compose up -d ssrf_proxy

# 从 api 容器经 ssrf_proxy 验证端口可达
docker exec docker-api-1 curl -sS -m 5 -x http://ssrf_proxy:3128 http://<YOUR_HOST_IP>:8082/healthz
```

---

### 步骤 4：双栏工作台全链路实测（护栏、检索、转接与人工接管）

浏览器打开 `http://127.0.0.1:8082/`，在顶栏填入访客 ID（如 `visitor-demo-01`）、`X-Visitor-Token` 与 `X-Agent-Token` 后点击 **「应用凭据」**（凭据以密码掩码形态暂存当前标签页 `sessionStorage`）：

1. **知识库混合检索验证**：点击 **「故障 FAQ (ERR-5038)」**，BFF 以 SSE 流式透传并返回 `NebulaOps` 排查步骤及引用标签 `dify-learning-s2-kb-support · support-faq.md`，同时顶栏显示限流余量递减为 `11 / 12`；
2. **内容审查拦截验证**：点击 **「敏感词护栏测试」**（提问含 `绕过审批`、`删除全库`），`INPUT_MODERATION` 立即拦截并返回预设提示（耗时 `0.06s`、Token 消耗 `0`）；
3. **触发人工转接回调**：点击 **「触发转接人工坐席」**，Dify 分类至 `cls_handoff`，经 `HTTP Request`（携带 `X-Handoff-Secret`）创建工单 `HTK-2026-0001`；左栏顶部自动切换为黄色 **`模式：人工坐席接管中`**，右栏队列出现工单卡片；
4. **验证 AI 暂停抢答与坐席接管回复**：在右栏点击 **「认领接管」** 后，回到左栏继续发送补充消息“*另外我的华东集群网关需要把读取超时调整至 300s*”。BFF 检测到活跃工单后直接拦截并提示 **`AI 已暂停应答`**，不向上游 Dify 发起请求；随后坐席在右栏回复调优结果，双栏界面实时同步呈现完整接管线程：

![NebulaOps 智能客服双栏工作台实测截图：左栏人工接管拦截 AI 抢答与坐席消息同步，右栏工单认领处理](./assets/kb-support-dual-workbench.png)

5. **结单交回 AI 与防重转接校验**：点击右栏绿色按钮 **「结单交回 AI」** 将 `HTK-2026-0001` 置为 `resolved` 后，左栏再发送正常运维提问即可恢复由 Dify Chatflow 应答；若在同一会话再次要求转人工，图内 `handoff_triggered == 'true'` 将直接返回既有工单号，不再重复向后端刷单。

---

### 步骤 5：控制台日志核验与实验环境安全复原

1. 回到 Dify 控制台进入 `dify-learning-s5-kb-support` 的 **「日志」** 页面，点开该访客会话抽屉即可核验 `ERR-5038` 引用归属（`2,376` Tokens）、敏感词拦截（`0.06` 秒 / `0` Tokens）以及转人工回执记录（`997` Tokens）：

![Dify 控制台日志面板核验智能客服多轮问答、内容审查零消耗拦截与转接轨迹](./assets/kb-support-dify-logs.png)

2. **安全复原 `ssrf_proxy`（必填步骤）**：联调结束后立即删除临时白名单并确认回到默认私网拒收状态（`HTTP/1.1 403 Forbidden`）：

```bash
cd /opt/dify/docker
rm -f envs/infrastructure/ssrf-proxy.env
docker compose up -d ssrf_proxy
docker exec docker-api-1 curl -sS -i -m 5 -x http://ssrf_proxy:3128 http://<YOUR_HOST_IP>:8082/healthz | head -n 5
```

3. **工程语法与契约测试核验**：在 `examples/project-kb-support/` 下执行语法校验，并可按需运行内置的 `FastAPI TestClient` + `httpx.MockTransport` 离线契约测试 suite（当前轻量验收流程已完成 `py_compile` 全量源码与测试文件编译检查及上述真机端到端实测，未额外执行 `pytest` 运行态命令）：

```powershell
cd examples/project-kb-support
uv run python -m py_compile src/kb_support/app.py src/kb_support/auth.py src/kb_support/cli.py src/kb_support/config.py src/kb_support/models.py src/kb_support/proxy_client.py src/kb_support/rate_limit.py src/kb_support/store.py src/kb_support/routers/handoff.py src/kb_support/routers/support.py tests/test_kb_support.py
# 需要运行完整离线单元测试套件时执行：
# uv run pytest
```

---

## 4. 生产注意事项与常见排错

| 故障现象 / 报错 | 根因定位 | 实测解决策略 |
| :--- | :--- | :--- |
| 命中入口关键词审查后前端只收到 `message_end`，回复内容为空字符串 `""` | Dify `v1.20.0` 同时开启 `outputs_config` 时，入口拦截文本短于 `MODERATION_BUFFER_SIZE=300` 会滞留输出缓冲区且 `INPUT_MODERATION` 停止事件未刷新该缓存 | 关闭原生 `outputs_config.enabled`（仅用原生 `inputs_config` 入口拦截），并在 `LLM` 下游串联确定性 `Code` 节点执行输出脱敏 |
| 导入后运行转接回调报 `Input type variable is not supported for operation set` | `assigner` v2 节点写入动态上游变量时错误配置了 `operation: set` | `input_type: variable` 必须改为 `operation: over-write`，仅 `constant` 常量赋值使用 `set` |
| 冷导入 `05-kb-support-chatflow.yml` 后检索节点报错或无召回 | DSL 中三处 `dataset_ids` 为脱敏占位 UUID（`00000000-...-0001..0003`），且导入时 `secret` 环境变量被清为空串 | 导入后在工作流画布重绑当前工作区的 3 个数据集，并重新填入 `handoff_callback_url` 与 `handoff_secret` |
| Dify `HTTP Request` 转接报错 `blocked by SSRF protection` | 私有化默认 `ssrf_proxy`（Squid）禁止容器访问 RFC1918 内网与宿主机回环地址 | 联调期间在实验机配置 `SSRF_PROXY_ALLOW_PRIVATE_IPS=<HOST_IP>/32`；正式生产应通过内网服务网关域名或同集群独立 Service 路由 |
| 访客浏览器请求 `/bff/support/chat` 连续返回 `503` 或 `429` | `503` 为服务端未配置 `KB_SUPPORT_VISITOR_TOKEN` 或 `DIFY_SUPPORT_API_KEY`（fail-closed 保护）；`429` 为命中单访客滑动窗口限流 | 检查后端 `.env` 是否已注入对应凭据；调试高频测试可调大 `KB_SUPPORT_RATE_LIMIT_MAX_REQUESTS` 或等待 `Retry-After` 秒数后重试 |
