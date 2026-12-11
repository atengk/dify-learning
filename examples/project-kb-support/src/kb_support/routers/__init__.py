"""
智能客服网关路由注册中心。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

from fastapi import FastAPI

from kb_support.routers import handoff, support


def register_routers(app: FastAPI) -> None:
    """挂载访客 BFF 代理路由与人工坐席转接工作台路由。"""
    app.include_router(support.router)
    app.include_router(handoff.router)
