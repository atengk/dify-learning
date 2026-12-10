# NebulaOps Service API 原生 TypeScript SSE 客户端（`examples/ts-chatflow-web`）

> 本工程遵循仓库 [ADR-0003](../../docs/adr/0003-co-located-dsl-and-isolated-examples.md) 彻底依赖隔离原则，以 **零前端 UI 框架（Vite + 原生 TypeScript）** 实现对 Dify **应用服务接口 (`Service API`)** 的流式消费与协议教学验证。

---

## 1. 为什么不用原生 `EventSource`？

在浏览器端消费 Dify `/v1/chat-messages` 或 `/v1/workflows/run` 流式接口时，原生 `EventSource` 存在两项根本限制：
1. **仅支持 `GET` 请求**：无法携带 Dify 必需的 `POST` JSON 载荷（`query` / `inputs` / `conversation_id`）；
2. **无法自定义请求头**：无法向 **前端鉴权代理层 (`BFF Proxy`)** 发送 `X-BFF-Token` 或 `Authorization` 鉴权头。

因此本工程采用 `fetch` + `ReadableStream<Uint8Array>` + `TextDecoder('utf-8', { stream: true })` 手写增量 SSE 分片解析器（`src/sse.ts`），并将全部请求经由 Vite `/bff` 开发代理转发至 `examples/python-service-api/`（`service_proxy` 路由），确保 Dify `app-*` 密钥始终停留在服务端环境变量。

---

## 2. 目录结构

```text
examples/ts-chatflow-web/
├── .env.example          # Vite 代理目标与可选 BFF 客户端令牌模板
├── index.html            # 页面入口
├── package.json          # 隔离开发依赖（仅 typescript + vite + @types/node）
├── tsconfig.json         # strict + noUncheckedIndexedAccess 严格类型配置
├── vite.config.ts        # /bff -> FastAPI BFF 代理转发配置（默认端口 5174）
├── src/
│   ├── sse.ts            # 无 DOM 依赖的增量 SSE 分片解析器与 Dify 事件识别
│   ├── api.ts            # /bff/v1/* 强类型调用与超时封装
│   ├── style.css         # 浅色双栏工作台样式
│   └── main.ts           # Chatflow 流式对话、Workflow 双模式与 SSE 帧探针界面
└── tests/
    └── sse.test.ts       # 基于 Node 原生 test runner 的 SSE 分片解析单测
```

---

## 3. 快速使用与检查

```bash
cd examples/ts-chatflow-web
cp .env.example .env

# 1. 安装隔离依赖（不污染根目录 package.json）
pnpm install

# 2. 类型检查与生产构建
pnpm typecheck
pnpm build

# 3. 运行 SSE 分片解析器单元测试（Node v22+）
pnpm test

# 4. 启动本地开发工作台（默认 http://127.0.0.1:5174）
pnpm dev
```
