"""
组 1：免鉴权系统健康探针路由。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from fastapi import APIRouter, Request

from nebulaops_api.models import HealthProbeResponse
from nebulaops_api.store import NebulaOpsStore

router = APIRouter(tags=["System"])


@router.get(
    "/healthz",
    operation_id="getSystemHealth",
    summary="免鉴权系统健康探针",
    description="检查 NebulaOps OpenAPI 后端存活状态与当前内存工单计数，无需鉴权即可访问。",
    response_model=HealthProbeResponse,
)
def get_system_health(request: Request) -> HealthProbeResponse:
    """返回服务存活状态、版本号及当前工单数量。"""
    store: NebulaOpsStore = request.app.state.store
    return HealthProbeResponse(
        service="nebulaops-service-api",
        version=request.app.version,
        ticket_count=store.ticket_count(),
    )
