"""
企业级智能客服 BFF 网关与人工坐席工作台 FastAPI 应用工厂。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
import httpx

from kb_support.config import SupportSettings
from kb_support.rate_limit import SlidingWindowRateLimiter
from kb_support.routers import register_routers
from kb_support.store import HandoffStore

_STATIC_INDEX = Path(__file__).resolve().parent / "static" / "index.html"


def create_app(
    settings: SupportSettings | None = None,
    dify_transport: httpx.AsyncBaseTransport | None = None,
    clock: Callable[[], float] | None = None,
) -> FastAPI:
    """
    构建并初始化独立无全局污染的智能客服网关 FastAPI 实例。

    Args:
        settings: 可选显式运行配置；缺省时读取环境变量与本地 .env。
        dify_transport: 与 python-service-api 同构的 httpx 异步传输注入缝，供测试隔离上游 Dify 请求。
        clock: 可选单调时钟函数注入，供滑动窗口限流测试使用。

    Returns:
        已注册健康探针、嵌入式双栏静态控制台、访客 BFF 路由与坐席工作台路由的应用实例。
    """
    resolved_settings = settings or SupportSettings.from_env()

    app = FastAPI(
        title="NebulaOps Enterprise KB Customer Support BFF",
        version="0.1.0",
        description="Dify Learning Stage 5 项目一（05-05）：智能客服鉴权限流网关与人工坐席转接工作台。",
    )
    app.state.settings = resolved_settings
    app.state.store = HandoffStore()
    app.state.rate_limiter = SlidingWindowRateLimiter(
        max_requests=resolved_settings.rate_limit_max_requests,
        window_seconds=resolved_settings.rate_limit_window_seconds,
        clock=clock,
    )
    app.state.dify_transport = dify_transport

    if resolved_settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(resolved_settings.cors_origins),
            allow_credentials=False,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def serve_workbench() -> HTMLResponse:
        """返回零框架轻量化双栏客服门户与人工坐席工作台页面。"""
        html_text = _STATIC_INDEX.read_text(encoding="utf-8")
        return HTMLResponse(content=html_text)

    @app.get("/healthz")
    def health_check() -> dict[str, object]:
        """免鉴权存活探针，不暴露任何上游应用密钥内容。"""
        return {
            "status": "ok",
            "service": "project-kb-support",
            "dify_configured": bool(resolved_settings.dify_support_api_key.strip()),
            "rate_limit": {
                "max_requests": resolved_settings.rate_limit_max_requests,
                "window_seconds": resolved_settings.rate_limit_window_seconds,
            },
        }

    register_routers(app)
    return app


app = create_app()
