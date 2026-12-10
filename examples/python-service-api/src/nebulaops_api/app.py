"""
NebulaOps OpenAPI 3.1 FastAPI 应用工厂定义。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from fastapi import FastAPI

from nebulaops_api.config import ApiSettings
from nebulaops_api.routers import register_routers
from nebulaops_api.store import NebulaOpsStore


def create_app(settings: ApiSettings | None = None) -> FastAPI:
    """
    构建并初始化独立无全局污染的 NebulaOps FastAPI 应用实例。

    Args:
        settings: 可选显式运行配置；缺省时从环境变量与当前目录 .env 读取。

    Returns:
        已挂载 5 组 Stage 4 业务路由且声明合法 OpenAPI 3.1 servers 的 FastAPI 实例。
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

    register_routers(app)
    return app


app = create_app()
