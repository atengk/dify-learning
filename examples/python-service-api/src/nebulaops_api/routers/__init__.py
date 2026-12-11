"""
NebulaOps 路由模块化注册中心。

当前阶段（Phase C3 / Stage 4）仅挂载 5 组 OpenAPI 工具端点与内部重置接口；
后续阶段扩展接口已按路由分组边界预留挂载点，不提前落地后续阶段实现：
- Phase C4（Stage 5 Service API）：`service_proxy` Router（SSE 流式代理端点）
- Phase C5（Stage 5 异步集成）：`webhooks` Router（外部任务回调接收端点）

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from fastapi import FastAPI

from nebulaops_api.routers import (
    actions,
    admin,
    audit,
    changes,
    service_proxy,
    services,
    system,
    tickets,
    webhooks,
)


def register_routers(app: FastAPI) -> None:
    """将所有 NebulaOps 模块化路由（OpenAPI 工具端点、BFF 代理与异步回调）注册至 FastAPI 实例。"""
    app.include_router(system.router)
    app.include_router(services.router)
    app.include_router(tickets.router)
    app.include_router(changes.router)
    app.include_router(audit.router)
    app.include_router(actions.router)
    app.include_router(admin.router)
    app.include_router(service_proxy.router)
    app.include_router(webhooks.router)
