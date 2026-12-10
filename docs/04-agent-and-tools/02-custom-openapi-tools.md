---
title: 内置工具与自定义 OpenAPI（Swagger）工具实战
description: 基于 Dify v1.20.0 实测打通内置 time 工具组合、OpenAPI 3.1 Schema 解析约束、Header/Query 双鉴权对照、ssrf_proxy /32 精准放行与安全复原，以及 NebulaOps 多步工单智能体全链路闭环。
order: 2
prev:
  text: Agent 推理策略深度拆解（Function Calling vs ReAct）
  link: /04-agent-and-tools/01-agent-reasoning-strategies
next:
  text: Dify 1.x 插件生态架构与凭证治理
  link: /04-agent-and-tools/03-plugin-architecture-and-credentials
---

# 内置工具与自定义 OpenAPI（Swagger）工具实战

当智能体从「纯问答检索」迈向「真实业务系统集成」时，单靠时间、代码计算器等内置工具远远不够——我们往往需要将企业现有的运维平台、工单系统或内部审批微服务接入 Dify。Dify 提供了一条零插件开发成本的标准化接入路径：**「集成 → 工具 → Swagger API 作为工具」**，只要业务后端暴露合规的 OpenAPI / Swagger Schema，即可瞬间变成可由大模型调度或工作流直接调用的工具节点。

本文将继续围绕 **星云智算（NebulaOps）** SRE 值班场景，联合免配置的内置 `time` 工具与前序独立工程 `examples/python-service-api/` 提供的 OpenAPI 3.1 REST 后端，完成：
1. 在实验主机完整走通 **`ssrf_proxy` 默认拒绝 → `/32` 宿主机白名单放行 → 验收后安全复原** 闭环；
2. 对照验证 **`api_key_header`（Custom 请求头与 Bearer 令牌）** 及 **`api_key_query`（查询参数探针）** 两种鉴权配置的细节与常见坑点；
3. 构建并实跑经典智能体应用 **`dify-learning-s4-openapi-agent`**，端到端完成 **「获取当前时间 → 查询服务健康与值班人 → 核查变更冻结窗口 → 自动创建 `high` 级豁免审批工单」**。

---

## 1. 整体调用拓扑与 SSRF 出口安全代理边界

在私有化部署环境下，Dify 控制台测试工具与智能体调用外部 OpenAPI 服务时，底层通过 `ApiBasedTool` 将请求发往独立安全代理容器 `ssrf_proxy`（Squid 6.13 :3128）。默认策略下，所有指向 RFC1918 私有网段或本地回环的地址都会被拦截：

```mermaid
flowchart LR
    Agent["智能体 / 工具调试台<br/>(dify-learning-s4-openapi-agent)"] --> ToolTime["内置免配置工具 (builtin/time)<br/>current_time · timezone_conversion"]
    Agent --> ToolApi["自定义 OpenAPI 工具 (api)<br/>ApiBasedTool 凭据注入"]

    ToolApi -->|"Header (Custom / Bearer) 或 Query"| Proxy["ssrf_proxy (Squid :3128)<br/>dify_common.conf 默认拦截私网"]

    Proxy -- "未配 /32 白名单" --> Denied["HTTP 403 / Dify SSRF 拦截<br/>blocked by SSRF protection"]
    Proxy -- "SSRF_PROXY_ALLOW_PRIVATE_IPS=/32" --> Backend["NebulaOps FastAPI 服务<br/>examples/python-service-api (:8080)"]

    Backend --> Endpoints["业务分组端点:<br/>services · change-windows · tickets · audit"]
```

---

## 2. 核心原理解析：OpenAPI Schema 约束与双鉴权引擎

### 2.1 Dify 解析 OpenAPI 3.1 的 4 条硬性门槛

查阅本地 Dify v1.20.0 源码中的 `api/core/tools/utils/parser.py`（`parse_openapi_to_tool_bundle`）与 `api/services/tools/api_tools_manage_service.py`（`create_api_tool_provider`），导入 Schema 前必须满足 4 个工程约束：

