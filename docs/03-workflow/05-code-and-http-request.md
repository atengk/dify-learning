---
title: Code 代码节点与 HTTP Request 外部接口联动
order: 5
prev:
  text: 循环（Loop）、迭代（Iteration）与列表并发控制
  link: /03-workflow/04-loop-and-iteration
next:
  text: difyctl 单节点调试、草稿测试与 DSL 版本管理
  link: /03-workflow/06-difyctl-debug-and-release
---

# Code 代码节点与 HTTP Request 外部接口联动

<div class="flex flex-wrap items-center gap-2 my-4">
  <VpBadge type="tip" text="沙箱与外联" />
  <VpBadge type="info" text="Dify v1.20.0 实测" />
  <VpBadge type="success" text="已发布" />
</div>

> **实机验证基线**：本文 `Python 3.14.4` 与 `Node.js v20.20.0` 沙箱运行时依赖探针、输出规模/深度/超时边界、`HTTP Request` 注入 **环境变量**（`secret`）对接公网 HTTPS，以及在 **本地实验环境** 完整复现 `ssrf_proxy` 默认拦截、临时白名单放行与安全恢复的全过程，均已在真实 **Dify Community v1.20.0** 容器环境实测通过；配套脱敏 **应用编排定义 (DSL)** 已归档至 `dsl/03-workflow/05-code-and-http-request-workflow.yml`。

---

## 一、应用场景与学习目标

实际企业自动化场景中，工作流很少停留在纯文本推理：`Code` 代码节点承担了字段清洗、摘要签名与复杂响应提取的确定性逻辑，而 `HTTP Request` 节点负责安全对接外部 SaaS Webhook 或企业内部微服务。把这两步直接交给模型提示词往往既耗费 Token 又极易产生格式幻觉；而在私有化部署中，一旦外部请求指向内部网络，还会立刻遭遇 `ssrf_proxy` 安全代理的拦截。

本文构建 **NebulaOps 安全外联与签名校验工作流（`dify-learning-s3-code-http`）**，达成 4 项核心实战目标：
1. 打通「Python 3 载荷规范化与 SHA-256 签名 → `HTTP Request` 注入密钥头 → JavaScript 响应解包与密钥掩码脱敏」全闭环；
2. 基于实测对比 `python3` 与 `javascript` 沙箱内置包、`seccomp` 拦截表现以及长度/深度/超时硬限额；
3. 掌握在 `HTTP Request` 中安全引用 `secret` 环境变量的同时，保证导出的 **应用编排定义 (DSL)** 在冷导入新工作区时仍可开箱直跑；
4. 实操复现 `ssrf_proxy` 拦截私有 IP 的真实报错、配置 `SSRF_PROXY_ALLOW_PRIVATE_IPS` 临时放行并在验收后恢复默认拒绝策略。

### 沙箱隔离与 SSRF 代理边界架构

```mermaid
flowchart LR
    ST["开始<br/>service_name · raw_payload · target_url"] --> PY["Code (Python 3.14.4)<br/>载荷清洗与 SHA-256 签名"]
    PY --> REQ["HTTP Request<br/>POST · 注入 env.external_api_secret"]

    subgraph SEC ["容器安全沙箱与出口代理边界"]
        SB["dify-sandbox:0.2.15<br/>chroot + seccomp + WORKER_TIMEOUT=15s"] -. 执行约束 .-> PY
        REQ --> PRX["ssrf_proxy (squid/6.13 :3128)<br/>dify_common.conf 默认拒绝 RFC1918 私网"]
        PRX -- "公网 HTTPS" --> PUB["https://httpbin.org/post<br/>200 OK · 返回 headers/json"]
        PRX -- "未加白私有 IP" --> BLK["403 ERR_ACCESS_DENIED<br/>blocked by SSRF protection"]
        PRX -- "白名单 SSRF_PROXY_ALLOW_PRIVATE_IPS" --> INT["私有测试端点 /webhook<br/>200 OK 验证后恢复拦截"]
    end

    PUB --> JS["Code (Node.js v20.20.0)<br/>校验回传摘要与密钥掩码"]
    INT -. 临时放行验收 .-> JS
    JS --> ED["结束<br/>http_status · digest_verified · masked_auth_header"]
```

