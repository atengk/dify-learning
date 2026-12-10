"""
NebulaOps OpenAPI 3.1 FastAPI 应用工厂定义。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import httpx

from nebulaops_api.config import ApiSettings
from nebulaops_api.routers import register_routers
from nebulaops_api.store import NebulaOpsStore


def create_app(
    settings: ApiSettings | None = None,
    dify_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """
    构建并初始化独立无全局污染的 NebulaOps FastAPI 应用实例。

    Args:
        settings: 可选显式运行配置；缺省时从环境变量与当前目录 .env 读取。
        dify_transport: 可选 httpx 异步传输替身，供测试注入 MockTransport 隔离上游 Dify 请求。

    Returns:
        已挂载 OpenAPI 工具路由与 Service API BFF 代理路由的 FastAPI 实例。
    """
    resolved_settings = settings or ApiSettings.from_env()
    server_url = resolved_settings.normalized_server_url()

    app = FastAPI(
        title="NebulaOps OpenAPI Tool Service",
        version="0.1.0",
        description=(
            "Dify Learning Stage 4 自定义 OpenAPI 工具示例后端："
            "提供星云智算服务健康与值班人查询、运维工单读写、变更冻结窗口校验及 Query 鉴权探针。"
        ),
        servers=[
            {
                "url": server_url,
                "description": "NebulaOps OpenAPI 服务访问基地址（可在导出或启动时覆盖）",
            }
        ],
    )
    app.state.settings = resolved_settings
    app.state.store = NebulaOpsStore()
    app.state.dify_transport = dify_transport

    if resolved_settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(resolved_settings.cors_origins),
            allow_credentials=False,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    register_routers(app)
    return app


app = create_app()