| 校验项 | 源码约束与常见报错 | 工程推荐写法 |
| :--- | :--- | :--- |
| **非空 `servers` 声明** | 缺省 `servers` 时直接触发 `No server found in the openapi yaml.`（FastAPI 默认导出的 Schema 不带 `servers`） | 初始化 `FastAPI(..., servers=[{"url": "..."}])`，或导出命令注入 `--server-url` |
| **规范 `operationId`** | 未显式定义时会用路径字符拼接生成，要求满足 `^[a-zA-Z0-9_-]{1,64}$` | 每个路由显式命名短小语义化的 `operationId`（如 `checkChangeFreezeWindow`） |
| **单提供方接口数上限** | 源码强制拦截 `len(tool_bundles) > 100`（`the number of apis should be less than 100`） | 按业务子域拆分微服务接口，本示例精简为 `7` 个公开 Operation |
| **参数类型扁平化** | `_get_tool_parameter_type` 读取 `parameter["schema"]["type"]` 解析基本类型 | 对可选字符串入参优先用 `str = ""` 而非 `str \| None`，避免 Pydantic v2 生成 `anyOf` 联合结构 |

### 2.2 三类鉴权方案映射与请求头/查询参数行为对比

对照 Dify 源码 `api/core/tools/custom_tool/provider.py` 与 `tool.py` 中的 `assembling_request` / `do_http_request` 实现，控制台配置的鉴权字段会被引擎按如下规则注入实际 HTTP 请求：

| 控制台「鉴权类型」 | 源码标识 (`auth_type`) | 关键配置字段 | 实际发出的 HTTP 载荷形态 |
| :--- | :--- | :--- | :--- |
| **无** | `none` | 无 | 不附加额外鉴权头或查询参数（如免鉴权 `/healthz`） |
| **请求头 · Custom** | `api_key_header` | `键 = X-Nebula-Key`、`前缀 = Custom` | `X-Nebula-Key: <YOUR_API_TOKEN>`（**原样透传**，不拼前缀） |
| **请求头 · Bearer** | `api_key_header` | `键 = Authorization`、`前缀 = Bearer` | `Authorization: Bearer <YOUR_API_TOKEN>` |
| **请求头 · Basic** | `api_key_header` | `键 = Authorization`、`前缀 = Basic` | `Authorization: Basic <YOUR_API_TOKEN>` |
| **查询参数** | `api_key_query` | `查询参数 = api_key`（**注意控制台默认值为 `key`**） | 拼入 URL 查询串：`?api_key=<YOUR_API_TOKEN>` |

> [!WARNING] 最易忽略的参数名坑点：`api_key_query` 默认键名为 `key`
> 在 `provider.py`（约第 102 行）中，Dify 为「查询参数」鉴权设定的默认字段值是 `key`。若后端微服务按照常见约定读取 `?api_key=`（如本仓库的 `verifyQueryParamAuth`），务必在控制台将 **「查询参数」** 输入框中的 `key` 手工改写为 `api_key`，否则会稳定触发后端 `401` 拦截。

---

## 3. 分步实战操练

### 步骤 1：启动独立 NebulaOps OpenAPI 后端并导出带目标地址的 Schema

在宿主机进入隔离工程目录 `examples/python-service-api/`，使用 `uv` 安装独立依赖并启动 REST 服务（供本地实验环境 Dify 实例访问时需监听 `0.0.0.0:8080`，并设置临时测试令牌环境变量）：

```powershell
cd examples/python-service-api

# 1. 安装独立依赖环境（不影响根目录前端工程）
uv sync

# 2. 在当前终端内存导出测试令牌（切勿将真实密钥提交至仓库 .env）
$env:NEBULAOPS_API_KEY = "YOUR_NEBULAOPS_API_TOKEN"

# 3. 按 Dify 实验机可达的宿主机地址导出 OpenAPI 3.1 Schema（以语义占位地址示例）
uv run nebulaops-api export-openapi `
  --server-url "http://<YOUR_HOST_IP>:8080" `
  --output "openapi/nebulaops-openapi-local.json"

# 4. 启动后端服务
uv run nebulaops-api serve --host 0.0.0.0 --port 8080 --server-url "http://<YOUR_HOST_IP>:8080"
```

