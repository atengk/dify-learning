"""
NebulaOps 双鉴权（Header 双兼容 + Query 参数）依赖注入校验模块。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

import hashlib
import hmac
from fastapi import HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader, APIKeyQuery, HTTPAuthorizationCredentials, HTTPBearer

from nebulaops_api.config import ApiSettings

# OpenAPI 3.1 安全方案定义，用于生成规范 components.securitySchemes
CUSTOM_HEADER_SCHEME = APIKeyHeader(
    name="X-Nebula-Key",
    scheme_name="NebulaCustomHeaderAuth",
    description="自定义请求头令牌（适配 Dify api_key_header + Custom 前缀）",
    auto_error=False,
)
BEARER_HEADER_SCHEME = HTTPBearer(
    scheme_name="NebulaBearerAuth",
    description="标准 Bearer 令牌头（适配 Dify api_key_header + Bearer 前缀）",
    auto_error=False,
)
QUERY_PARAM_SCHEME = APIKeyQuery(
    name="api_key",
    scheme_name="NebulaQueryParamAuth",
    description="查询参数令牌（适配 Dify api_key_query 模式）",
    auto_error=False,
)
BFF_CLIENT_TOKEN_SCHEME = APIKeyHeader(
    name="X-BFF-Token",
    scheme_name="NebulaBffClientAuth",
    description="BFF 客户端代理访问令牌（仅当配置 NEBULAOPS_BFF_CLIENT_TOKEN 时强制校验）",
    auto_error=False,
)


def _get_settings(request: Request) -> ApiSettings:
    """从 FastAPI 应用状态读取当前运行时配置。"""
    settings = getattr(request.app.state, "settings", None)
    if not isinstance(settings, ApiSettings):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="服务运行配置未正确初始化",
        )
    return settings


def _require_configured_key(settings: ApiSettings) -> str:
    """确保服务端已显式配置非空 NEBULAOPS_API_KEY，避免空令牌绕过。"""
    if not settings.api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="服务端未配置 NEBULAOPS_API_KEY，请先参照 .env.example 设置测试令牌",
        )
    return settings.api_key


def _tokens_match(provided: str, expected: str) -> bool:
    """使用常时间比较避免令牌时序侧信道差异。"""
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def verify_header_auth(
    request: Request,
    custom_key: str | None = Security(CUSTOM_HEADER_SCHEME),
    bearer_creds: HTTPAuthorizationCredentials | None = Security(BEARER_HEADER_SCHEME),
) -> str:
    """
    校验请求头双兼容鉴权（支持自定义头与 Authorization: Bearer）。

    规则说明：
    - 两者皆未提供（或自定义头名通过环境变量切换后未命中）：返回 HTTP 401；
    - 提供了任意请求头但令牌错误或格式非 Bearer：返回 HTTP 403；
    - 任一合法凭据匹配服务端配置令牌：放行并返回命中的鉴权模式标识。
    """
    settings = _get_settings(request)
    expected_key = _require_configured_key(settings)

    # 支持通过 NEBULAOPS_HEADER_AUTH_NAME 动态切换自定义头名，同时保留默认 X-Nebula-Key
    configured_header_val = request.headers.get(settings.header_auth_name)
    if configured_header_val is not None:
        candidate = configured_header_val.strip()
        if not candidate:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请求头令牌不能为空")
        if _tokens_match(candidate, expected_key):
            return "custom_header"
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="自定义请求头 API 令牌无效")

    if custom_key is not None:
        if _tokens_match(custom_key.strip(), expected_key):
            return "custom_header"
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="自定义请求头 API 令牌无效")

    raw_auth = request.headers.get("Authorization")
    if bearer_creds is not None:
        if _tokens_match(bearer_creds.credentials.strip(), expected_key):
            return "bearer"
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Bearer 访问令牌无效")

    if raw_auth is not None:
        # 存在 Authorization 头但并非 Bearer 格式（如 Basic 或 malformed 字符串）时显式拒绝
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="不支持的 Authorization 鉴权方案，请使用 Bearer")

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=f"缺少请求头鉴权凭据（请提供 {settings.header_auth_name} 或 Authorization: Bearer）",
    )


def verify_query_auth(
    request: Request,
    query_token: str | None = Security(QUERY_PARAM_SCHEME),
) -> str:
    """
    校验查询参数鉴权（专供 Query Param 探针路由使用）。

    注意：即使请求同时携带了合法请求头，本依赖仍强制只检验查询参数以保证对比测试隔离性。
    """
    settings = _get_settings(request)
    expected_key = _require_configured_key(settings)

    configured_param = settings.query_auth_param
    candidate = request.query_params.get(configured_param)
    if candidate is None and configured_param == "api_key":
        candidate = query_token

    if candidate is None or not candidate.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"缺少查询参数鉴权凭据（?{configured_param}=...）",
        )

    if not _tokens_match(candidate.strip(), expected_key):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="查询参数 API 令牌无效")

    return "query_param"


def verify_bff_client_auth(
    request: Request,
    bff_token: str | None = Security(BFF_CLIENT_TOKEN_SCHEME),
    bearer_creds: HTTPAuthorizationCredentials | None = Security(BEARER_HEADER_SCHEME),
) -> str:
    """
    校验前端调用 BFF 代理路由的可选客户端令牌（支持 X-BFF-Token 与 Bearer）。

    规则说明：
    - 未配置 NEBULAOPS_BFF_CLIENT_TOKEN 时放行本地开发演示并标识为 open_demo；
    - 已配置令牌时，缺省或空白凭据返回 HTTP 401，令牌不匹配或方案非法返回 HTTP 403。
    """
    settings = _get_settings(request)
    expected_token = settings.bff_client_token.strip()
    if not expected_token:
        return "open_demo"

    if bff_token is not None:
        candidate = bff_token.strip()
        if not candidate:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="BFF 客户端令牌不能为空")
        if _tokens_match(candidate, expected_token):
            return "bff_header"
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="BFF 客户端令牌无效")

    raw_auth = request.headers.get("Authorization")
    if bearer_creds is not None:
        if _tokens_match(bearer_creds.credentials.strip(), expected_token):
            return "bff_bearer"
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="BFF Bearer 客户端令牌无效")

    if raw_auth is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="不支持的 Authorization 鉴权方案，请使用 X-BFF-Token 或 Bearer",
        )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="缺少 BFF 客户端鉴权凭据（请提供 X-BFF-Token 或 Authorization: Bearer）",
    )


def _require_webhook_secret(request: Request) -> str:
    """确保服务端已显式配置非空 NEBULAOPS_WEBHOOK_SECRET（fail-closed 503）。"""
    settings = _get_settings(request)
    secret = settings.webhook_secret.strip()
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="服务端未配置 NEBULAOPS_WEBHOOK_SECRET，拒绝开放无签名校验的 Webhook 路由",
        )
    return secret


def verify_webhook_signature_or_secret(request: Request, raw_body: bytes) -> str:
    """
    校验来自 Dify 工作流 HTTP Request 节点的 Webhook 回调鉴权。

    支持两种标准机制：
    - `X-Nebula-Signature: sha256=<HMAC_HEX>`：基于请求原始字节与共享密钥校验 HMAC-SHA256；
    - `X-Nebula-Webhook-Secret` 或 `Authorization: Bearer`：校验共享密钥；
    若请求同时附带 `X-Nebula-Signature` 与密钥头，两者均须通过校验。
    """
    expected_secret = _require_webhook_secret(request)

    sig_header = request.headers.get("X-Nebula-Signature")
    secret_header = request.headers.get("X-Nebula-Webhook-Secret")
    raw_auth = request.headers.get("Authorization")

    if sig_header is not None:
        sig_val = sig_header.strip()
        if not sig_val.startswith("sha256=") or len(sig_val) <= 7:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="X-Nebula-Signature 格式非法，须为 sha256=<hex>",
            )
        expected_sig = (
            "sha256="
            + hmac.new(expected_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        )
        if not _tokens_match(sig_val.lower(), expected_sig.lower()):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Webhook HMAC-SHA256 签名校验失败",
            )
        if secret_header is not None and not _tokens_match(secret_header.strip(), expected_secret):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="X-Nebula-Webhook-Secret 共享密钥无效",
            )
        return "hmac_sha256"

    if secret_header is not None:
        candidate = secret_header.strip()
        if not candidate:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Webhook 密钥头不能为空")
        if _tokens_match(candidate, expected_secret):
            return "webhook_secret"
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="X-Nebula-Webhook-Secret 共享密钥无效")

    if raw_auth is not None:
        parts = raw_auth.strip().split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="不支持的 Authorization 鉴权方案，请使用 Bearer",
            )
        if _tokens_match(parts[1].strip(), expected_secret):
            return "bearer"
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Webhook Bearer 密钥无效")

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="缺少 Webhook 鉴权凭据（请提供 X-Nebula-Signature 或 X-Nebula-Webhook-Secret）",
    )


def verify_webhook_query_auth(request: Request) -> str:
    """校验查询 /webhooks/v1/callbacks 的管理凭据（支持 Webhook Secret 或 Bearer）。"""
    expected_secret = _require_webhook_secret(request)
    secret_header = request.headers.get("X-Nebula-Webhook-Secret")
    if secret_header is not None:
        if not secret_header.strip():
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Webhook 查询密钥不能为空")
        if _tokens_match(secret_header.strip(), expected_secret):
            return "webhook_secret"
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="X-Nebula-Webhook-Secret 无效")

    raw_auth = request.headers.get("Authorization")
    if raw_auth is not None:
        parts = raw_auth.strip().split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="不支持的 Authorization 方案")
        if _tokens_match(parts[1].strip(), expected_secret):
            return "bearer"
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Bearer 访问密钥无效")

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="缺少 Webhook 查询凭据（请提供 X-Nebula-Webhook-Secret 或 Authorization: Bearer）",
    )
