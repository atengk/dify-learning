"""
NebulaOps Streamable HTTP MCP ASGI 应用装配工厂。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP
from starlette.types import ASGIApp

from nebulaops_mcp.auth import BearerAuthMiddleware
from nebulaops_mcp.config import McpServerSettings
from nebulaops_mcp.tools import create_nebulaops_mcp


def create_server_components(settings: McpServerSettings) -> tuple[FastMCP, ASGIApp]:
    """返回 FastMCP 核心实例与挂载 Bearer 门禁后的完整 ASGI 应用，便于运行与生命周期测试。"""
    mcp = create_nebulaops_mcp(settings)
    starlette_app = mcp.streamable_http_app()
    asgi_app: ASGIApp = BearerAuthMiddleware(
        starlette_app,
        expected_token=settings.bearer_token,
        exempt_paths=("/healthz",),
    )
    return mcp, asgi_app


def create_asgi_app(settings: McpServerSettings) -> ASGIApp:
    """构建挂载静态 Bearer 鉴权中间件并完整保留 MCP Session 生命周期的 ASGI 应用。"""
    _, asgi_app = create_server_components(settings)
    return asgi_app