随仓库已预归档可直接参考的默认导出文件 `examples/python-service-api/openapi/nebulaops-openapi.json`（含 `7` 个公开 Operation、`servers` 声明与三套 `securitySchemes`）。

---

### 步骤 2：复现 `ssrf_proxy` 默认拦截、配置 `/32` 白名单与安全复原

1. **未配白名单前复现真实拦截**：打开 Dify Web 控制台 **「集成 → 工具 → Swagger API 作为工具 → 创建 Swagger API 作为工具」**，填入名称 `nebulaops-ops-api` 并粘贴导出 JSON 后，点击列表里免鉴权端点 `getSystemHealth`（`/healthz`）右侧的 **「测试」** 按钮。由于目标为局域网私网地址，Dify 会被 `ssrf_proxy` 立即拒收并返回清晰报错：

```text
Access to 'http://<YOUR_HOST_IP>:8080/healthz' was blocked by SSRF protection
(e.g. SSRF_PROXY_ALLOW_PRIVATE_IPS=172.21.0.0/16 to allow 172.21.0.0/16).
The URL resolves to a private, loopback, link-local, or otherwise non-public network address.
See https://github.com/langgenius/dify/issues/38443.
```

2. **配置最小化 `/32` 白名单放行**：登录 **本地实验环境** 主机（`/opt/dify/docker`），通过独立环境覆盖文件 `envs/infrastructure/ssrf-proxy.env` 精确放行单个宿主机 IP（切忌放宽至 `0.0.0.0/0` 或整段掩码），仅需重建 `ssrf_proxy` 单个容器即可立即生效（无需重启 `api` 容器）：

```bash
cd /opt/dify/docker
printf 'SSRF_PROXY_ALLOW_PRIVATE_IPS=<YOUR_HOST_IP>/32\n' > envs/infrastructure/ssrf-proxy.env
docker compose up -d ssrf_proxy

# 核验 Squid 运行配置已注入 acl dify_allowed_private_networks
docker exec docker-ssrf_proxy-1 cat /etc/squid/dify_allow_private.conf
```

此时回到浏览器工具调试弹窗再次点击 **「测试」**，`getSystemHealth` 立即返回 `200 OK`：
`{"status": "ok", "service": "nebulaops-service-api", "version": "0.1.0", "ticket_count": 2}`。

> [!CAUTION] 联调验收后的强制安全复原闭环
> 实验全部跑通并导出所需 DSL/截图后，务必立即在实验主机清理临时白名单并复原默认私网拒收策略：
> ```bash
> cd /opt/dify/docker
> rm -f envs/infrastructure/ssrf-proxy.env
> docker compose up -d ssrf_proxy
> docker exec docker-ssrf_proxy-1 cat /etc/squid/dify_allow_private.conf
> ```
> 复原后可从 `docker-api-1` 经 `http://ssrf_proxy:3128` 再次探测同一地址，确认恢复返回 `HTTP 403` 默认拒绝状态。

---

### 步骤 3：注册自定义工具并提供双鉴权实测对照

1. **导入并解析 Schema**：在 **「创建自定义工具」** 弹窗粘贴完整 OpenAPI 3.1 JSON 并在编辑器外失焦触发解析，下方 **「可用工具」** 列表自动展开全部 `7` 组接口（`getSystemHealth`、`listServices`、`getServiceStatus`、`listOpsTickets`、`createOpsTicket`、`checkChangeFreezeWindow`、`verifyQueryParamAuth`）：

![在 Swagger API 作为工具中导入 NebulaOps OpenAPI 3.1 Schema，自动解析出 7 个可用工具及对应方法路径](./assets/tools-openapi-schema.png)

