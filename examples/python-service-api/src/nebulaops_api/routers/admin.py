"""
演示与测试幂等状态重置管理路由（从公开 OpenAPI Schema 隐藏）。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from nebulaops_api.auth import verify_header_auth
from nebulaops_api.models import ResetStateResponse
from nebulaops_api.store import NebulaOpsStore

# include_in_schema=False 避免智能体在 OpenAPI 工具列表中误调用状态重置接口
router = APIRouter(
    prefix="/api/v1/admin",
    tags=["Admin"],
    dependencies=[Depends(verify_header_auth)],
    include_in_schema=False,
)


@router.post("/reset", response_model=ResetStateResponse)
def reset_demo_state(request: Request) -> ResetStateResponse:
    """将内存工单状态恢复至初始种子数据。"""
    store: NebulaOpsStore = request.app.state.store
    restored_count = store.reset()
    return ResetStateResponse(restored_tickets=restored_count)
