# NebulaOps 业务级智能客服 BFF 网关与人工坐席工作台（`examples/project-kb-support`）

> 本工程遵循仓库 [ADR-0003](../../docs/adr/0003-co-located-dsl-and-isolated-examples.md) 与 [ADR-0005](../../docs/adr/0005-phase-c5-project-boundaries-and-guardrails.md) 独立依赖隔离决策，专用于 **Dify Learning Stage 5 项目一（`05-05` 企业私有知识库智能客服系统）**，与 `examples/python-service-api/` 协议层原型解耦。

---

## 1. 核心架构与接口能力

- **嵌入式双栏静态控制台（`GET /`）**：单服务直出纯静态 HTML/JS 工作台（零前端构建链），左栏模拟终端访客门户，右栏模拟人工坐席队列与接管操作台；
- **业务级访客网关（`/bff/support/*`）**：
  - 强制校验 `X-Visitor-Token`（支持 `Authorization: Bearer`），缺省配置 fail-closed 返回 `HTTP 503`；
  - 内置按 `X-Visitor-Id` 维度的线程安全滑动窗口限流器，超限返回 `HTTP 429` 与 `Retry-After`；
  - 在服务端安全托管 `DIFY_SUPPORT_API_KEY`，零缓冲透传 Dify Chatflow SSE 流式响应；
- **人工转接回调与接管互斥状态机（`/api/handoff/*`）**：
  - `POST /api/handoff/tickets`：供 Dify Chatflow `HTTP Request` 节点以 `X-Handoff-Secret` 回调建单；同 `conversation_id` 存在活跃工单（`open`/`claimed`）时幂等复用；
  - `GET /api/handoff/tickets`、`POST /api/handoff/tickets/{id}/claim`、`POST /api/handoff/tickets/{id}/reply`：支持坐席认领、回复及 `resolve: true` 结单交回 AI；
  - **接管互斥保证**：工单处于 `open` 或 `claimed` 期间，网关自动拦截访客消息并写入工单线程，不再转发至 Dify LLM；结单置为 `resolved` 后恢复 AI 对话流。

---

## 2. 环境准备与启动命令

### 2.1 安装独立依赖（`uv`）

```bash
cd examples/project-kb-support
uv sync
```

### 2.2 配置环境变量（严禁提交真实 `.env`）

```bash
cp .env.example .env
```

按需设置：
- `KB_SUPPORT_HOST` / `KB_SUPPORT_PORT`：默认 `127.0.0.1:8082`（供局域网 Dify 实验机回调时监听 `0.0.0.0`）；
- `KB_SUPPORT_VISITOR_TOKEN`：访客门户访问令牌；
- `KB_SUPPORT_HANDOFF_SECRET`：Dify Chatflow `HTTP Request` 转接回调共享密钥；
- `KB_SUPPORT_AGENT_TOKEN`：人工坐席工作台令牌（留空则复用 `KB_SUPPORT_HANDOFF_SECRET`）；
- `DIFY_BASE_URL` / `DIFY_SUPPORT_API_KEY`：Dify Service API 基地址与 `dify-learning-s5-kb-support` 应用密钥。

### 2.3 启动服务与检查

```bash
# 1. 启动服务与双栏控制台（默认 http://127.0.0.1:8082）
uv run kb-support serve

# 2. 轻量语法检查
uv run python -m py_compile src/kb_support/*.py src/kb_support/routers/*.py tests/test_kb_support.py

# 3. 离线契约测试（基于 FastAPI TestClient + httpx.MockTransport）
uv run pytest
```