2. **实测三种鉴权表现对照**：利用弹窗内的 **「鉴权方法」** 与单端点 **「测试」** 依次验证三组正反用例：
   - **Query Param 模式对照**：选择「查询参数」，将参数名从默认 `key` 修改为 `api_key` 并填入共享测试令牌，测试 `verifyQueryParamAuth` 成功返回 `200`（`{"authenticated": true, "auth_method": "api_key_query", "query_param_name": "api_key", ...}`）；随后若切换成「请求头」再测 `verifyQueryParamAuth`，后端立即拒收并返回 `Request failed with status code 401 and {"detail":"缺少查询参数鉴权凭据（?api_key=...）"}`。
   - **Header + Bearer 模式验证**：选择「请求头」，前缀选 **`Bearer`**、键保持 **`Authorization`** 并填入测试令牌，测试 `listServices` 成功返回全部 4 个核心服务健康矩阵。
   - **Header + Custom 模式验证并保存**：将前缀切换为 **`Custom`**、键设为 **`X-Nebula-Key`** 并保存鉴权；测试 `checkChangeFreezeWindow`（传入 `service_name=gpu-scheduler`、`target_time=2026-12-10T22:55:00+08:00`），成功返回 `frozen: true` 与 `strict_freeze` 策略建议：

![使用 Header Custom（X-Nebula-Key）测试 checkChangeFreezeWindow，准确返回 gpu-scheduler 的冻结窗口策略与审批建议](./assets/tools-openapi-test.png)

3. **保存提供方并使用 `difyctl` 核验元数据**：点击模态框右下角 **「保存」** 完成 `nebulaops-ops-api` 注册，随后通过命令行只读接口确认 7 个自定义工具已进入工作区可用清单（`configured: true`、`provider_type: "api"`）：

```powershell
# 核验工作区已成功加载 custom OpenAPI 工具提供方及下属 7 个工具
difyctl get tool --provider-type api --json
```

---

### 步骤 4：组合内置 `time` 工具构建多步值班智能体并导出 DSL

现在我们将免配置内置 `time` 工具（`current_time`、`timezone_conversion`）与上面注册的 5 个 Header 鉴权业务工具（`listServices`、`getServiceStatus`、`checkChangeFreezeWindow`、`listOpsTickets`、`createOpsTicket`）挂载至经典智能体 **`dify-learning-s4-openapi-agent`**（模型基线 `qwen3.8-flash`）。

仓库归档模板路径：`dsl/04-agent/02-openapi-agent-chat.yml`（关键 `tools` 绑定结构摘要如下，已对工作区强相关的 `provider_id` 做占位符脱敏）：

```yaml
# dsl/04-agent/02-openapi-agent-chat.yml 核心工具装配片段
model_config:
  agent_mode:
    enabled: true
    max_iteration: 8
    strategy: function_call
    tools:
    - enabled: true
      provider_id: time
      provider_name: time
      provider_type: builtin
      tool_name: current_time
      tool_parameters:
        format: '%Y-%m-%d %H:%M:%S'
        timezone: Asia/Shanghai
    - enabled: true
      provider_id: YOUR_OPENAPI_PROVIDER_ID   # 冷导入新工作区时需按实例实际 UUID 重绑
      provider_name: nebulaops-ops-api
      provider_type: api
      tool_name: checkChangeFreezeWindow
      tool_parameters:
        service_name: ''
        target_time: ''
```

> [!IMPORTANT] 跨工作区冷导入前置步骤（必读）
> 与内置工具不同，自定义 OpenAPI 工具提供方的 `provider_id` 强绑定目标工作区的数据库 UUID。若将 `dsl/04-agent/02-openapi-agent-chat.yml` 导入全新工作区或另一套 Dify 实例，请按以下顺序准备环境：
> 1. 先在本地按步骤 1 启动 `examples/python-service-api/` 并完成步骤 2/3 注册 `nebulaops-ops-api`；
> 2. 执行 `difyctl get tool --provider-type api --json` 获取新工作区分配的实际 `provider_id` 并替换 YAML 占位符（或在导入应用后进入 **「编排 → 工具 → 添加」** 重新勾选）；
> 3. 再执行导入并展开多步测试。