---

## 二、核心原理解析：沙箱安全隔离与 SSRF 代理机制

### 2.1 Python 3 vs JavaScript 沙箱实测对照与限额边界

Dify 的 `Code` 节点通过独立容器 `langgenius/dify-sandbox:0.2.15` 执行用户脚本（由 `api` 容器通过 `CODE_EXECUTION_ENDPOINT=http://sandbox:8194` 调度），同时受 **容器内核级 `chroot` / `seccomp` 隔离** 与 **API 侧结构化输出限额（`CODE_MAX_*`）** 双重保护。

以下为同一台 Dify v1.20.0 实验实例实测与官方默认配置核对结果：

| 对比 / 约束维度 | `python3` 运行时 | `javascript` 运行时 | 配置键与实测表现 |
| :--- | :--- | :--- | :--- |
| **实测运行时版本** | **Python `3.14.4`** | **Node.js `v20.20.0`** | 探针 `sys.version` / `process.version` 实测返回 |
| **常用内置可用能力** | `json` / `hashlib` / `hmac` / `base64` / `re` / `datetime` / `math` / `csv` / `urllib.parse` | `Buffer`、`fetch`、`URL`、`require('crypto')` | 满足绝大部分清洗、加解密与正则解析需求 |
| **默认预置 / 缺失第三方库** | 含 `requests`、`httpx`、`jinja2`；**不含 `numpy`、`yaml`** | **不含 `axios`、`lodash`** | 未预装包触发 `ModuleNotFoundError` / `Cannot find module` |
| **受限路径与系统调用** | `open('/etc/passwd')` 因 `chroot` 报 `FileNotFoundError`；底层受限系统调用直接终止 | `require('fs')` 触发 **`error: operation not permitted`** | `seccomp` 拦截为**进程级强杀**，脚本内 `try/except` 无法捕获 |
| **字符串长度上限** | 最多 `400,000` 字符 | 同左 | `CODE_MAX_STRING_LENGTH=400000`；400,001 报错拒绝 |
| **数组元素上限** | 字符串 / 对象数组最多 `30` 项；数值数组最多 `1,000` 项 | 同左 | `CODE_MAX_STRING_ARRAY_LENGTH=30`；31 项报 `must be less than 30 elements` |
| **对象嵌套深度上限** | 最大 `5` 层 | 同左 | `CODE_MAX_DEPTH=5`；6 层嵌套报 `Depth limit 5 reached, object too deep.` |
| **单次执行超时上限** | 实际受 **`SANDBOX_WORKER_TIMEOUT=15` s** 约束 | 同左 | `sleep(6)` 成功完成；`sleep(16)` 被强制中止：`error: timeout / signal: killed` |

::: tip 扩展第三方包与超时调优提示
1. 在 `docker/volumes/sandbox/dependencies/python-requirements.txt` 中写入包名并重启 `sandbox` 容器可补充 Python 依赖；
2. 即使宿主 `volumes/sandbox/conf/config.yaml` 中写有 `worker_timeout: 5`，容器环境注入的 `SANDBOX_WORKER_TIMEOUT=15` 优先级更高；但遇到长数组或深度 JSON 返回时，最省心的工程做法是在 `Code` 节点内 `json.dumps()` / `JSON.stringify()` 压平为 `String` 再交给下游节点处理。
:::

### 2.2 `ssrf_proxy` 工作原理与放行规则优先级

