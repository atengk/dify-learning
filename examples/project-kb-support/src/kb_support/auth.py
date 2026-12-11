"""
智能客服网关三域鉴权（访客门户、Dify 转接回调、人工坐席台）校验模块。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

import hmac
from fastapi import HTTPException, Request, status

from kb_support.config import SupportSettings


def _get_settings(request: Request) -> SupportSettings:
    """从 FastAPI 应用状态读取运行时配置。"""
    settings = getattr(request.app.state, "settings", None)
    if not isinstance(settings, SupportSettings):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="客服网关配置未正确初始化",
        )
    return settings


def _tokens_match(provided: str, expected: str) -> bool:
    """使用常时间比较避免令牌时序侧信道差异。"""
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def _verify_header_secret(
    request: Request,
    *,
    expected_token: str,
    missing_config_env: str,
    header_names: tuple[str, ...],
    role_label: str,
) -> str:
    """
    通用请求头/Bearer 鉴权校验器（fail-closed：服务端未配置密钥一律返回 503）。

    Args:
        request: FastAPI 请求对象。
        expected_token: 服务端配置的目标密钥。
        missing_config_env: 密钥缺省时提示的环境变量名。
        header_names: 允许传入自定义密钥头的候选名列表。
        role_label: 报错提示中的业务角色名称。

    Returns:
        命中放行的鉴权方式标识。
    """
    expected = expected_token.strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"服务端未配置 {missing_config_env}，拒绝开放无保护 {role_label} 接口",
        )

    for header_name in header_names:
        raw_val = request.headers.get(header_name)
        if raw_val is not None:
            candidate = raw_val.strip()
            if not candidate:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=f"{role_label}鉴权请求头 {header_name} 不能为空",
                )
            if _tokens_match(candidate, expected):
                return header_name.lower()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"{role_label}访问令牌无效",
            )

    raw_auth = request.headers.get("Authorization")
    if raw_auth is not None:
        parts = raw_auth.strip().split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="不支持的 Authorization 鉴权方案，请使用 Bearer 令牌",
            )
        if _tokens_match(parts[1].strip(), expected):
            return "bearer"
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"{role_label} Bearer 访问令牌无效",
        )

    expected_headers = " / ".join([*header_names, "Authorization: Bearer"])
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=f"缺少{role_label}鉴权凭据（请提供 {expected_headers}）",
    )


def verify_visitor_auth(request: Request) -> str:
    """校验访客前端调用 /bff/support/* 的业务访问令牌。"""
    settings = _get_settings(request)
    return _verify_header_secret(
        request,
        expected_token=settings.visitor_token,
        missing_config_env="KB_SUPPORT_VISITOR_TOKEN",
        header_names=("X-Visitor-Token",),
        role_label="访客门户",
    )


def verify_handoff_auth(request: Request) -> str:
    """校验 Dify Chatflow HTTP Request 回调 POST /api/handoff/tickets 的共享密钥。"""
    settings = _get_settings(request)
    return _verify_header_secret(
        request,
        expected_token=settings.handoff_secret,
        missing_config_env="KB_SUPPORT_HANDOFF_SECRET",
        header_names=("X-Handoff-Secret",),
        role_label="人工转接回调",
    )


def verify_agent_auth(request: Request) -> str:
    """校验人工坐席工作台操作 /api/handoff/* 管理接口的访问令牌。"""
    settings = _get_settings(request)
    return _verify_header_secret(
        request,
        expected_token=settings.effective_agent_token(),
        missing_config_env="KB_SUPPORT_AGENT_TOKEN / KB_SUPPORT_HANDOFF_SECRET",
        header_names=("X-Agent-Token", "X-Handoff-Secret"),
        role_label="人工坐席工作台",
    )


def resolve_visitor_id(request: Request, payload_visitor_id: str = "") -> str:
    """提取规范化的访客标识，用于滑动窗口限流与 Dify user 上下文隔离。"""
    header_vid = request.headers.get("X-Visitor-Id", "").strip()
    if header_vid:
        return header_vid
    body_vid = payload_visitor_id.strip()
    if body_vid:
        return body_vid
    return "visitor-default"
