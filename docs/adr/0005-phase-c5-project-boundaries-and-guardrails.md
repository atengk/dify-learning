---
status: accepted
---

# 0005. Phase C5 项目实战工程边界与全通道操作确认护栏决策

在 Stage 5 下半程（Phase C5）落地三大企业级项目实战时，针对客服配套工程划分与智能体受控写操作确认机制存在多条可行路线。为避免业务项目与协议教学原型互相耦合，并确保受控写操作护栏在全集成通道一致可用，我们决定：**独立建设业务级客服工程 `examples/project-kb-support/`，并将 `05-07` 业务助手的受控写操作护栏构建于后端两阶段确认令牌（`confirm_token`）而非原生 `human-input` 暂停节点之上**。

## 考虑备选

- **将客服转接与坐席台直接并入既有 `python-service-api` + `ts-chatflow-web`**：Phase C4 产物聚焦于 `Service API` 协议拆解、SSE 帧解码与 Stage 4/5 通用工具回归；若再混入访客限流、人工坐席队列与接管状态机，会破坏教学原型简洁性并违背蓝图与 `ADR-0003` 既定隔离边界。
- **在 `05-07` 中直接采用 Dify v1.20.0 原生 `human-input` 节点作为主线写操作确认护栏**：经本地 `v1.20.0` 源码核对，`human-input` 暂停表单提交接口目前仅暴露于 `controllers/web`（WebApp / 控制台）而未开放至 `/v1` `Service API`，且会绕开智能体工具层本身的两阶段权限校验，不适用于需要同时通过控制台、`difyctl` 与外部系统全通道验证的场景。
- **独立业务级客服工程 + 全通道后端 `confirm_token` 两阶段确认护栏（采纳）**：
  - `examples/project-kb-support/` 专责承担 `05-05` 客服鉴权限流 BFF、人工转接回调与坐席接管工作台（`:8082`），与 `python-service-api/`（`:8080`，Stage 4 OpenAPI + Phase C4 协议代理 + Phase C5 `webhooks` 及受控写操作/审计接口）职责清晰解耦；
  - `05-07` 采用 Chatflow `Agent` 节点配合后端强制校验的两阶段 `prepare -> confirm_token -> execute` 契约与不可变审计日志，任何缺失或篡改令牌的直写调用均由服务端硬拦截并落盘 `blocked` 审计事件，在教程中仅将原生 `human-input` 作为 WebApp 形态 HITL 备选方案做边界对照。

## 产生的后果

- **教学分层清晰**：读者可直观区分「协议级 BFF + 原生 TS SSE 探针」（`05-01`）与「带业务鉴权、限流及人工坐席接管的客服系统」（`05-05`）；
- **安全边界不依赖模型自觉或单一前端**：`05-07` 的写操作防误触由后端服务强制执行一次性和参数一致性校验，且通过 `difyctl`、控制台与 `Service API` 均可复现完整拦截与放行链路；
- **运维与文档维护约束**：`python-service-api/` 同步保留 Stage 4 的 7 个基础接口并增量扩展至 10 个 OpenAPI Operation，升级维护时不得破坏既有 Stage 4 单测与 OpenAPI 3.1 扁平参数规范；若后续 Dify 版本向 `/v1` `Service API` 开放 `human-input` 提交接口，届时可再通过新 ADR 评估增补 HITL 通道。