Dify 的 `api`、`worker` 与 `sandbox` 默认共享内部隔离网段 `ssrf_proxy_network`，所有 `HTTP Request` 节点流量强制经由 `SSRF_PROXY_HTTP_URL=http://ssrf_proxy:3128` 转发。`ssrf_proxy` 本质是一个定制规则的 `ubuntu/squid:latest`（实测 `squid/6.13`）：
1. `squid-common.conf` 定义 `to_private_networks` ACL，覆盖全部 RFC1918 私有网段（`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16`）、环回地址（`127.0.0.0/8`）、链路本地（`169.254.0.0/16`）与 IPv6 保留段；
2. 容器启动脚本 `/docker-entrypoint-mount.sh` 会读取环境变量 `SSRF_PROXY_ALLOW_PRIVATE_IPS`（按 CIDR 切分）与 `SSRF_PROXY_ALLOW_PRIVATE_DOMAINS`，写入 `/etc/squid/dify_allow_private.conf`；
3. `squid.conf` 的规则顺序是 **先 `include /etc/squid/dify_allow_private.conf`，再执行 `http_access deny to_private_networks`**。只要目标 IP 未命中白名单，即使配置了重试策略也会被代理直接以 `403 ERR_ACCESS_DENIED` 拒绝。

---

## 三、分步实战：构建安全外联工作流与 SSRF 排错闭环

完整工作流由 5 个节点串联组成，画布与单次成功运行状态如下：

![Python/JS Code 与 HTTPS 外联工作流画布全览](./assets/workflow-code-http-canvas.png)

### 步骤 1：创建应用与「冷导入兼容」的密钥环境变量

1. 在 Dify 控制台创建 **工作流（Workflow）** `dify-learning-s3-code-http`（或直接导入 `dsl/03-workflow/05-code-and-http-request-workflow.yml`）。
2. 新建环境变量 `external_api_secret`（类型 `secret`）。可通过控制台右上角 **环境变量** 填入测试密钥，或通过 `difyctl` 写入（切勿把真实密钥写进仓库文件）：

```powershell
# 查看环境变量 ID 并设置演示用 secret（仅存在本地实例草稿/运行态，导出 DSL 时会自动剥离为空字符串）
difyctl get console_app env --app-id "<你的应用_ID>" --json
```

