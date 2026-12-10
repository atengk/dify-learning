"""
NebulaOps MCP Server 静态 Authorization Bearer 鉴权纯 ASGI 中间件。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

import hmac
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


def _extract_authorization_header(scope: Scope) -> str | None:
    """从 ASGI HTTP 请求头列表提取 Authorization 请求头（忽略大小写）。"""
    for raw_name, raw_value in scope.get("headers", ()):
        if raw_name.lower() == b"authorization":
            return raw_value.decode("latin-1")
    return None


class BearerAuthMiddleware:
    """基于纯 ASGI 的静态 Bearer 令牌门禁（直通 lifespan 与 SSE 流）。

    Args:
        app: 被保护的下游 Starlette/MCP ASGI 应用。
        expected_token: 服务端配置的静态 Bearer 令牌；为空时对受保护路由 fail-closed 返回 503。
        exempt_paths: 免鉴权健康检查路径集合，默认仅放行 `/healthz`。
    """

    def __init__(
        self,
        app: ASGIApp,
        expected_token: str,
        exempt_paths: tuple[str, ...] = ("/healthz",),
    ) -> None:
        self._app = app
        self._expected_token = expected_token.strip()
        self._exempt_paths = frozenset(exempt_paths)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """拦截 HTTP 请求校验 Bearer 凭据，非 HTTP（如 lifespan）直接透传。"""
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return

        path = str(scope.get("path", ""))
        method = str(scope.get("method", "")).upper()
        if method == "GET" and path in self._exempt_paths:
            await self._app(scope, receive, send)
            return

        # 未配置合法静态令牌时拒绝一切受保护请求，严禁空密钥旁路
        if not self._expected_token:
            resp = JSONResponse(
                status_code=503,
                content={
                    "error": "mcp_server_unconfigured",
                    "message": "服务端未配置 NEBULAOPS_MCP_BEARER_TOKEN，拒绝处理请求",
                },
            )
            await resp(scope, receive, send)
            return

        auth_header = _extract_authorization_header(scope)
        if not auth_header or not auth_header.strip():
            resp = JSONResponse(
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
                content={
                    "error": "missing_bearer_token",
                    "message": "缺少 Authorization: Bearer <token> 鉴权请求头",
                },
            )
            await resp(scope, receive, send)
            return

        parts = auth_header.strip().split(None, 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            resp = JSONResponse(
                status_code=403,
                content={
                    "error": "invalid_auth_scheme",
                    "message": "Authorization 请求头必须采用 Bearer <token> 格式",
                },
            )
            await resp(scope, receive, send)
            return

        candidate_token = parts[1].strip()
        if not hmac.compare_digest(
            candidate_token.encode("utf-8"),
            self._expected_token.encode("utf-8"),
        ):
            resp = JSONResponse(
                status_code=403,
                content={
                    "error": "invalid_bearer_token",
                    "message": "Bearer 令牌校验未通过",
                },
            )
            await resp(scope, receive, send)
            return

        await self._app(scope, receive, send)
