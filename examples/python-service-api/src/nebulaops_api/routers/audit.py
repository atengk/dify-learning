"""
组 5：Query 参数鉴权审计探针路由（仅接受查询参数鉴权）。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request

from nebulaops_api.auth import verify_query_auth
from nebulaops_api.config import ApiSettings
from nebulaops_api.models import QueryAuthProbeResponse
from nebulaops_api.store import NebulaOpsStore

router = APIRouter(
    prefix="/api/v1/audit",
    tags=["Audit"],
    dependencies=[Depends(verify_query_auth)],
)


@router.get(
    "/query-auth-probe",
    operation_id="verifyQueryParamAuth",
    summary="验证 Query 参数鉴权的审计探针",
    description="专用于联调 Dify api_key_query 查询参数鉴权模式，仅在 URL 查询参数令牌匹配时返回审计回执。",
    response_model=QueryAuthProbeResponse,
)
def verify_query_param_auth(request: Request) -> QueryAuthProbeResponse:
    """返回 Query 鉴权成功状态、生效参数名及脱敏审计事件摘要。"""
    settings: ApiSettings = request.app.state.settings
    store: NebulaOpsStore = request.app.state.store
    return QueryAuthProbeResponse(
        query_param_name=settings.query_auth_param,
        server_time_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        recent_events=store.recent_audit_events(),
    )