::: warning 为什么本例通过 HEADERS 注入密钥而非使用节点内置 Auth？
核对 Dify `Executor` 源码与单元测试可知：若配置 `authorization.type: api-key` 并绑定 <code v-pre>{{#env.external_api_secret#}}</code>，当他人冷导入已脱敏的 DSL（`value: ''`）且未先补填密钥直接试跑时，`Executor` 会立刻抛出 `AuthorizationConfigError: API key is required`。本课改用 `headers` 行内注入 <code v-pre>X-Api-Key: {{#env.external_api_secret#}}</code>，既能在填好密钥时完整透传鉴权头，也能保证冷导入后**开箱直接跑通测试链路**。
:::

3. 在 `开始` 节点设置 `service_name`、`raw_payload`（待清洗 JSON）、`target_url`（默认 `https://httpbin.org/post`）与 `nonce`（防重放随机串）。把 `target_url` 设为输入参数，便于同一份编排定义无缝切换公网测试端点与私有网段目标验证 SSRF。

### 步骤 2：Python 3 载荷清洗与 SHA-256 摘要构造（`prep_code`）

`prep_code` 选择 `PYTHON3`，对嵌套 JSON 字段执行递归去首尾空格、折叠多余空白符并按键排序序列化，随后利用标准库 `hashlib` 计算不可篡改的请求体 SHA-256 摘要：

```python
import hashlib
import json
import re


def clean_val(v):
    if isinstance(v, str):
        return re.sub(r"\s+", " ", v.strip())
    if isinstance(v, dict):
        return {str(k).strip(): clean_val(val) for k, val in sorted(v.items())}
    if isinstance(v, list):
        return [clean_val(i) for i in v]
    return v


def main(service_name: str, raw_payload: str, nonce: str) -> dict:
    clean_service = re.sub(r"[^a-zA-Z0-9_-]", "-", (service_name or "").strip().lower())
    parsed = json.loads(raw_payload) if (raw_payload or "").strip().startswith("{") else {"raw": str(raw_payload)}
    normalized = clean_val(parsed)
    envelope = {"service": clean_service, "nonce": (nonce or "").strip(), "data": normalized}
    canonical_json = json.dumps(envelope, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    digest = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
    return {
        "sanitized_service": clean_service,
        "payload_json": canonical_json,
        "payload_sha256": digest,
        "signature": f"sha256={digest[:16]}:{(nonce or '').strip()}",
    }
```

![Python 3 代码节点输入输出参数与编辑面板](./assets/workflow-code-sandbox-config.png)

### 步骤 3：配置 HTTP Request 外联与 JavaScript 响应解包（`http_webhook` → `extract_code`）

1. 在 `安全外联 HTTPS 请求`（`http-request`）中配置 `POST` 与 <code v-pre>{{#start_node.target_url#}}</code>，按行填好 `HEADERS` 与 `BODY (JSON)`，并开启 **验证 SSL 证书**、超时 `connect: 5 / read: 15 / write: 10` 及失败重试 `2` 次：

![HTTP Request 节点请求头环境变量引用与 JSON 体配置](./assets/workflow-http-request-config.png)

2. 下游 `响应提取与密钥脱敏 (JS)`（`javascript`）接收 `status_code`、`body` 与 `expected_sha256`，核对对端回传的 `X-Payload-SHA256` 是否与上游摘要一致（返回 `matched` / `unverified`），并对回显的 `X-Api-Key` 做前 3 后 4 掩码处理后再输出至下游：

```javascript
function maskSecret(val) {
  if (!val) return "empty-secret-placeholder";
  const s = String(val);
  if (s.length <= 6) return "***";
  return s.slice(0, 3) + "***" + s.slice(-4);
}

function main({ status_code, body, expected_sha256 }) {
  let parsed = {};
  try {
    parsed = body ? JSON.parse(body) : {};
  } catch (e) {
    parsed = { raw_text: String(body || "").slice(0, 300) };
  }
  const headers = parsed.headers || {};
  const echoedKey = headers["X-Api-Key"] || headers["x-api-key"] || "";
  const echoedSha = headers["X-Payload-Sha256"] || headers["X-Payload-SHA256"] || headers["x-payload-sha256"] || "";
  const echoedJson = parsed.json || parsed;
  const digestVerified = echoedSha && echoedSha === expected_sha256 ? "matched" : "unverified";
  return {
    service: (echoedJson && echoedJson.service) ? String(echoedJson.service) : "unknown",
    digest_verified: digestVerified,
    masked_api_key: maskSecret(echoedKey),
    summary: JSON.stringify({ http_status: status_code, digest_verified: digestVerified, masked_api_key: maskSecret(echoedKey), echoed_data: echoedJson }),
  };
}
```

3. 执行全图运行测试后，分别对照以下两种鉴权状态实测结果：
   - **冷导入未填 `secret` 基线（开箱即跑）**：`http_status: 200`、`digest_verified: "matched"`、`masked_auth_header: "empty-secret-placeholder"`；
   - **已填入测试 `secret` 实跑追踪**：`prep_code`（`315.9 ms`）→ `http_webhook`（`921.9 ms`）→ `extract_code`（`427.2 ms`），精确回显 `digest_verified: "matched"` 与脱敏掩码 `"nb-***9527"`：

![公网 HTTPS 全链路执行追踪与掩码结果输出](./assets/workflow-http-run-trace.png)

### 步骤 4：复现 `ssrf_proxy` 私有网络拦截、白名单临时放行与安全恢复

下面在 **本地实验环境** 使用临时内部容器网桥回显服务（`http://172.20.0.1:18080/webhook`），完整走通「默认拒绝 → 白名单放行验证 → 恢复默认拦截」闭环：

1. **复现默认 SSRF 拦截**：直接将 `target_url` 改为内网端点运行工作流，尽管节点配置了 `2` 次失败重试，仍被 `ssrf_proxy` 直接拒绝（`squid/6.13` 返回 `403 ERR_ACCESS_DENIED`），控制台捕获精准报错：

![ssrf_proxy 默认拦截私有网络目标的追踪错误现场](./assets/workflow-ssrf-block-trace.png)

2. **配置临时白名单放行验证**：在 Dify `docker-compose.yaml` 中，`ssrf_proxy` 服务挂载了可选环境文件 `./envs/infrastructure/ssrf-proxy.env`（优先级高于 `.defaults`）。通过最小化 CIDR 精确放行指定目标并重建代理容器：

```bash
# 在本地实验环境 /opt/dify/docker 下追加精确 CIDR 白名单（切勿直接放通 0.0.0.0/0 或过宽网段）
cd /opt/dify/docker
printf 'SSRF_PROXY_ALLOW_PRIVATE_IPS=172.20.0.1/32\n' > envs/infrastructure/ssrf-proxy.env
docker compose up -d ssrf_proxy

# 检查容器内自动生成的 /etc/squid/dify_allow_private.conf 已出现 acl dify_allowed_private_networks 规则
docker exec docker-ssrf_proxy-1 cat /etc/squid/dify_allow_private.conf
```

此时重新运行同一份 `target_url=http://172.20.0.1:18080/webhook` 请求，实测返回 **`status: "ended"`、`http_status: 200`、`digest_verified: "matched"`、`masked_auth_header: "nb-***9527"`**。

3. **验收后立即恢复默认安全策略（关键步骤）**：移除临时白名单文件并重建 `ssrf_proxy`，验证 `/etc/squid/dify_allow_private.conf` 恢复为空白注解状态，同时再试跑一次内部地址确认 `blocked by SSRF protection` 拦截已重新生效：

```bash
cd /opt/dify/docker
rm -f envs/infrastructure/ssrf-proxy.env
docker compose up -d ssrf_proxy
docker exec docker-ssrf_proxy-1 cat /etc/squid/dify_allow_private.conf
```

### 步骤 5：导出脱敏 DSL 与校验复核

发布应用并通过 `difyctl export console_app dsl` 导出至 `dsl/03-workflow/05-code-and-http-request-workflow.yml` 后，经实检确认 `external_api_secret` 的 `value` 字段已自动剥离为 `''`，且 `difyctl check console_app dsl` 返回 `valid: true`、`issues: []`。

---

## 四、生产注意事项与常见排错

1. **沙箱 `seccomp` 拦截表现为 `operation not permitted`，无法通过异常捕获兜底**：
   在 `Code` 节点内调用 `require('fs')`、直接创建原始套接字或触发未放行的系统调用时，内核级 `seccomp` 会直接终止进程并上抛 `error: operation not permitted`。请勿在沙箱中尝试本地文件持久化或系统命令行探测，外部 I/O 一律交由 `HTTP Request` 或工具节点执行。
2. **返回数据过大或嵌套过深会触发 `CodeNode` 输出校验失败**：
   若需要返回超过 5 层嵌套的 JSON 对象或超过 30 个元素的字符串/对象列表给下游处理，请先在 `Code` 内部使用 `json.dumps()` 序列化为单字段字符串输出（上限 40 万字符）。
3. **冷导入含 `secret` 的 DSL 慎用强制 Auth 模式**：
   如前文源码验证，对非公开复现的团队分享模版，若非必须使用标准 Bearer 自动组装，优先通过自定义 Header 引用 <code v-pre>{{#env.xxx#}}</code> 并配合下游缺失判空，避免他人导入后未填密钥即直接运行报错。
4. **私有化调用内部服务遵循最小权限白名单**：
   禁止为了图省事把整个局域网大网段写入 `SSRF_PROXY_ALLOW_PRIVATE_IPS`；生产应使用精确主机 `/32` 或特定业务子网（如 `172.20.x.x/32`）或 `SSRF_PROXY_ALLOW_PRIVATE_DOMAINS`，并在 Nginx / 网关层叠加服务间鉴权校验。

---

## 五、本课配套产物清单

- **可导入脱敏应用编排定义 (DSL)**：`dsl/03-workflow/05-code-and-http-request-workflow.yml`（冷导入免密钥即可跑通公网 `https://httpbin.org/post` 验证链路，填入 `external_api_secret` 后自动开启全量请求头密钥注入）；
- **下一步学习**：至此 Stage 3 核心能力模块已接近尾声。继续前往 [Stage 4 导读](/04-agent-and-tools/)，或按阶段计划完成末篇 `difyctl 单节点调试、草稿测试与 DSL 版本管理（Stage 3-06）`。
