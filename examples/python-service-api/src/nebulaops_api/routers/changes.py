"""
组 4：变更冻结窗口核查路由（Header 双兼容鉴权）。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from nebulaops_api.auth import verify_header_auth
from nebulaops_api.models import ChangeFreezeCheckResponse
from nebulaops_api.store import NebulaOpsStore

router = APIRouter(
    prefix="/api/v1/change-windows",
    tags=["ChangeWindows"],
    dependencies=[Depends(verify_header_auth)],
)


@router.get(
    "/check",
    operation_id="checkChangeFreezeWindow",
    summary="核查目标服务变更冻结窗口状态",
    description="在提交发布或高危运维操作前，核查目标服务在指定时间是否处于变更冻结窗口并返回审批建议。",
    response_model=ChangeFreezeCheckResponse,
)
def check_change_freeze_window(
    request: Request,
    service_name: str = Query(
        ...,
        min_length=2,
        description="待核查的服务名，例如 gpu-scheduler、inference-gateway、vector-db、billing-core",
    ),
    target_time: str = Query(
        default="",
        description="可选 ISO-8601 核查时间（如 2026-12-10T22:00:00+08:00），留空则按服务端当前 UTC 时间评估",
    ),
) -> ChangeFreezeCheckResponse:
    """返回服务冻结状态、策略等级与执行建议。"""
    store: NebulaOpsStore = request.app.state.store
    return store.check_change_window(service_name=service_name, target_time=target_time)