向 `dify-learning-s4-openapi-agent` 发送综合调度指令：*「请先核对当前东八区时间，然后检查 gpu-scheduler 的当前健康状态与变更冻结窗口；若处于冻结状态，请为其创建一条 high 级别的变更豁免审批工单，并汇报当前时间、值班人、冻结原因及新建工单号。」*

从真实控制台捕获的多步执行记录（总计耗时 **`20.97 秒`**、总 Token **`12,237`**）可以看到智能体自主完成了完整闭环：
1. **第 1 步**：调用内置 `current_time` 获取基准时间 `2026-12-10 23:07:21`；
2. **第 2~3 步**：模型先向 `timezone_conversion` 传入 ISO-8601 字符串收到格式校验错误（`time data ... does not match format '%Y-%m-%d %H:%M:%S'`），随后**自主纠错重传**标准空格格式并准确换算出 `UTC` 时间 `2026-12-10 15:07:21`；
3. **第 4 步**：并行调用自定义 OpenAPI 工具 `getServiceStatus` 与 `checkChangeFreezeWindow`（传入 `target_time=2026-12-10T23:07:21+08:00`），确认 `healthy`（错误率 `0.04%`、主值班林致远）且命中 `strict_freeze` 冻结窗口；
4. **第 5 步**：自动调用 `createOpsTicket` 创建并持久化工单 **`INC-2026-0003`**（`severity=high`、`status=open`），最后输出完整值班核查报告：

![dify-learning-s4-openapi-agent 编排面板挂载 7 个内置与自定义 OpenAPI 工具，调试预览输出 INC-2026-0003 工单报告](./assets/agent-openapi-multi-step.png)

切换至应用 **「日志」** 面板核对本次完整对话记录，验证提示词指令、时间换算校验与工具返回均已在控制台可观测闭环：

![应用日志面板中的完整对话追踪记录，清晰展现时间换算、服务健康明细与豁免工单摘要](./assets/agent-openapi-logs-trace.png)

通过本地后端直查 `GET /api/v1/tickets?service_name=gpu-scheduler`（或后续测试前调用 `POST /api/v1/admin/reset` 清理还原），可确认 `INC-2026-0003` 已真实持久化写入后端内存仓库；全部验收完成后别忘了返回步骤 2 提示清理 `ssrf-proxy.env` 恢复拦截。

---

## 4. 生产注意事项与常见排错

### 4.1 经典 `agent-chat` 内置 `current_time` 与第 1 篇插件反向调用的时区差异

对比 [第 1 篇](./01-agent-reasoning-strategies.md) 的发现会注意到一个重要区别：在 Workflow `Agent` 节点插件反向调用模式下，`current_time` 会忽略 `settings.timezone` 固定返回 UTC；而在本篇 **经典 `agent-chat` 模式直接挂载 `builtin/time`** 时，节点参数 `timezone: Asia/Shanghai` 会真实生效直接返回东八区时间（`23:07:21`）。因此务必在 System Prompt（`pre_prompt`）明确标明时间基线，防止模型因误判时区而二次加减 8 小时。

### 4.2 同一 Provider 无法同时满足「Header 与 Query 强制互斥」的场景拆分

在 Dify 的模型设计中，**一个 Custom API Tool Provider 只持有一份全局「鉴权方法」凭据配置**。若实际生产系统同一套 API 下既有必须走 `Authorization: Bearer` 的接口、又有只能走 `?api_key=` 的老旧端点，不要强行塞进同一个 Schema；应按鉴权边界拆成两份独立 OpenAPI YAML 分别导入为两个 Provider，避免像本实验切换测试那样产生 401 错配。

### 4.3 重复演示前使用隐藏重置端点恢复确定性状态

为了防止多轮反复测试在演示后端不断堆叠出 `INC-2026-0004`、`0005` 干扰对照，我们在 `examples/python-service-api/` 专门提供了 `include_in_schema=False` 的隐藏管理接口 `POST /api/v1/admin/reset`（需携带同源 Header 令牌）：既不会暴露给大模型误触发，又能让开发者与 CI 一键重置为最初 2 条种子工单。
